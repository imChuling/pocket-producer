import asyncio
import io
import logging
import math
import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from pydantic import BaseModel, Field

from ranking.adapters import shared as clap
from ranking.enrichment import attach_audio_embeddings
from ranking.intent import apply_parsed_intent, parse_intent
from ranking.schemas import FeedbackEvent, RankRequest, RankResponse
from ranking.service import default_service

from ..auth import verify_firebase_token
from ..deps import consume_daily_quota, get_db, limiter

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/ranking", tags=["ranking"])

RANK_TIMEOUT_SECONDS = 2.0
INTENT_TIMEOUT_SECONDS = 4.5

_service = default_service()

# Ranking has its own small pool, so a slow ranker that outlives its timeout
# cannot occupy the default executor that DB and encoding calls use.
_rules_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="rules")
_rank_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="rank")


@router.get("/model-card")
@limiter.limit("30/minute")
async def model_card(request: Request, user_id: str = Depends(verify_firebase_token)):
    return {"default": "rules-v1", "models": _service.model_cards()}


@router.post("/rank", response_model=RankResponse)
@limiter.limit("20/minute")
async def rank(
    request: Request,
    rank_request: RankRequest,
    user_id: str = Depends(verify_firebase_token),
) -> RankResponse:
    db = get_db()
    started = time.monotonic()
    # Rules scores only the supplied metadata, even for a full library page.
    if rank_request.model_id != "rules-v1":
        try:
            rank_request = await asyncio.to_thread(
                attach_audio_embeddings, db, user_id, rank_request,
            )
        except Exception:
            # Without stored vectors the audio rankers refuse, and the service
            # falls back to rules as it does for any other ranker failure.
            logger.warning("attaching audio embeddings failed for user=%s", user_id, exc_info=True)
    try:
        rank_request = apply_parsed_intent(rank_request)
    except Exception:
        logger.warning("applying the parsed intent failed; ranking without it", exc_info=True)
    loop = asyncio.get_running_loop()
    try:
        response = await asyncio.wait_for(
            loop.run_in_executor(
                _rules_executor if rank_request.model_id == "rules-v1" else _rank_executor,
                _service.rank, rank_request,
            ),
            timeout=RANK_TIMEOUT_SECONDS,
        )
    except TimeoutError:
        logger.warning(
            "ranking timeout after %.1fs: requested=%s, falling back to rules",
            RANK_TIMEOUT_SECONDS,
            rank_request.model_id,
        )
        response = _service.rank_fallback(rank_request)
    if response.fallback_used:
        logger.info(
            "ranking fallback: requested=%s served=%s request_id=%s",
            rank_request.model_id,
            response.model_id,
            response.request_id,
        )
    scored = time.monotonic()
    await loop.run_in_executor(_rules_executor, _log_exposure, db, user_id, rank_request, response)
    logger.info("Rank served=%s score=%.3fs exposure=%.3fs",
                response.model_id, scored - started, time.monotonic() - scored)
    return response


def _log_exposure(db, user_id: str, rank_request: RankRequest, response: RankResponse) -> None:
    """Persist the served list so feedback events have a denominator.

    - Ids and ranking metadata only: no text_intent, no embeddings, no OAuth
      material.
    - candidate_signals holds the per-candidate signal vector when the
      serving ranker exposes one, named by candidate_signal_names, so later
      decisions can supervise the fusion weights.
    - A failed write must never fail the rank request.
    """
    try:
        db["ranking_requests"].insert_one(
            {
                "request_id": response.request_id,
                "user_id": user_id,
                "project_id": rank_request.session.project_id,
                "model_id_requested": rank_request.model_id,
                "model_id_served": response.model_id,
                "implementation_revision": response.implementation_revision,
                "fallback_used": response.fallback_used,
                "fragment_ids": [c.fragment_id for c in response.candidates],
                "candidate_signals": [c.signals for c in response.candidates],
                "candidate_signal_names": response.signal_names,
                "candidate_signal_available": [c.signal_available for c in response.candidates],
                "n_candidates_in": len(rank_request.candidates),
                "created_at": datetime.now(UTC),
            }
        )
    except Exception:
        logger.warning(
            "exposure logging failed for request_id=%s", response.request_id
        )


# --- LLM intent parsing -----------------------------------------------------


class IntentRequest(BaseModel):
    text: str = Field(min_length=1, max_length=500)


