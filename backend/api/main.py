import asyncio
import logging
import os
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from slowapi.errors import RateLimitExceeded
from slowapi.extension import _rate_limit_exceeded_handler
from slowapi.middleware import SlowAPIMiddleware

from .auth import verify_firebase_token
from .deps import (
    acquire_pipeline_slot,
    consume_daily_quota,
    debounced_dna_update,
    get_db,
    limiter,
    release_pipeline_slot,
    sanitize_creator_text,
)
from .pipeline import get_genai_client, process_fragment_background
from .routes import (
    admin_router,
    fragments_router,
    notifications_router,
    projects_router,
    ranking_router,
)

logging.basicConfig(level=logging.INFO, format="%(levelname)s:%(name)s:%(message)s")
logger = logging.getLogger(__name__)
_capture_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="capture")


# ---------------------------------------------------------------------------
# Lifespan
# ---------------------------------------------------------------------------

def _warm_clap_in_background() -> None:
    # Loading msclap (torch import + 658 MB of weights) takes tens of seconds.
    # Doing it at startup keeps the first /session-embed request fast, and a
    # daemon thread keeps startup readiness from waiting on it.
    if os.environ.get("POCKET_ENABLE_CLAP") != "1":
        return

    from ranking.adapters import shared as clap
    from tools.analysis_startup import gate

    local = os.getenv("POCKET_WARM_FEATURES") == "1" and not os.getenv("AUDIO_SERVICE_URL")
    if local:
        gate.begin()
    clap.warming = True

    def _load() -> None:
        started = time.monotonic()
        try:
            import numpy as np

            # Session audio, Fusion and ingest can run before text is ready.
            tone = np.sin(2 * np.pi * 220 * np.arange(16000) / 16000).astype(np.float32)
            vector = clap.encode_audio(tone, 16000)
            if vector.shape != (1024,) or not np.isfinite(vector).all():
                raise ValueError("Invalid CLAP warmup vector")
            logger.info("CLAP warmup complete after %.2fs", time.monotonic() - started)
        except Exception:
            clap.warmup_failed = True
            logger.exception("CLAP warmup failed; will retry on first request")
            return
        finally:
            gate.imported()
            clap.warming = False

        try:
            clap.encode_text(["warmup"])
            logger.info("CLAP text ready after %.2fs", time.monotonic() - started)
            from api.routes.ranking import _service

            for adapter in _service._registry.adapters():
                ensure = getattr(adapter, "_ensure_probe", None)
                if ensure is not None:
                    ensure()
            logger.info("role probe warmup complete")
        except Exception:
            logger.exception("CLAP text or role probe warmup failed")

    threading.Thread(target=_load, name="clap-warmup", daemon=True).start()
    if local:
        def warm_analysis():
            from tools.audio_features import warm_features

            warm_features()

        threading.Thread(
            target=_warm_dependency, args=("Audio analysis", lambda: gate.warm(warm_analysis)),
            name="analysis-warmup", daemon=True,
        ).start()


DB_STARTUP_SECONDS = 5.0


def _ping_mongo():
    get_db().command("ping")


def _warm_dependency(name, initialize):
    started = time.monotonic()
    try:
        initialize()
        logger.info("%s ready after %.2fs", name, time.monotonic() - started)
    except Exception:
        logger.exception("%s warmup failed; will retry on first request", name)


@asynccontextmanager
async def lifespan(application: FastAPI):
    from ._clients import get_gcs_client

    # Give the first database handshake priority over the heavy imports.
    # If it stalls, serve /health and let /ready report actual DB reachability.
    loop = asyncio.get_running_loop()
    ping = loop.run_in_executor(None, _warm_dependency, "Mongo", _ping_mongo)
    decoder = getattr(application.state, "webm_worker", None)
    if decoder is None and os.getenv("POCKET_WARM_FEATURES") == "1":
        # Direct ASGI launches bypass the container factory.
        from .bootstrap import start_webm

        decoder = start_webm()
    try:
        await asyncio.wait_for(ping, timeout=DB_STARTUP_SECONDS)
    except TimeoutError:
        logger.warning("Initial database connection is still pending")

    def warm_storage():
        client = get_gcs_client()
        if os.getenv("POCKET_WARM_FEATURES") == "1" and os.getenv("GCS_BUCKET"):
            # Prime ADC and the HTTPS connection. No listing, audio read or write.
            probe = client.bucket(os.environ["GCS_BUCKET"]).blob("_startup/connectivity")
            probe.exists(timeout=3, retry=None)

    for name, initialize in (("Gemini client", get_genai_client), ("Storage", warm_storage)):
        threading.Thread(
            target=_warm_dependency, args=(name, initialize), name=name, daemon=True,
        ).start()
    _warm_clap_in_background()
    try:
        yield
    finally:
        from .pipeline.validation import close_decoder

        if decoder is not None:
            await asyncio.to_thread(decoder.join)
            application.state.webm_worker = None
        await asyncio.to_thread(close_decoder)


