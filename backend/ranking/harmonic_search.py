"""User-requested harmonic audition. Positive lag delays the right part.

One chromatic transposition per pair. The optional vocal model can also
correct local drift within a bounded monotone time map. No cyclic wrapping.
"""

from dataclasses import dataclass

import numpy as np
from scipy.special import softmax

from ranking import beat_sync

STEP = 10
LAGS = np.arange(-5, 6)
SHIFTS = np.arange(-5, 7)
ZERO = (5, 5)
MS = STEP * beat_sync.HOP_LENGTH * 1000 / beat_sync.SAMPLE_RATE
N = 17
TRIADS = np.stack(
    [np.roll(np.isin(np.arange(12), [0, t, 7]), k) for t in (3, 4) for k in range(12)]
).astype(float)
ROTATE = (np.arange(12)[None, :] - SHIFTS[:, None]) % 12


def unit(x):
    return x / np.maximum(np.linalg.norm(x, axis=-1, keepdims=True), 1e-7)


@dataclass
class Profile:
    channels: np.ndarray
    sound: np.ndarray
    edge: np.ndarray


def profile(clip):
    if clip is None or len(clip.rms) < 25 * STEP:
        return None
    n = len(clip.rms) // STEP

    def pool(x):
        return x[..., : n * STEP].reshape(*x.shape[:-1], n, STEP).mean(-1).astype(float)

    pitch = pool(clip.chroma).T
    pitch = np.maximum(pitch - np.median(pitch, axis=1, keepdims=True), 0)
    level = pool(clip.rms)
    sound = (level > max(beat_sync.SILENT_RMS, 0.08 * level.max())) & (pitch.max(1) > 1e-6)
    if sound.sum() < 10:
        return None
    p = unit(pitch) * sound[:, None]
    sharp = unit(p * p)
    triads = softmax(5 * (p @ TRIADS.T), axis=1) @ TRIADS
    chord = unit(triads) * sound[:, None]
    center = p - p.sum(0) / sound.sum() * sound[:, None]
    delta = np.diff(p, axis=0, prepend=p[:1])
    edge = np.linalg.norm(delta, axis=1)
    # A peak followed by a held note is more informative than a passing tone.
    stable = sharp * np.r_[np.sum(p[1:] * p[:-1], 1), 0][:, None]
    return Profile(np.stack([p, unit(center), sharp, chord, delta, stable]), sound, edge)


