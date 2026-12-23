"""Attach stored representations (audio, chroma, beat frames, text) to rank candidates.

- The lookup is scoped to the authenticated owner, so it never returns
  another user's representations.
- A value already set on a candidate is kept, not overwritten.
"""

from bson import ObjectId
from bson.errors import InvalidId

from ranking.schemas import RankRequest


def attach_audio_embeddings(db, user_id: str, request: RankRequest) -> RankRequest:
    wanted: dict[str, ObjectId] = {}
    for candidate in request.candidates:
        if (
            candidate.audio_embedding is not None
            and candidate.text_embedding is not None
            and candidate.chroma_vector is not None
            and candidate.beat_frames is not None
        ):
            continue
        try:
            wanted[candidate.fragment_id] = ObjectId(candidate.fragment_id)
        except (InvalidId, TypeError):
            continue
    if not wanted:
        return request
    # Beat Fit only compares stored frames. Fusion also logs beat signals,
    # so it must keep the full projection.
    projection = {"representations.beat_frames": 1}
    if request.model_id != "beat-fit-v1":
        projection.update({
            "representations.audio_semantic.vector": 1,
            "representations.chroma.vector": 1,
            "embedding": 1,
        })
    docs = db["fragments"].find(
        {"_id": {"$in": list(wanted.values())}, "user_id": user_id},
        projection,
    )
    audio_vectors: dict[str, list[float] | None] = {}
    chroma_vectors: dict[str, list[float] | None] = {}
    beat_frames: dict[str, dict | None] = {}
    text_vectors: dict[str, list[float] | None] = {}
    for doc in docs:
        fragment_id = str(doc["_id"])
        representations = doc.get("representations") or {}
        audio_vectors[fragment_id] = (representations.get("audio_semantic") or {}).get("vector")
        chroma_vectors[fragment_id] = (representations.get("chroma") or {}).get("vector")
        beat_frames[fragment_id] = representations.get("beat_frames")
        # The legacy `embedding` field is the voyage-3 TEXT representation.
        text_vectors[fragment_id] = doc.get("embedding")
    for candidate in request.candidates:
        if candidate.audio_embedding is None:
            vector = audio_vectors.get(candidate.fragment_id)
            if vector:
                candidate.audio_embedding = list(vector)
        if candidate.chroma_vector is None:
            vector = chroma_vectors.get(candidate.fragment_id)
            if vector:
                candidate.chroma_vector = list(vector)
        if candidate.beat_frames is None:
            record = beat_frames.get(candidate.fragment_id)
            if record:
                candidate.beat_frames = dict(record)
        if candidate.text_embedding is None:
            vector = text_vectors.get(candidate.fragment_id)
            if vector:
                candidate.text_embedding = list(vector)
    return request