# ---------------------------------------------------------------------------
# App setup
# ---------------------------------------------------------------------------

app = FastAPI(title="Pocket Producer API", version="0.1.0", lifespan=lifespan)
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)
app.add_middleware(SlowAPIMiddleware)

_default_origins = [
    "https://pocketproducer.vercel.app",
    "http://localhost:3000",
    "https://pocket-producer-25253422868.us-central1.run.app",
]
_env_origins = os.environ.get("CORS_ORIGINS")
_cors_origins = (
    [o.strip() for o in _env_origins.split(",") if o.strip()]
    if _env_origins
    else _default_origins
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)

app.include_router(fragments_router)
app.include_router(projects_router)
app.include_router(notifications_router)
app.include_router(admin_router)
app.include_router(ranking_router)


# ---------------------------------------------------------------------------
# Health
# ---------------------------------------------------------------------------

@app.get("/health")
async def health():
    return {"status": "ok"}


@app.get("/ready")
async def ready():
    """Dependency-level readiness: Mongo reachable, CLAP state, rankers registered.

    - /health stays shallow for the startup probe. Monitoring and deploy
      checks should read this endpoint.
    - Returns 503 only when Mongo is unreachable.
    - CLAP "loading" or "disabled" is reported and still counts as ready,
      because rules-v1 serves without it.
    """
    from api.routes.ranking import registered_models
    from ranking.adapters import shared as clap

    try:
        await asyncio.wait_for(asyncio.to_thread(_ping_mongo), timeout=3.0)
        mongo = "ok"
    except Exception as error:
        mongo = f"error: {type(error).__name__}"
    models = registered_models()
    payload = {
        "mongo": mongo,
        "clap": clap.status(),
        "clap_text": clap.text_status(),
        "models": models,
        "fusion_registered": "fusion-5sig-v1" in models,
    }
    status_code = 200 if mongo == "ok" else 503
    return JSONResponse(payload, status_code=status_code)


# ---------------------------------------------------------------------------
# Ingest
# ---------------------------------------------------------------------------

_background_tasks: set[asyncio.Task] = set()
PIPELINE_QUEUE_SECONDS = 900


@app.get("/api/ingest/{take_id}")
@limiter.limit("60/minute")
async def lookup_take(request: Request, take_id: uuid.UUID, user_id: str = Depends(verify_firebase_token)):
    from .pipeline.receipts import take_status

    result = await asyncio.to_thread(take_status, get_db(), user_id, take_id)
    return JSONResponse(result, headers={"Cache-Control": "no-store"})


@app.post("/api/ingest", status_code=202)
@limiter.limit("60/minute")
async def ingest_fragment(
    request: Request,
    file: UploadFile | None = File(None),
    text: str | None = Form(None),
    take_id: uuid.UUID | None = Form(None),
    user_id: str = Depends(verify_firebase_token),
):
    if take_id is not None:
        if file is None or text is not None:
            raise HTTPException(422, "A take ID requires a single recording without text")
        from .pipeline.receipts import save_take

        db = get_db()
        receipt, created = await asyncio.get_running_loop().run_in_executor(
            _capture_executor, save_take, db, user_id, take_id, file, consume_daily_quota,
        )
        if created:
            _schedule_analysis(db, user_id, created["_id"], created["audio_url"], None)
        return receipt
    sanitized_text, prompt_injection_flag = sanitize_creator_text(text)
    if prompt_injection_flag:
        logger.warning("Prompt injection pattern detected user=%s", user_id)
    if not file and not text:
        raise HTTPException(status_code=400, detail="Either file or text required")
    if text is not None and not sanitized_text:
        raise HTTPException(status_code=400, detail="Text cannot be empty")
    db = get_db()
    oid, audio_url = await asyncio.get_running_loop().run_in_executor(
        _capture_executor if file else None, _persist_fragment, db, user_id, file,
        sanitized_text, prompt_injection_flag,
    )
    _schedule_analysis(db, user_id, oid, audio_url, sanitized_text)
    return {
        "fragment_id": str(oid),
        "status": "processing",
        "message": "Fragment saved. Agent processing in background.",
    }


