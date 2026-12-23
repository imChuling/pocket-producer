import asyncio
import hmac
import logging
import os
from datetime import UTC, datetime

from bson import ObjectId
from fastapi import APIRouter, Depends, Header, HTTPException, Request

from tools.model_mode import model_first

from ..analysis_status import analysis_stalled, grouping_pending
from ..auth import verify_firebase_token
from ..deps import debounced_dna_update, get_db, limiter

logger = logging.getLogger(__name__)

router = APIRouter(tags=["admin"])


@router.get("/api/dna")
@limiter.limit("10/minute")
async def get_dna(request: Request, user_id: str = Depends(verify_firebase_token)):
    db = get_db()
    dna = await asyncio.to_thread(
        db["user_dna"].find_one, {"user_id": user_id}
    )
    if dna:
        dna["_id"] = str(dna["_id"])
    return dna or {}


def _get_dna_network_sync(db, user_id):
    """Network graph: ready fragments as nodes, an edge per fragment pair in a project."""
    frags = list(db["fragments"].find(
        {"user_id": user_id, "status": "ready"},
        {"embedding": 0, "raw_text": 0, "edit_history": 0},
    ))
    projects = list(db["projects"].find(
        {"user_id": user_id},
        {"fragment_ids": 1, "title": 1, "connection_types": 1},
    ))
    nodes = []
    for f in frags:
        nodes.append({
            "id": str(f["_id"]),
            "title": f.get("title") or (f.get("text") or "")[:40],
            "type": f.get("type", "text"),
            "emotions": f.get("emotions", []),
            "project_id": f.get("project_id"),
            "project_title": f.get("project_title"),
        })
    edges = []
    for p in projects:
        fids = p.get("fragment_ids", [])
        for i, a in enumerate(fids):
            for b in fids[i + 1:]:
                edges.append({
                    "source": a,
                    "target": b,
                    "project_id": str(p["_id"]),
                    "project_title": p.get("title", ""),
                })
    return {"nodes": nodes, "edges": edges}


@router.get("/api/dna/network")
@limiter.limit("10/minute")
async def get_dna_network(request: Request, user_id: str = Depends(verify_firebase_token)):
    db = get_db()
    return await asyncio.to_thread(_get_dna_network_sync, db, user_id)


@router.post("/api/reprocess-projects")
@limiter.limit("2/minute")
async def reprocess_projects(
    request: Request,
    user_id: str = Depends(verify_firebase_token),
):
    import time

    from ..pipeline import memory_and_project

    if model_first():
        raise HTTPException(409, "Confirm pairings in the library")

    db = get_db()
    # Reuse the stored analysis. The agent lock already serializes a user's
    # decisions. Read in bounded pages and recheck membership after each one.
    eligible = {
        "user_id": user_id, "status": "ready",
        "project_id": None,
    }
    processed = unavailable = failed = 0
    last = None
    t0 = time.monotonic()
    while True:
        query = {**eligible, **({"_id": {"$gt": last}} if last else {})}
        page = await asyncio.to_thread(
            lambda q=query: list(db["fragments"].find(q, {"_id": 1}).sort("_id", 1).limit(100))
        )
        if not page:
            break
        last = page[-1]["_id"]
        for row in page:
            frag = await asyncio.to_thread(
                db["fragments"].find_one, {**eligible, "_id": row["_id"]},
                {"embedding": 1, "status": 1, "grouping_pending": 1,
                 "analysis_started_at": 1, "created_at": 1},
            )
            if not frag or grouping_pending(frag, datetime.now(UTC)):
                continue
            if not frag.get("embedding"):
                unavailable += 1
                continue
            try:
                await memory_and_project(
                    db, user_id, str(row["_id"]), frag["embedding"], t0, skip_if_grouped=True
                )
                processed += 1
            except Exception:
                logger.exception("Reprocess failed for %s", row["_id"])
                failed += 1
    if processed:
        await debounced_dna_update(user_id)
    message = f"Checked {processed} ungrouped fragments." if processed else "No new matches checked."
    if unavailable:
        message += f" {unavailable} need analysis before matching."
    if failed:
        message += f" Couldn’t check {failed}. Try again."
    return {"message": message, "processed": processed, "unavailable": unavailable, "failed": failed}