def grid(a, b):
    # Cross-correlate through zero padding. The overlap mask excludes rests.
    n = len(a.sound)
    indices = np.arange(n)[None, :] - LAGS[:, None]
    good = (indices >= 0) & (indices < len(b.sound))
    idx = indices.clip(0, len(b.sound) - 1)
    mask = good & a.sound[None, :] & b.sound[idx]
    total = mask.sum(1).clip(min=8)

    def corr(i, j, w=mask):
        x = a.channels[i]
        y = b.channels[j][idx]
        joint = x.T @ (y * w[:, :, None])
        return joint[:, np.arange(12), ROTATE].sum(-1) / total[:, None]

    raw = corr(0, 0)
    left = corr(2, 3)
    right = corr(3, 2)
    hold = (corr(5, 3) + corr(3, 5)) / 2
    first = corr(0, 0, mask & (np.arange(n) < n // 2))
    edge = (a.edge * b.edge[idx] * good).sum(1) / total
    rests = (
        np.abs(np.diff(a.sound.astype(float)))
        * np.abs(np.diff(b.sound[idx].astype(float), axis=1))
        * good[:, 1:]
        * good[:, :-1]
    ).sum(1) / total
    layers = [
        raw,
        corr(1, 1),
        corr(2, 2),
        corr(3, 3),
        (left + right) / 2,
        hold,
        corr(4, 4, mask & np.pad(mask[:, :-1], ((0, 0), (1, 0)))),
        np.minimum(first, raw - first) * 2,
        edge[:, None],
        rests[:, None],
        mask.sum(1)[:, None] / good.sum(1)[:, None],
    ]
    for k in range(1, 7):
        layers.append((np.roll(raw, k, axis=1) + np.roll(raw, -k, axis=1)) / 2)
    return np.stack(np.broadcast_arrays(*layers), axis=-1)


class Harmonic:
    def __init__(self, data):
        self.w = np.asarray(data["weights"], float)
        if self.w.shape != (N,) or not np.isfinite(self.w).all() or max(abs(self.w)) > 1000:
            raise ValueError("Invalid harmonic model")

        from ranking.melody_fit import Melody

        self.melody = Melody(data["melody"]) if "melody" in data else None
        self.placement = None
        if "placement" in data:
            self.placement = np.asarray(data["placement"], float)
            if (
                self.placement.shape != (N + 2,)
                or not np.isfinite(self.placement).all()
                or max(abs(self.placement)) > 1000
            ):
                raise ValueError("Invalid placement model")

    def choose(self, g, a=None, b=None):
        z = g @ self.w
        # Avoid gratuitous edits and optimising over tiny sounding fragments.
        valid = g[:, :, 10] >= 0.32
        if not valid.any():
            return None
        score = np.where(valid, z - 0.05 * np.abs(SHIFTS) - 0.08 * np.abs(LAGS[:, None]), -np.inf)
        if self.placement is not None:
            alignment = placement_grid(g, a, b) @ self.placement
            score = np.where(valid, alignment, -np.inf)
        i, j = np.unravel_index(score.argmax(), score.shape)
        return (
            float(z[i, j] if self.placement is not None else score[i, j]),
            int(SHIFTS[j]),
            int(round(LAGS[i] * MS)),
            g[i, j],
        )


def entrances(a, b):
    """Full resolution onset coincidence plus change in loudness."""

    def curves(c):
        return np.stack([np.sqrt(np.maximum(0, c.onset)), np.gradient(np.log(0.003 + c.rms))])

    left, right = curves(a), curves(b)
    out = []
    for lag in LAGS * STEP:
        x, y = left[:, max(0, lag) :], right[:, max(0, -lag) :]
        n = min(x.shape[1], y.shape[1])

        def centered(z):
            return unit(z[:, :n] - z[:, :n].mean(1, keepdims=True))

        out.append((centered(x) * centered(y)).sum(1))
    return np.array(out)


def placement_grid(g, a, b):
    timing = entrances(a, b)
    return np.concatenate([g, np.broadcast_to(timing[:, None, :], (*g.shape[:2], 2))], axis=2)


def propose(head, view, other, query, clip, voice=None, *, defer=False):
    g = grid(view, other)
    if voice is not None and head.melody.guard and head.melody.guard.joint:
        if not (g[:, :, 10] >= 0.32).any():
            return None
        return head.melody.guard.joint.propose(head, query, clip, other, g, voice, defer)
    trial = head.choose(g, query, clip)
    if not trial:
        return None
    score, steps, ms, features = trial
    if voice is None:
        return score, steps, ms, features, None
    steps, features, confidence, support = head.melody.choose(voice, clip, g, trial)
    score = float(features @ head.w + 2 * support)
    return score, steps, ms, features, (confidence, support)


def audition(source, peers, role, head, refresh, personal):
    """A separate, explicit exploration path. Never populates automatic recommendations."""
    from itertools import islice

    from ranking.cross_role import _taste
    from ranking.sketch_match import extract, instrument
    from tools.part_evidence import _frames

    query = _frames(source)
    view = profile(query)
    x = extract(query)
    kind = instrument(source)
    if view is None or x is None or kind == "drums":
        return []
    # Cheap transposition-invariant prescreen. Bound the costly time search.
    rotated = x[2][ROTATE]
    chosen = []
    it = iter(peers)
    while batch := list(islice(it, 128)):
        for doc in batch:
            k = instrument(doc)
            if k == "drums" or (kind and k == kind) or role(source) == role(doc) == "voice":
                continue
            if "_descriptor" in doc:
                desc = doc["_descriptor"]
                y = desc[0] if desc is not None else None
            else:
                y = extract(_frames(doc))
            if y is not None:
                chosen.append((float(np.max(rotated @ y[2])), doc))
        chosen.sort(key=lambda r: (-r[0], str(r[1]["_id"])))
        del chosen[64:]
    docs = [d for _, d in chosen]
    voice = head.melody.encode(query) if head.melody and role(source) == "voice" else None
    scored = []
    for doc in refresh(docs) if refresh is not None else docs:
        clip = _frames(doc)
        other = profile(clip)
        if other is None:
            continue
        proposal = propose(head, view, other, query, clip, voice, defer=True)
        if proposal is not None:
            scored.append((proposal, doc))
    if scored and isinstance(scored[0][0][0], tuple):
        from ranking.joint_fit import combine

        scores = combine([item[0] for item, _ in scored], head.melody.guard.joint.mix)
        scored = [((s, *item[1:]), doc) for s, (item, doc) in zip(scores, scored)]
    scored.sort(key=lambda pair: (-pair[0][0], str(pair[1]["_id"])))
    result = []
    for (_, steps, ms, features, melody), doc in scored[:12]:
        if melody is not None:
            from ranking.melody_fit import follow

            clip = _frames(doc)
            if len(melody) == 3:
                model = head.melody.guard.joint.intent
                state, ms, locked = model.align(query, clip, steps, melody[2])
                melody = (*melody[:2], state, locked)
            ms, curve = follow(query, clip, steps, ms, head.melody.threshold, head.melody.guard)
        row = dict(
            id=str(doc["_id"]),
            title=doc.get("title") or "Untitled recording",
            role=role(doc),
            complement=False,
            can_pair=not source.get("project_id") and not doc.get("project_id"),
            edit=dict(semitones=steps, offset_ms=ms),
        )
        if personal:
            taste = _taste(source, doc, include_motion=True).get("taste", [])
            if len(taste) == 20:
                row["taste"] = (
                    taste
                    + np.clip([*features[[1, 4, 5, 9]], abs(steps) / 6, abs(ms) / 1250], -1, 1)
                    .round(3)
                    .tolist()
                )
        if melody is not None:
            row["edit"]["drift_ms"] = curve
            if len(melody) == 4:
                row["timing_decision"] = "adjust" if ms or any(curve) else melody[2]
            if "taste" in row:
                confidence, support = melody[:2]
                row["taste"] += np.round(
                    [confidence, support, np.mean(np.abs(np.diff([0, *curve]))) / 160, steps / 6], 3
                ).tolist()
            if head.melody.guard:
                from ranking.preserve import variants

                locked = melody[3] if len(melody) == 4 else None
                variants(row, head, voice, query, _frames(doc), locked)
                if head.melody.guard.joint and instrument(doc) in ("piano", "guitar"):
                    row["instrument"] = instrument(doc)
        result.append(row)
    return result