@router.post("/intent")
@limiter.limit("15/minute")
async def parse_intent_endpoint(
    request: Request,
    body: IntentRequest,
    user_id: str = Depends(verify_firebase_token),
):
    """Interpret free-text creative intent as structured, editable fields.

    - The client shows the result as chips the user can correct, then sends
      the approved version back in SessionFingerprint.parsed_intent.
    - A null result (timeout, parse failure or exhausted daily quota) means
      the client should fall back to raw-text matching. It is never an error
      the user has to see.
    """
    async def interpret():
        await asyncio.to_thread(lambda: consume_daily_quota(get_db(), user_id, "intent"))
        return await asyncio.to_thread(parse_intent, body.text)

    try:
        parsed = await asyncio.wait_for(interpret(), timeout=INTENT_TIMEOUT_SECONDS)
    except HTTPException as quota:
        logger.info("intent parsing skipped for %s: %s", user_id, quota.detail)
        return {"parsed": None, "quota_exhausted": True}
    except TimeoutError:
        logger.warning("intent parsing timed out after %.1fs", INTENT_TIMEOUT_SECONDS)
        parsed = None
    if parsed is not None:
        return {"parsed": parsed.model_dump(), "source": "gemini"}
    # When Gemini is unavailable, keep a single explicit, unqualified tempo.
    # The original words still reach ranking. Live project values always win.
    text = body.text.strip().lower()
    bpm = re.search(r"(?<![\d.])(\d{2,3}(?:\.\d+)?)\s*bpm\b", text)
    qualified = re.search(
        r"\b(?:no|not|avoid|except|under|over|above|below|without|less|more|than)\b"
        r"|[<>±~-]|不要|不是|低于|高于|超过|别", text,
    )
    if (bpm and not qualified and len(re.findall(r"\d+(?:\.\d+)?", text)) == 1
            and 40 <= float(bpm[1]) <= 220):
        from ranking.schemas import ParsedIntent
        return {"parsed": ParsedIntent(bpm=float(bpm[1])).model_dump(), "source": "explicit"}
    return {"parsed": None}


# --- Session audio CLAP encoding ------------------------------------------

EMBED_TIMEOUT_SECONDS = 20.0
# A request holds decoded audio in memory while it waits on the inference
# lock (one region at a time, of up to MAX_SESSION_FILES). Two requests at a
# time keeps the worst case well inside the instance's 4 GiB.
_embed_slots = asyncio.Semaphore(2)


def _encode_region(waveform, sample_rate, abandoned: dict, *, need_beats: bool):
    """CLAP vector, 12-dim chroma and beat frames for one mono session region.

    - CLAP sees the model window (first 7 s).
    - Chroma is taken over the region, capped at CHROMA_MAX_SECONDS, as
      candidate chroma is at ingest and in the research corpus.
    - Beat frames are computed only when `need_beats` is set.
    - A thread cannot be interrupted after the request times out, so this
      checks `abandoned` before each expensive step and returns None once it
      is set.
    """
    from ranking.adapters.msclap import prepare_waveform
    from ranking.harmonic_probe import chroma_from_audio

    if abandoned["value"]:
        return None
    vector = clap.encode_audio(prepare_waveform(waveform, sample_rate), sample_rate)
    if abandoned["value"]:
        return None
    chroma = chroma_from_audio(waveform, sample_rate)
    if abandoned["value"]:
        return None
    from ranking import beat_sync

    frames = beat_sync.frames(waveform, sample_rate) if need_beats else None
    return vector, chroma, frames


def _parse_placements(text: str | None, n_files: int) -> list[list[dict]] | None:
    """Region positions per uploaded file, in beats from timeline zero."""
    if not text:
        return None
    import json

    try:
        data = json.loads(text)
    except ValueError:
        raise HTTPException(status_code=400, detail="placements must be JSON") from None
    if not isinstance(data, list) or len(data) != n_files:
        raise HTTPException(status_code=400, detail="placements: one list per uploaded file")
    parsed = []
    for regions in data:
        if not isinstance(regions, list) or len(regions) > 256:
            raise HTTPException(status_code=400, detail="placements: a list of regions per file")
        rows = []
        for region in regions:
            try:
                start = float(region["start_beats"])
                length = region.get("duration_beats")
                length = float(length) if length is not None else None
            except (KeyError, TypeError, ValueError):
                raise HTTPException(
                    status_code=400, detail="placements: start_beats and duration_beats"
                ) from None
            if (not math.isfinite(start) or start < 0 or
                    (length is not None and (not math.isfinite(length) or length <= 0))):
                raise HTTPException(status_code=400, detail="placements: invalid region")
            rows.append({"start_beats": start, "duration_beats": length})
        parsed.append(rows)
    return parsed


def _session_beats(bpm, region_positions, frames_by_file) -> dict | None:
    """Beat data over the session's first 10 s; None without a tempo or positions.

    The beat grid comes from the project tempo, starting at timeline zero.
    It is never estimated from the audio.
    """
    from ranking import beat_sync

    if bpm is None or bpm <= 0 or region_positions is None:
        return None
    seconds_per_beat = 60.0 / bpm
    placed = [
        beat_sync.Placement(
            clip,
            region["start_beats"] * seconds_per_beat,
            region["duration_beats"] * seconds_per_beat if region["duration_beats"] else None,
        )
        for index, clip in frames_by_file.items()
        if clip is not None
        for region in region_positions[index]
    ]
    if not placed:
        return None
    return beat_sync.session_beats(placed, bpm)


def registered_models() -> list[str]:
    return [card.get("id", "?") for card in _service.model_cards()]


MAX_SESSION_FILES = 8
MAX_FILE_SIZE = 20 * 1024 * 1024