@router.post("/api/fix-stuck")
@limiter.limit("5/minute")
async def fix_stuck_fragments(
    request: Request,
    user_id: str = Depends(verify_firebase_token),
):
    fragments = get_db()["fragments"]

    def reconcile():
        fixed = 0
        for step, status in (("done", "ready"), ("error", "error")):
            result = fragments.update_many(
                {"user_id": user_id, "status": "processing", "pipeline_step": step},
                {"$set": {"status": status}},
            )
            fixed += result.modified_count
        # A stalled analysis is marked as an error so the card offers a retry.
        now = datetime.now(UTC)
        for fragment in list(fragments.find({"user_id": user_id, "status": "processing"})):
            if not analysis_stalled(fragment, now):
                continue
            result = fragments.update_one(
                {"_id": fragment["_id"], "user_id": user_id, "status": "processing",
                 "analysis_revision": fragment.get("analysis_revision"),
                 "pipeline_step": fragment.get("pipeline_step")},
                {"$set": {"status": "error", "pipeline_step": "error"}},
            )
            fixed += result.modified_count
        return fixed

    return {"fixed": await asyncio.to_thread(reconcile)}


def _reset_projects_sync(db, user_id):
    """Delete the user's grouped projects and unlink their fragments; return the count."""
    from ..pipeline.grouping import UNLINK_PROJECT

    # Audiotool mirror projects record what was inserted where; grouping
    # cannot rebuild them, so a reset leaves them alone.
    deleted = db["projects"].delete_many(
        {"user_id": user_id, "audiotool_project_id": {"$exists": False}},
    )
    db["fragments"].update_many(
        {"user_id": user_id, "project_id": {"$exists": True}}, UNLINK_PROJECT,
    )
    return deleted.deleted_count


@router.post("/api/reset-projects")
@limiter.limit("2/minute")
async def reset_projects(
    request: Request,
    user_id: str = Depends(verify_firebase_token),
):
    db = get_db()
    if model_first():
        raise HTTPException(409, "Automatic regrouping is disabled")
    count = await asyncio.to_thread(_reset_projects_sync, db, user_id)
    return {"deleted_projects": count}


@router.get("/api/agent-memory/status")
@limiter.limit("10/minute")
async def agent_memory_status(request: Request, user_id: str = Depends(verify_firebase_token)):
    if model_first():
        return {"user_id": user_id, "pipeline": "model_first",
                "path": "Audio features -> cross-role retrieval -> musician confirmation"}
    return {
        "user_id": user_id,
        "pipeline": "producer_agent -> memory_agent (AgentTool)",
        "path": "direct Gemini tagging -> Producer Agent -> Memory Agent (vector search + relationship rules) -> project decision",
        "producer_model": os.environ.get("PRODUCER_MODEL", "gemini-3-flash-preview"),
        "memory_model": os.environ.get("MEMORY_MODEL", "gemini-3-flash-preview"),
        "mcp_read_tools_enabled": os.environ.get("ENABLE_MCP_MEMORY_TOOLS") != "0",
        "mcp_server_url_configured": bool(os.environ.get("MCP_SERVER_URL")),
        "skills_loaded": [
            "rescue-scoring", "musical-knowledge", "refusal-rules", "relationship-rules", "music-tagging",
        ],
    }


@router.get("/api/settings/sensitivity")
@limiter.limit("10/minute")
async def get_sensitivity(request: Request, user_id: str = Depends(verify_firebase_token)):
    db = get_db()
    doc = await asyncio.to_thread(
        db["user_settings"].find_one,
        {"user_id": user_id},
        {"sensitivity": 1},
    )
    if doc and "sensitivity" in doc:
        threshold = doc["sensitivity"]["threshold"]
        level = doc["sensitivity"]["level"]
    else:
        threshold = float(os.environ.get("SIMILARITY_THRESHOLD", "0.55"))
        level = "high" if threshold <= 0.50 else "medium" if threshold <= 0.62 else "low"
    return {"threshold": threshold, "level": level}


@router.post("/api/settings/sensitivity")
@limiter.limit("5/minute")
async def set_sensitivity(request: Request, user_id: str = Depends(verify_firebase_token)):
    db = get_db()
    body = await request.json()
    level = body.get("level", "medium")
    thresholds = {"high": 0.45, "medium": 0.55, "low": 0.70}
    threshold = thresholds.get(level, 0.55)
    await asyncio.to_thread(
        db["user_settings"].update_one,
        {"user_id": user_id},
        {"$set": {"sensitivity": {"threshold": threshold, "level": level}}},
        upsert=True,
    )
    return {"threshold": threshold, "level": level}


# Match mode: how eagerly the pipeline connects fragments into projects.
# Each value is the vector-similarity floor for that mode.
# - strict: only high-confidence same-song connections
# - balanced: the default
# - loose: more speculative connections
MATCH_MODES = {
    "strict": 0.70,
    "balanced": 0.55,
    "loose": 0.45,
}


