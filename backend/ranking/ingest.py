"""Online MS-CLAP encoding for newly uploaded audio fragments.

- Keeps the fragment library rank-ready: /api/ranking/rank reads
  representations.audio_semantic.vector via attach_audio_embeddings, and the
  audio rankers leave out a fragment without it.
- Mirrors scripts/backfill_representations.py, which remains the recovery
  path for fragments uploaded while CLAP was disabled.
"""

import asyncio
import logging

logger = logging.getLogger(__name__)

TARGET_SAMPLE_RATE = 44100
CHROMA_REVISION = "chroma-cqt-mean-v1"

def chroma_record(waveform, sample_rate: int, input_sha256: str) -> dict:
    """12-dim mean chroma profile for harmonic-fit-v1, with lineage fields."""
    from ranking.harmonic_probe import chroma_from_audio

    return {
        "model_id": CHROMA_REVISION,
        "revision": CHROMA_REVISION,
        "input_sha256": input_sha256,
        "vector": chroma_from_audio(waveform, sample_rate),
    }


def beat_frames_record(waveform, sample_rate: int) -> dict:
    """Frame analysis of the fragment's first 10 s for beat-fit-v1.

    Uses the opening, not the busiest part: fragments are inserted at the
    start of the timeline and heard from their first beat.
    """
    import os

    from ranking import beat_sync

    weights = os.getenv("POCKET_SKETCH_WEIGHTS")
    if weights:
        from ranking.sketch_match import load_model

        node = load_model(weights)
        for field in ("library", "harmonic", "melody", "guard", "joint", "clock"):
            node = getattr(node, field, None)
        if node is not None:
            return beat_sync.encode_frames(beat_sync.frames(waveform, sample_rate, bass=True))
    return beat_sync.encode_frames(beat_sync.frames(waveform, sample_rate))


def _get_adapter():
    from ranking.adapters import shared

    adapter = shared.get_msclap()
    if adapter is None:
        raise RuntimeError("CLAP is disabled on this server (POCKET_ENABLE_CLAP != 1)")
    return adapter


def _encode_sync(db, user_id: str, fragment_id: str, gcs_uri: str, recording=None) -> str:
    from bson import ObjectId

    from ranking.adapters.base import audio_sha256, encode_with_lineage
    from tools.recording import Recording

    sample_rate = TARGET_SAMPLE_RATE
    waveform = (recording or Recording(gcs_uri)).samples(sample_rate)

    oid = ObjectId(fragment_id)
    doc = db["fragments"].find_one(
        {"_id": oid, "user_id": user_id},
        {"representations.audio_semantic.input_sha256": 1,
         "representations.audio_semantic.revision": 1,
         "representations.chroma.revision": 1,
         "representations.beat_frames.revision": 1},
    )
    if doc is None:
        return "missing"

    adapter = _get_adapter()
    input_hash = audio_sha256(waveform, sample_rate)
    representations = doc.get("representations") or {}
    existing = representations.get("audio_semantic") or {}
    chroma_current = (representations.get("chroma") or {}).get("revision") == CHROMA_REVISION
    from ranking.beat_sync import BEAT_FRAMES_REVISION

    beats_current = (
        (representations.get("beat_frames") or {}).get("revision") == BEAT_FRAMES_REVISION
    )
    audio_current = (
        existing.get("input_sha256") == input_hash
        and existing.get("revision") == adapter.model_card.revision
    )
    if audio_current and chroma_current and beats_current:
        return "skipped"
    from tools.analysis_startup import gate

    if audio_current:
        gate.wait_features()
        # Only the cheap, model-free records are stale: do not re-run CLAP.
        updates = {}
        if not chroma_current:
            updates["representations.chroma"] = chroma_record(waveform, sample_rate, input_hash)
        if not beats_current:
            updates["representations.beat_frames"] = beat_frames_record(waveform, sample_rate)
        db["fragments"].update_one({"_id": oid, "user_id": user_id}, {"$set": updates})
        return "encoded"

    from ranking.adapters import shared

    with shared.infer_lock:
        record = encode_with_lineage(adapter, waveform, sample_rate)
    # Never hold the inference lock while waiting for the librosa preflight.
    gate.wait_features()
    db["fragments"].update_one(
        {"_id": oid, "user_id": user_id},
        {"$set": {
            "representations.audio_semantic": record.model_dump(),
            "representations.chroma": chroma_record(waveform, sample_rate, input_hash),
            "representations.beat_frames": beat_frames_record(waveform, sample_rate),
        }},
    )
    return "encoded"


async def encode_audio_representation(
    db, user_id: str, fragment_id: str, gcs_uri: str, recording=None
) -> str:
    """Encode one fragment's audio into its stored representations.

    Writes audio_semantic, chroma and beat_frames as needed. Returns:
    - "encoded": at least one record was written.
    - "skipped": all three were already current.
    - "missing": the user has no such fragment.
    """
    return await asyncio.to_thread(_encode_sync, db, user_id, fragment_id, gcs_uri, recording)
