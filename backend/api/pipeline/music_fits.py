"""Model-led experiment. Only a musician's confirmation can change membership."""

import asyncio
import logging
import os

from fastapi import HTTPException

from ranking.cross_role import find_fits
from ranking.part_match import load_network

logger = logging.getLogger(__name__)
MAX_FITS_POOL = 100
PROJECTION = {
    "title": 1,
    "tags": 1,
    "user_edited_fields": 1,
    "project_id": 1,
    "key": 1,
    "bpm": 1,
    "role_hint": 1,
    "audio_features.bpm": 1,
    "audio_features.estimated_key": 1,
    "audio_features.estimated_mode": 1,
    "type": 1,
    "representations.audio_semantic.vector": 1,
    "representations.beat_frames": 1,
}


async def finish_local_capture(db, current, features, text):
    from ..routes.ranking import _service
    from .processing import save_analysis_fields, wait_for_clap

    fields = {
        "status": "ready",
        "pipeline_step": "done",
        "grouping_pending": False,
        "role_hint": None,
        "detected_part": None,
    }
    if text:
        fields["text"] = text
    if features:
        fields["audio_features"] = features
        fields["bpm"] = features.get("bpm")
        key = features.get("estimated_key")
        fields["key"] = key + "m" if key and features.get("estimated_mode") == "minor" else key
    # Do not hold playback hostage to a cold audio tower. Fits can use a
    # vector that arrives later. A missing probe never triggers a text call.
    await wait_for_clap(str(current["_id"]), 1.5)
    doc = await asyncio.to_thread(
        db["fragments"].find_one,
        current,
        {
            "representations.audio_semantic.vector": 1,
            "tags": 1,
            "user_edited_fields": 1,
            "emotions": 1,
            "themes": 1,
            "style": 1,
        },
    )
    if not doc:
        return
    vector = ((doc.get("representations") or {}).get("audio_semantic") or {}).get("vector")
    if isinstance(vector, list) and vector:
        try:
            fields["role_hint"] = _service.ready_role(vector)
        except (ValueError, TypeError):
            logger.info("No usable local part hint")
    if not features and not vector:
        fields.update(status="error", pipeline_step="error")
    tags = []
    if fields["role_hint"]:
        tags.append(fields["role_hint"])
    if fields.get("bpm"):
        tags.append("beat sketch")
    if (features or {}).get("onset_density", 0) > 4:
        tags.append("rhythmic")
    if not doc.get("tags"):
        fields["tags"] = tags or ["audio sketch"]
    # Keep the creator's existing descriptions on reanalysis.
    for name in ("emotions", "themes", "style"):
        if name not in doc:
            fields[name] = []
    await asyncio.to_thread(save_analysis_fields, db, current, fields)


def retrieval_input(doc, ready_role):
    """Revisit a late vector without changing the user's card or old project."""
    fields = doc.get("user_edited_fields") or []
    result = dict(doc, role_hint=None)
    if "tags" not in fields:
        vector = ((doc.get("representations") or {}).get("audio_semantic") or {}).get("vector")
        hint = doc.get("role_hint")
        if not hint and vector:
            try:
                hint = ready_role(vector)
            except (ValueError, TypeError):
                pass
        result.update(tags=[hint] if hint else [], role_hint=hint)
    measured = doc.get("audio_features") or {}
    if "bpm" not in fields:
        result["bpm"] = measured.get("bpm")
    if "key" not in fields:
        key = measured.get("estimated_key")
        result["key"] = key + "m" if key and measured.get("estimated_mode") == "minor" else key
    return result


