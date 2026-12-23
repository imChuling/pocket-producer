"""Experimental full-library retrieval. Only stored analysis is used."""

import hashlib
import json
from collections import OrderedDict
from dataclasses import dataclass
from itertools import islice
from threading import Lock

import numpy as np
from scipy.special import expit

from ranking import beat_sync
from ranking import pulse_match as pm
from ranking import sketch_match as sm

SIZES = (9, 16, 32, 64, 100)
TRIADS = np.stack(
    [np.roll(np.isin(np.arange(12), [0, t, 7]).astype(float), k) for t in (3, 4) for k in range(12)]
)


def batch(a, others):
    """Vectorized equivalent of sketch_match.compare for a bounded block."""
    cols = []
    for i in (0, 1):
        x, u, s = a[i]
        y, v, t = map(np.asarray, zip(*(b[i] for b in others)))
        similarity = y @ x
        cols.extend(
            [
                similarity,
                v @ u,
                np.minimum(s, t),
                np.maximum(s, t),
                s * t * similarity,
                np.sqrt(y * x).sum(axis=1),
            ]
        )
    for i in (2, 3):
        x = a[i]
        y = np.stack([b[i] for b in others])
        cols.extend([y @ x, *(y @ ((np.roll(x, k) + np.roll(x, -k)) * 0.5) for k in (1, 2, 5, 6))])
    return np.column_stack(cols)


def evidence(model, query, others, percussion):
    a, clock = query
    xs, clocks = zip(*others)
    x = batch(a, xs)
    grid = np.stack(clocks)
    p = x[:, :12] @ model.prior.pulse[:-1] + model.prior.pulse[-1]
    h = x[:, 12:] @ model.tonal[:-1] + model.tonal[-1]
    near = pm.agreement(clock, grid.T)
    concentration = grid.max(1) * clock.max()
    tight = grid @ clock
    drum = np.asarray(percussion, dtype=float)
    # Expose weak pitch evidence separately. Percussion skips all pitch inputs.
    return np.column_stack(
        (
            p,
            expit(p),
            near,
            np.log(near + 1e-4),
            tight,
            concentration,
            np.minimum(expit(p), near),
            (1 - drum) * h,
            (1 - drum) * expit(h),
            (1 - drum) * np.minimum(h, 0),
            drum,
        )
    )


def _tracks(clip):
    # Half-second windows. Rest boundaries and pitch-class motion are proxies.
    width = round(0.5 * beat_sync.SAMPLE_RATE / beat_sync.HOP_LENGTH)
    n = len(clip.onset) // width
    stop = n * width
    level = clip.rms[:stop].reshape(n, width).mean(1)
    sound = level > max(beat_sync.SILENT_RMS, 0.1 * np.median(level))
    pitch = clip.chroma[:, :stop].reshape(12, n, width).mean(2).T.astype(float)
    pitch = np.maximum(pitch - np.median(pitch, axis=1, keepdims=True), 0) * sound[:, None]
    pitch /= np.maximum(pitch.sum(1, keepdims=True), 1e-8)
    chords = pitch @ TRIADS.T
    chords -= chords.mean(1, keepdims=True)
    motion = np.diff(pitch.argmax(1))
    # Circular motion, no octave or melody transcription.
    move = np.sin(motion * np.pi / 6) * pitch[1:].max(1) * pitch[:-1].max(1)
    attacks = clip.onset[:stop].reshape(n, width).mean(1)
    boundaries = np.abs(np.diff(sound.astype(float)))
    return chords, move, boundaries, sound, attacks


def motion(left, right):
    a, m, g, s, x = _tracks(left)
    b, movement, h, t, y = _tracks(right)
    n = min(len(s), len(t))

    def cos(u, v):
        return (u * v).sum() / max(1e-9, np.linalg.norm(u) * np.linalg.norm(v))

    def change(c):
        return np.linalg.norm(np.diff(c[:n], axis=0), axis=1)

    def centered(v):
        return v[:n] - v[:n].mean()

    return np.array(
        [
            cos(np.diff(a[:n], axis=0), np.diff(b[:n], axis=0)),
            cos(m[: n - 1], movement[: n - 1]),
            cos(g[: n - 1], h[: n - 1]),
            cos(change(a), change(b)),
            cos(centered(x), centered(y)),
            np.mean(s[:n] != t[:n]),
        ]
    )


_features = OrderedDict()
_lock = Lock()


def fingerprint(doc):
    record = (doc.get("representations") or {}).get("beat_frames")
    if not isinstance(record, dict):
        return None
    try:
        return hashlib.sha256(
            json.dumps(record, sort_keys=True, separators=(",", ":")).encode()
        ).digest()
    except (TypeError, ValueError, OverflowError):
        return None


def describe(model, doc):
    digest = fingerprint(doc)
    if digest is None:
        return None
    key = model.clock, digest
    with _lock:
        if key in _features:
            _features.move_to_end(key)
            return _features[key]
    clip = beat_sync.decode_frames(doc["representations"]["beat_frames"])
    x = sm.extract(clip)
    result = None if x is None else (x, model.clock.predict(clip))
    context = getattr(getattr(model, "library", None), "context", None)
    if result is not None and context is not None:
        result += (context.meter.predict(clip),)
    with _lock:
        _features[key] = result
        if len(_features) > 2048:
            _features.popitem(last=False)
    return result


