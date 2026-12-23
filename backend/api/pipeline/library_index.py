"""Process-local feature index. Mongo remains authoritative for every search."""

import json
from collections import OrderedDict
from itertools import islice
from threading import Lock

from ranking.library_match import describe, fingerprint

FIELDS = {
    "role_hint": 1,
    "tags": 1,
    "user_edited_fields": 1,
    "representations.audio_semantic.input_sha256": 1,
    "representations.audio_semantic.revision": 1,
    "representations.audio_semantic.created_at": 1,
    "representations.beat_frames.revision": 1,
}

_cache = OrderedDict()
_lock = Lock()


class LibraryIndex:
    def __init__(self, collection, query, model, projection, prepare):
        self.collection = collection
        self.query = query
        self.model = model
        self.projection = {
            **projection,
            **{k: v for k, v in FIELDS.items() if not k.startswith("representations.beat_frames.")},
        }
        self.prepare = prepare

    def key(self, d):
        reps = d.get("representations") or {}
        audio = reps.get("audio_semantic") or {}
        fields = d.get("user_edited_fields") or []
        return (
            self.model.clock,
            self.query["user_id"],
            d["_id"],
            audio.get("input_sha256"),
            audio.get("revision"),
            audio.get("created_at"),
            (reps.get("beat_frames") or {}).get("revision"),
            d.get("role_hint"),
            json.dumps(d.get("tags")) if "tags" in fields else None,
        )

    def fetch(self, ids):
        # Only ids from the owner-filtered cursor. Recheck ready status and owner.
        return self.collection.find({**self.query, "_id": {"$in": list(ids)}}, self.projection)

    def scan(self, headers):
        it = iter(headers)
        while block := list(islice(it, 128)):
            missing = []
            hits = []
            with _lock:
                for d in block:
                    k = self.key(d)
                    if k in _cache:
                        _cache.move_to_end(k)
                        hits.append(_cache[k])
                    else:
                        missing.append(d["_id"])
            yield from hits
            if not missing:
                continue
            for raw in self.fetch(missing):
                k = self.key(raw)
                doc = self.model.route(self.prepare(raw))
                compact = {
                    name: doc[name]
                    for name in ("_id", "type", "role_hint", "tags", "user_edited_fields")
                    if name in doc
                }
                compact.update(
                    _index_key=k,
                    _fingerprint=fingerprint(doc),
                    _descriptor=describe(self.model, doc),
                )
                # Do not freeze an unresolved role during cold encoder startup.
                if k[3] and (
                    doc.get("role_hint") or "tags" in (raw.get("user_edited_fields") or [])
                ):
                    with _lock:
                        _cache[k] = compact
                        if len(_cache) > 16384:
                            _cache.popitem(last=False)
                yield compact

    def refresh(self, selected):
        expected = {d["_id"]: d for d in selected}
        if not expected:
            return
        for raw in self.fetch(expected):
            prev = expected[raw["_id"]]
            if self.key(raw) != prev["_index_key"]:
                continue
            if fingerprint(raw) != prev["_fingerprint"]:
                with _lock:
                    _cache.pop(prev["_index_key"], None)
                continue
            fresh = self.model.route(self.prepare(raw))
            if any(fresh.get(k) != prev.get(k) for k in ("tags", "role_hint")):
                continue
            yield fresh