@router.get("/api/settings/match-mode")
@limiter.limit("10/minute")
async def get_match_mode(request: Request, user_id: str = Depends(verify_firebase_token)):
    db = get_db()
    doc = await asyncio.to_thread(
        db["user_settings"].find_one,
        {"user_id": user_id},
        {"match_mode": 1},
    )
    mode = doc.get("match_mode", "balanced") if doc else "balanced"
    return {"mode": mode, "threshold": MATCH_MODES.get(mode, 0.55)}


@router.post("/api/settings/match-mode")
@limiter.limit("5/minute")
async def set_match_mode(request: Request, user_id: str = Depends(verify_firebase_token)):
    db = get_db()
    body = await request.json()
    mode = body.get("mode", "balanced")
    if mode not in MATCH_MODES:
        raise HTTPException(status_code=400, detail=f"mode must be one of {sorted(MATCH_MODES)}")
    threshold = MATCH_MODES[mode]
    level = "low" if mode == "strict" else "medium" if mode == "balanced" else "high"
    await asyncio.to_thread(
        db["user_settings"].update_one,
        {"user_id": user_id},
        {"$set": {
            "match_mode": mode,
            "sensitivity": {"threshold": threshold, "level": level},
        }},
        upsert=True,
    )
    return {"mode": mode, "threshold": threshold}


def _delete_account_sync(db, user_id):
    """Delete the user's documents from the collections below, then their GCS audio.

    A failed GCS delete is logged and does not fail the request.
    """
    gcs_uris = []
    for frag in db["fragments"].find({"user_id": user_id}, {"audio_url": 1}):
        url = frag.get("audio_url")
        if url and url.startswith("gs://"):
            gcs_uris.append(url)

    for receipt in db["capture_receipts"].find({"user_id": user_id, "saved": {"$ne": True}}):
        uri = receipt.get("audio_url")
        if uri and uri not in gcs_uris:
            gcs_uris.append(uri)
    db["capture_receipts"].delete_many({"user_id": user_id})
    r_frags = db["fragments"].delete_many({"user_id": user_id})
    r_projects = db["projects"].delete_many({"user_id": user_id})
    r_dna = db["user_dna"].delete_many({"user_id": user_id})
    r_settings = db["user_settings"].delete_many({"user_id": user_id})
    r_notifs = db["notifications"].delete_many({"user_id": user_id})
    r_requests = db["ranking_requests"].delete_many({"user_id": user_id})
    r_feedback = db["ranking_feedback"].delete_many({"user_id": user_id})
    r_quota = db["usage_quota"].delete_many({"user_id": user_id})

    gcs_deleted = 0
    if gcs_uris:
        try:
            from api._clients import get_gcs_client
            client = get_gcs_client()
            for uri in gcs_uris:
                parts = uri.replace("gs://", "").split("/", 1)
                if len(parts) == 2:
                    try:
                        client.bucket(parts[0]).blob(parts[1]).delete()
                        gcs_deleted += 1
                    except Exception:
                        logger.warning("Failed to delete GCS object: %s", uri)
        except Exception:
            logger.exception("GCS cleanup failed")

    logger.info(
        "Account deleted for %s: %d fragments, %d projects, %d dna, %d settings, %d notifications, "
        "%d ranking requests, %d feedback events, %d quota rows, %d GCS files",
        user_id, r_frags.deleted_count, r_projects.deleted_count, r_dna.deleted_count,
        r_settings.deleted_count, r_notifs.deleted_count, r_requests.deleted_count,
        r_feedback.deleted_count, r_quota.deleted_count, gcs_deleted,
    )
    return {
        "deleted": {
            "fragments": r_frags.deleted_count,
            "projects": r_projects.deleted_count,
            "dna": r_dna.deleted_count,
            "settings": r_settings.deleted_count,
            "notifications": r_notifs.deleted_count,
            "ranking_requests": r_requests.deleted_count,
            "ranking_feedback": r_feedback.deleted_count,
            "usage_quota": r_quota.deleted_count,
            "gcs_audio_files": gcs_deleted,
        }
    }


@router.delete("/api/account")
@limiter.limit("1/minute")
async def delete_account(request: Request, user_id: str = Depends(verify_firebase_token)):
    """Delete all of the user's data.

    Covers fragments and their GCS audio, projects, DNA, settings,
    notifications, ranking logs and usage counters.
    """
    db = get_db()
    return await asyncio.to_thread(_delete_account_sync, db, user_id)