def legacy(features, prior):
    drums = features[..., 10].astype(bool)
    raw = features[..., 1] * np.where(drums, 1, features[..., 8])
    return np.log(np.maximum(prior.strength(raw, drums, 8), 1e-12))


class Library:
    def __init__(self, data):
        from ranking.harmonic_search import Harmonic
        from ranking.music_context import Agreement, Context

        self.harmonic = Harmonic(data["harmonic"]) if "harmonic" in data else None
        self.agreement = Agreement(data["agreement"]) if "agreement" in data else None
        if self.agreement is not None and "context" not in data:
            raise ValueError("Missing context for joint calibration")

        self.context = Context(data["context"]) if "context" in data else None
        self.sizes = (*SIZES, 200) if data.get("extended") is True else SIZES
        for key, size in (("gate", 12), ("sequence", 7), ("cuts", len(self.sizes))):
            v = np.asarray(data[key], float)
            if v.shape != (size,) or not np.isfinite(v).all() or np.max(abs(v)) > 1e5:
                raise ValueError("Invalid library head")
            setattr(self, key, v)
        self.mix = float(data.get("mix", 0))
        self.offset = float(data.get("drum_offset", 0))
        if not 0 <= self.mix <= 1 or not -1 <= self.offset <= 1:
            raise ValueError("Invalid blend")
        self.reference_cuts = None
        if "reference_cuts" in data:
            from ranking.music_context import weights

            self.reference_cuts = weights(data, "reference_cuts", (len(self.sizes),))
            if self.agreement is None or np.any(np.diff(self.reference_cuts) < 0):
                raise ValueError("Invalid reference limit")
        if np.any(np.diff(self.cuts) < 0):
            raise ValueError("Nonmonotonic cuts")

    def cutoff(self, n):
        return np.interp(n, self.sizes, self.cuts) + np.log(max(1, n / self.sizes[-1]))

    def score(self, features):
        return features @ self.gate[:-1] + self.gate[-1]

    def blended(self, features, prior):
        return (
            (1 - self.mix) * self.score(features)
            + self.mix * legacy(features, prior)
            + self.offset * features[..., 10]
        )

    def bonus(self, left, right):
        z = motion(left, right) @ self.sequence[:-1] + self.sequence[-1]
        return 0.35 * np.tanh(z)


@dataclass(frozen=True)
class Candidate:
    score: float
    drum: bool
    cutoff: float
    baseline: float
    reference: bool


def retrieve(model, source, peers, role, *, compare_only=False):
    """Keep all small pools intact. Keep at most 24 from each scoring pass."""
    it = iter(peers)
    initial = list(islice(it, 9))
    if len(initial) < 9 and not compare_only:
        return initial, None
    query = describe(model, source)
    if query is None:
        return [], {}
    from itertools import chain

    it = chain(initial, it)
    kind, first = role(source), sm.instrument(source)
    count = 0
    best = []
    reference = []
    limits = None if compare_only else model.library.reference_cuts
    while block := list(islice(it, 128)):
        count += len(block)
        docs, features, drums = [], [], []
        for doc in block:
            second = sm.instrument(doc)
            if (first and first == second) or kind == role(doc) == "voice":
                continue
            feature = doc["_descriptor"] if "_descriptor" in doc else describe(model, doc)
            if feature is not None:
                docs.append(doc)
                features.append(feature)
                drums.append("drums" in (first, second))
        if docs:
            scores = model.library.blended(
                evidence(model, query[:2], [x[:2] for x in features], drums), model.prior
            )
            baseline = scores
            if model.library.context is not None:
                scores = model.library.context.score(scores, drums, query, features)
            bound = scores
            if model.library.agreement is not None:
                bound = model.library.agreement.score(
                    baseline, scores + np.where(drums, 0.45, 0.77)
                )
            entries = list(zip(bound, docs, drums, scores, baseline, strict=True))
            if limits is not None:
                reference.extend(entries)
                reference.sort(key=lambda item: (-item[4], str(item[1]["_id"])))
                del reference[24:]
            best.extend(entries)
            best.sort(key=lambda item: (-item[0], str(item[1]["_id"])))
            del best[24:]
    cut = model.library.cutoff(count)

    # Shortlist only items that could pass with the maximum bounded adjustment.
    def possible(score, drum):
        margin = (
            (0.45 if drum else 0.77)
            if model.library.context is not None and model.library.agreement is None
            else 0
        )
        return compare_only or score + margin >= cut

    anchor_ids = set()
    if limits is not None:
        sizes = model.library.sizes
        ref_cut = np.interp(count, sizes, limits) + np.log(max(1, count / sizes[-1]))
        anchor_ids = {str(d["_id"]) for _, d, _, _, b in reference if b >= ref_cut}
        if not anchor_ids:
            return [], {}
    chosen = {
        str(d["_id"]): (d, Candidate(s, p, cut, b, str(d["_id"]) in anchor_ids))
        for upper, d, p, s, b in best + reference
        if possible(upper, p) or str(d["_id"]) in anchor_ids
    }
    return [item[0] for item in chosen.values()], {k: v[1] for k, v in chosen.items()}