def _persist_fragment(db, user_id, file, sanitized_text, prompt_injection_flag):
    """Keep file I/O on capture workers even when analysis fills the default pool."""
    from .pipeline.validation import inspect_upload_sync

    start = time.monotonic()
    consume_daily_quota(db, user_id, "ingest")
    charged = time.monotonic()

    audio_url = None
    upload_meta = None
    if file:
        upload_meta = inspect_upload_sync(file.file, file.filename, file.content_type)
        validated = time.monotonic()
        from ._clients import get_gcs_client
        gcs_client = get_gcs_client()
        bucket = gcs_client.bucket(os.environ["GCS_BUCKET"])
        safe_name = Path(file.filename or "audio.webm").name
        blob_name = f"{user_id}/{uuid.uuid4()}-{safe_name}"
        blob = bucket.blob(blob_name)
        blob.upload_from_file(file.file, content_type=file.content_type)
        uploaded = time.monotonic()
        audio_url = f"gs://{os.environ['GCS_BUCKET']}/{blob_name}"

    frag_type = "audio" if audio_url else "text"

    title = None
    if frag_type == "audio" and file:
        original_name = file.filename or ""
        if original_name.startswith("recording."):
            count = db["fragments"].count_documents({"user_id": user_id, "type": "audio"})
            title = f"Audio fragment {count + 1}"
        else:
            title = original_name.rsplit(".", 1)[0] if "." in original_name else original_name

    now = datetime.now(UTC)
    fragment_doc = {
        "user_id": user_id,
        "type": frag_type,
        "title": title,
        "text": sanitized_text or None,
        "raw_text": sanitized_text or None,
        "audio_url": audio_url,
        "upload": upload_meta,
        "prompt_injection_flag": prompt_injection_flag,
        "tags": [],
        "emotions": [],
        "themes": [],
        "status": "processing",
        "created_at": now,
        "analysis_started_at": now,
    }
    result = db["fragments"].insert_one(fragment_doc)
    if file:
        logger.info("Upload quota=%.3fs decode=%.3fs storage=%.3fs commit=%.3fs",
                    charged - start, validated - charged, uploaded - validated, time.monotonic() - uploaded)
    return result.inserted_id, audio_url


def _schedule_analysis(db, user_id, oid, audio_url, sanitized_text):
    fragment_id = str(oid)

    async def _ingest_pipeline():
        # A batch import can queue dozens of fragments behind the pipeline
        # slots. Waiting is cheap, so an upload queues for up to
        # PIPELINE_QUEUE_SECONDS and its status says so; it fails only after that.
        queued_note_written = False
        for elapsed in range(PIPELINE_QUEUE_SECONDS):
            if await acquire_pipeline_slot():
                break
            if elapsed == 3 and not queued_note_written:
                queued_note_written = True
                await asyncio.to_thread(
                    db["fragments"].update_one,
                    {"_id": oid, "user_id": user_id, "analysis_revision": None},
                    {"$set": {"pipeline_step": "Queued behind other uploads..."}},
                )
            await asyncio.sleep(1)
        else:
            logger.error("Pipeline slot timeout for fragment %s", fragment_id)
            await asyncio.to_thread(
                db["fragments"].update_one,
                {"_id": oid, "user_id": user_id, "analysis_revision": None},
                {"$set": {"status": "error", "pipeline_step": "error"}},
            )
            return
        try:
            await process_fragment_background(user_id, fragment_id, audio_url, sanitized_text)
        finally:
            await release_pipeline_slot()
        await debounced_dna_update(user_id)

    def _on_task_done(t):
        _background_tasks.discard(t)
        if not t.cancelled() and t.exception():
            logger.error("Ingest pipeline failed: %s", t.exception())

    task = asyncio.create_task(_ingest_pipeline())
    _background_tasks.add(task)
    task.add_done_callback(_on_task_done)