def _verify_job_auth(authorization: str | None):
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=403, detail="Unauthorized")
    token = authorization[7:]

    job_secret = os.environ.get("JOB_TRIGGER_SECRET")
    if job_secret and hmac.compare_digest(token, job_secret):
        return

    audience = os.environ.get("SERVICE_URL")
    allowed_sa = os.environ.get("JOB_INVOKER_SA")
    if audience and allowed_sa:
        try:
            from google.auth.transport import requests as gauth_requests
            from google.oauth2 import id_token

            claims = id_token.verify_oauth2_token(
                token, gauth_requests.Request(), audience=audience
            )
            if claims.get("email") == allowed_sa and claims.get("email_verified"):
                return
        except Exception as exc:
            # The token itself is never logged.
            logger.warning("job trigger OIDC verification failed: %s", type(exc).__name__)
    raise HTTPException(status_code=403, detail="Unauthorized")


@router.post("/api/jobs/dna")
async def trigger_dna_job(authorization: str = Header(None)):
    _verify_job_auth(authorization)
    from jobs.dna_insights import run
    await asyncio.to_thread(run)
    return {"status": "completed"}


@router.post("/api/jobs/resurrect")
async def trigger_resurrect_job(authorization: str = Header(None)):
    _verify_job_auth(authorization)
    from jobs.resurrect import run
    await asyncio.to_thread(run)
    return {"status": "completed"}


def _resurrect_scan_sync(db, user_id):
    """Notify the user about projects that hold a close match to their newest fragment.

    A close match is a vector score of 0.75 or more among the 5 nearest results.
    One notification per (fragment, project).
    """
    latest = db["fragments"].find_one(
        {"user_id": user_id, "status": "ready", "embedding": {"$exists": True}},
        sort=[("created_at", -1)],
    )
    if not latest or not latest.get("embedding"):
        return {"notifications_created": 0, "reason": "no_ready_fragments_with_embedding"}

    pipeline = [
        {
            "$vectorSearch": {
                "index": "fragment_vector_index",
                "path": "embedding",
                "queryVector": latest["embedding"],
                "numCandidates": 50,
                "limit": 5,
                "filter": {"user_id": user_id},
            }
        },
        {"$addFields": {"score": {"$meta": "vectorSearchScore"}}},
        {"$match": {
            "_id": {"$ne": latest["_id"]},
            "score": {"$gte": 0.75},
        }},
        {"$project": {"embedding": 0}},
    ]
    neighbors = list(db["fragments"].aggregate(pipeline))

    created = 0
    for neighbor in neighbors:
        project_id = neighbor.get("project_id")
        if not project_id:
            continue

        exists = db["notifications"].find_one({
            "user_id": user_id,
            "new_fragment_id": str(latest["_id"]),
            "sleeping_project_id": project_id,
        })
        if exists:
            continue

        project = db["projects"].find_one({"_id": ObjectId(project_id), "user_id": user_id})
        if not project:
            continue

        latest_title = latest.get("title") or "your latest recording"
        project_title = project.get("title") or "an earlier project"
        neighbor_title = neighbor.get("title") or "a fragment"
        emotions = neighbor.get("emotions", [])
        emotion_str = f" -- both carry a sense of {emotions[0]}" if emotions else ""

        message = (
            f"Your new fragment \"{latest_title}\" resonates with "
            f"\"{neighbor_title}\" in project \"{project_title}\""
            f"{emotion_str}. "
            f"This could be a thread worth pulling."
        )

        db["notifications"].insert_one({
            "user_id": user_id,
            "type": "resurrect",
            "new_fragment_id": str(latest["_id"]),
            "new_fragment_title": latest_title,
            "sleeping_project_id": project_id,
            "sleeping_project_title": project_title,
            "similarity_score": neighbor.get("score", 0),
            "message": message,
            "created_at": datetime.now(UTC),
            "read": False,
        })
        created += 1

    return {"notifications_created": created}


@router.post("/api/resurrect-scan")
@limiter.limit("5/minute")
async def user_resurrect_scan(
    request: Request,
    user_id: str = Depends(verify_firebase_token),
):
    """Scan for connections between the newest fragment and existing projects.

    Differences from the weekly batch job (jobs/resurrect.py), which let a
    recent library show a connection:

    - runs per user, on demand
    - no sleeping-project age cutoff
    - lower similarity threshold: 0.75 against 0.85
    """
    db = get_db()
    return await asyncio.to_thread(_resurrect_scan_sync, db, user_id)