@router.post("/session-embed")
@limiter.limit("10/minute")
async def session_embed(
    request: Request,
    files: list[UploadFile] = File(...),
    bpm: float | None = Form(None, ge=20, le=360, allow_inf_nan=False),
    placements: str | None = Form(None),
    beats_only: bool = Form(False),
    user_id: str = Depends(verify_firebase_token),
):
    if not beats_only and clap.warming:
        raise HTTPException(
            status_code=503, detail="Audio model is warming up. Try again shortly.",
            headers={"Retry-After": "5"},
        )
    if not beats_only and not clap.enabled():
        raise HTTPException(
            status_code=503,
            detail="CLAP encoding is not enabled on this server",
        )
    if len(files) > MAX_SESSION_FILES:
        raise HTTPException(
            status_code=400,
            detail=f"At most {MAX_SESSION_FILES} files per request",
        )

    region_positions = _parse_placements(placements, len(files))
    if beats_only and (bpm is None or not region_positions or not all(region_positions)):
        raise HTTPException(
            status_code=400, detail="Beat Fit requires tempo and placements for each file",
        )
    # Filled incrementally so a timeout still returns what was encoded.
    frames_by_file: dict[int, object] = {}
    embeddings: list[list[float]] = []
    chromas: list[list[float]] = []
    failed: list[dict] = []
    abandoned = {"value": False}
    inflight: asyncio.Future | None = None

    def process_file(raw, need_beats):
        import soundfile

        from ranking.adapters.msclap import to_mono

        waveform, sample_rate = soundfile.read(io.BytesIO(raw), dtype="float32")
        mono = to_mono(waveform)
        del waveform, raw
        if abandoned["value"]:
            return None
        if beats_only:
            from ranking import beat_sync

            return beat_sync.frames(mono, sample_rate)
        return _encode_region(mono, sample_rate, abandoned, need_beats=need_beats)

    async def _encode_all():
        nonlocal inflight, acquired
        await _embed_slots.acquire()
        acquired = True

        for index, upload in enumerate(files):
            name = upload.filename or "sample"
            raw = await upload.read()
            if len(raw) > MAX_FILE_SIZE:
                failed.append({"file": name, "reason": "file larger than 20 MB"})
                continue
            try:
                # Shielded so a timeout cancels this coroutine and leaves the
                # thread's future alone: that future signals when the thread is done.
                need_beats = (
                    bpm is not None
                    and region_positions is not None
                    and bool(region_positions[index])
                )
                inflight = asyncio.create_task(asyncio.to_thread(process_file, raw, need_beats))
                del raw
                outcome = await asyncio.shield(inflight)
                if beats_only:
                    if outcome is None:
                        failed.append({"file": name, "reason": "no audible frames"})
                    else:
                        frames_by_file[index] = outcome
                    continue
                if outcome is None:
                    continue
                vector, chroma, beat_frames = outcome
                frames_by_file[index] = beat_frames
            except Exception as error:
                logger.warning("session-embed: failed to encode %s", name, exc_info=True)
                failed.append({"file": name, "reason": type(error).__name__})
                continue
            embeddings.append(vector.tolist())
            chromas.append(chroma)

    timed_out = acquired = False
    try:
        await asyncio.wait_for(_encode_all(), timeout=EMBED_TIMEOUT_SECONDS)
    except TimeoutError:
        timed_out = True
        logger.warning(
            "session-embed timed out after %.0fs with %d/%d encoded",
            EMBED_TIMEOUT_SECONDS, len(frames_by_file), len(files),
        )
    finally:
        abandoned["value"] = True
        # Cancellation or a timeout must not free a slot while its worker
        # still owns audio. A caller cancelled in the queue owns no slot.
        if inflight is not None and not inflight.done():
            def _release(done: asyncio.Future) -> None:
                if not done.cancelled():
                    done.exception()
                _embed_slots.release()

            inflight.add_done_callback(_release)
        elif acquired:
            _embed_slots.release()
    return {
        "embeddings": embeddings,
        "chroma": chromas,
        "session_beats": _session_beats(bpm, region_positions, frames_by_file),
        "total": len(files),
        "encoded": len(frames_by_file),
        "failed": failed,
        "timed_out": timed_out,
    }


@router.post("/feedback")
@limiter.limit("30/minute")
async def feedback(
    request: Request,
    event: FeedbackEvent,
    user_id: str = Depends(verify_firebase_token),
):
    db = get_db()
    exposure = await asyncio.to_thread(
        db["ranking_requests"].find_one,
        {"request_id": event.request_id, "user_id": user_id},
        {"_id": 1},
    )
    if exposure is None:
        logger.warning(
            "feedback references unknown request_id=%s user=%s",
            event.request_id,
            user_id,
        )
    await asyncio.to_thread(
        db["ranking_feedback"].insert_one,
        {
            **event.model_dump(),
            "user_id": user_id,
            "created_at": datetime.now(UTC),
            "exposure_verified": exposure is not None,
        },
    )
    return {"status": "ok"}