def suggestions(db, user_id, oid, target="any", search="related"):
    sketch = None
    if search in ("across", "compare", "harmony"):
        from ranking.sketch_match import load_model

        path = os.getenv("POCKET_SKETCH_WEIGHTS")
        sketch = load_model(path) if path else None
        if sketch is None or (search == "compare" and sketch.library is None):
            return {"fits": [], "reason": "sketch_unavailable", "search": search}

    from ..routes.ranking import _service
    from .fusion_grouping import fusion_weights

    audio = {
        "user_id": user_id,
        "type": "audio",
        "status": "ready",
        "audio_url": {"$exists": True, "$ne": None},
    }
    collection = db["fragments"]
    source = collection.find_one({**audio, "_id": oid}, PROJECTION)
    if not source:
        raise HTTPException(404, "Ready recording not found")
    reps = source.get("representations") or {}
    if not (reps.get("audio_semantic") or {}).get("vector") or not reps.get("beat_frames"):
        return {"fits": [], "reason": "missing_audio"}
    query = {
        **audio,
        "_id": {"$ne": oid},
        "representations.audio_semantic.vector": {"$exists": True},
        "representations.beat_frames": {"$exists": True},
    }
    refresh = None
    if sketch is None or sketch.library is None:
        cursor = (
            collection.find(query, PROJECTION)
            .sort([("created_at", -1), ("_id", -1)])
            .limit(MAX_FITS_POOL)
        )
        peers = (retrieval_input(doc, _service.ready_role) for doc in cursor)
    else:
        from itertools import chain, islice

        from .library_index import FIELDS, LibraryIndex

        index = LibraryIndex(
            collection, query, sketch, PROJECTION, lambda d: retrieval_input(d, _service.ready_role)
        )
        headers = iter(collection.find(query, FIELDS).batch_size(128))
        first = list(islice(headers, 9))
        if len(first) < 9:
            peers = (index.prepare(d) for d in index.fetch(d["_id"] for d in first))
        else:
            peers = index.scan(chain(first, headers))
            refresh = index.refresh
    try:
        weights = fusion_weights()
    except (OSError, ValueError, KeyError):
        return {"fits": [], "reason": "missing_model"}
    matches = find_fits(
        retrieval_input(source, _service.ready_role),
        peers,
        weights,
        refresh=refresh,
        compare_only=search == "compare",
        harmony=search == "harmony",
        network=load_network(os.getenv("POCKET_PART_MATCH_WEIGHTS")),
        target=target,
        sketch=sketch,
        personal=bool(os.getenv("POCKET_SKETCH_WEIGHTS")),
    )
    if sketch is not None:
        result = {"fits": matches, "reason": None if matches else "uncertain", "search": search}
        if search == "across" and sketch.library is not None and refresh is not None:
            result["can_compare"] = True
        if search in ("across", "compare") and getattr(sketch.library, "harmonic", None):
            result["can_harmonize"] = True
        return result
    return {"fits": matches, "reason": None if matches else "no_match"}


async def confirm_pair(
    db, user_id, oid, other, target="any", search="related", edit=None, follow_drift=True,
    *, allow_drift=True,
):
    from tools import project_store

    if oid == other:
        raise HTTPException(400, "Choose two different recordings")
    data = await asyncio.to_thread(suggestions, db, user_id, oid, target, search)
    match = next((r for r in data["fits"] if r["id"] == str(other)), None)
    if not match or not match["can_pair"]:
        raise HTTPException(409, "This pairing changed. Refresh the suggestions.")
    initial = {}
    if search == "harmony":
        options = [match.get("edit"), *(match[k]["edit"] for k in ("original", "explore", "timing", "pitch") if k in match)]
        if not edit or edit not in options:
            raise HTTPException(409, "The proposed edit changed. Listen again.")
        initial["initial_mix"] = dict(
            left=str(oid), right=str(other), balance=50, loop=False, revision=1, **edit
        )
        if "drift_ms" in edit:
            initial["initial_mix"]["follow_drift"] = allow_drift and follow_drift
            if not allow_drift:
                initial["initial_mix"]["drift_ms"] = [0] * 5
    response = await project_store.create(
        db,
        user_id,
        [oid, other],
        "Pair with " + match["title"][:64],
        "You chose to keep these two recordings together.",
        ["cross_role_fit"],
        ready_audio_only=True,
        **initial,
    )
    if not response.get("project_id") or response.get("already_grouped"):
        raise HTTPException(409, "Membership changed. Refresh the suggestions.")
    pid = response["project_id"]
    try:
        from bson import ObjectId

        await project_store.refresh_score(
            db,
            user_id,
            ObjectId(pid),
            next_action={
                "action": "Listen to both parts, then solo each one to compare their entrances.",
                "estimated_time": "5 min",
            },
        )
    except Exception:
        logger.warning("Project saved without a refreshed score", exc_info=True)
    return {"project_id": pid}
