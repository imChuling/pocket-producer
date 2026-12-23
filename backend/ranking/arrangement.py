"""Arrangement evidence in recorded time, independent of DAW ranking and project identity.

A signed interval sequence ignores transposition and note durations. The
simultaneous-part classifier deliberately ignores neither. Its output is a
contrast against incorrect pairings, never a probability of artistic intent.
"""

import json
from functools import lru_cache
from itertools import groupby
from pathlib import Path

import numpy as np
from scipy.ndimage import gaussian_filter1d

VERSION = "arrangement-v1"
DIM = 12


def _profile(clip, n):
    c = clip.chroma[:, :n].T.astype(float)
    c = np.maximum(c - np.median(c, axis=1, keepdims=True), 0)
    c /= np.maximum(1e-6, np.linalg.norm(c, axis=1, keepdims=True))
    active = clip.rms[:n] > max(0.001, float(np.max(clip.rms[:n])) * 0.07)
    return c * active[:, None], active


def _corr(a, b):
    a, b = a - a.mean(), b - b.mean()
    return float(a @ b / max(1e-8, np.linalg.norm(a) * np.linalg.norm(b)))


def design(left, right):
    """No beat grid, lag search, key change or resynthesis. Symmetric features."""
    if left is None or right is None:
        return None
    n = min(len(left.rms), len(right.rms))
    if n < 160:
        return None
    a, u = _profile(left, n)
    b, v = _profile(right, n)
    mask = u & v
    if mask.sum() < 70:
        return None
    x, y = a[mask], b[mask]
    joint = x.T @ y / len(x)
    baseline = np.outer(x.mean(0), y.mean(0))

    def interval(k):
        return sum(np.trace(np.roll(joint, d, axis=1)) for d in (k, -k)) / 2

    shared = float(np.trace(joint))
    local = np.sum(x * y, axis=1)
    features = [
        shared - np.trace(baseline),
        shared,
        interval(1),
        interval(5),
        interval(3) + interval(4),
        np.quantile(local, 0.25),
    ]
    for sigma in (2, 10):
        p, q = (gaussian_filter1d(t, sigma, axis=0) for t in (a, b))
        features.append(float(np.mean((p[mask] * q[mask]).sum(axis=1))))
        features.append(
            _corr(
                np.linalg.norm(np.diff(p, axis=0), axis=1),
                np.linalg.norm(np.diff(q, axis=0), axis=1),
            )
        )
    for sigma in (1, 5):
        features.append(
            _corr(
                *(
                    gaussian_filter1d(np.sqrt(np.maximum(t.onset[:n], 0)).astype(float), sigma)
                    for t in (left, right)
                )
            )
        )
    values = np.asarray(features)
    return values if np.isfinite(values).all() else None


def _phrases(clip):
    """Stable predominant notes, broken at rests. Discard flicker and held-note repetitions."""
    c, active = _profile(clip, len(clip.rms))
    c = gaussian_filter1d(c, 2, axis=0)
    notes = np.where(active & (c.max(axis=1) > 0.54), c.argmax(axis=1), -1)
    phrase = []
    gap = 0
    for pitch, items in groupby(notes):
        length = sum(1 for _ in items)
        if pitch < 0 or length < 5:
            gap += length
            continue
        if gap >= 15:
            if len(phrase) > 1:
                yield phrase
            phrase = []
        if not phrase or phrase[-1] != pitch:
            phrase.append(int(pitch))
        gap = 0
    if len(phrase) > 1:
        yield phrase


def _motifs(clip):
    runs = set()
    for notes in _phrases(clip):
        steps = [(b - a + 6) % 12 - 6 for a, b in zip(notes, notes[1:])]
        for i in range(len(steps)):
            for k in range(3, min(9, len(steps) - i) + 1):
                fragment = tuple(steps[i : i + k])
                if len(set(fragment)) >= 2 and len(set(notes[i : i + k + 1])) >= 3:
                    runs.add(fragment)
    return runs


@lru_cache(maxsize=2)
def load_model(path):
    data = json.loads(Path(path).read_text())
    weights = np.asarray(data["coefficients"], dtype=float)
    if data["version"] != VERSION or weights.shape != (DIM + 1,) or not np.isfinite(weights).all():
        raise ValueError("Invalid arrangement weights")
    return weights


def compare(left, right, weights=None):
    values = design(left, right)
    if values is None:
        return None
    n = min(len(left.rms), len(right.rms))
    shared = _motifs(left) & _motifs(right)
    same = (
        len(left.rms) == len(right.rms)
        and np.allclose(left.chroma, right.chroma, atol=0.001)
        and np.allclose(left.onset, right.onset, atol=0.001)
    )
    return {
        "same_preview": bool(same),
        "motif_steps": max(map(len, shared), default=0),
        "overlap": round(float(np.mean(_profile(left, n)[1] & _profile(right, n)[1])), 3),
        "support": round(float(values @ weights[:-1] + weights[-1]), 3)
        if weights is not None
        else None,
    }


def decide(left, right, cues, part_scores):
    """Propose an audition, separately requiring corroboration for a project draft."""
    keep = {"mode": "separate", "group": False}
    roles = {left, right}
    if not roles <= {"voice", "lead", "bed", "pulse"} or "voice" not in roles:
        return keep
    valid = [
        (c, s)
        for c, s in zip(cues, part_scores, strict=True)
        if c and s is not None and np.isfinite(s)
    ]
    if not valid or any(c.get("same_preview") for c, s in valid):
        return keep
    recurring = sum(s > 0 for c, s in valid) * 2 > len(valid) and len(valid) >= 2
    motif = max(c["motif_steps"] for c, s in valid)
    if roles <= {"voice", "lead"}:
        # A short turn can recur by chance, especially with vibrato. Require
        # corroboration across windows before proposing a draft.
        consistent = recurring and min(s for _, s in valid) > 0
        strong = sum(s >= 0.8 for _, s in valid) >= 2
        if motif >= 6 or (motif >= 4 and consistent) or (consistent and strong):
            return {
                "mode": "answer",
                "group": bool(
                    left == right == "voice"
                    and motif >= 4
                    and consistent
                    and strong
                    and len(valid) >= 3
                ),
            }
        return keep
    supports = [
        c["support"]
        for c, s in valid
        if c["support"] is not None and c["overlap"] >= 0.25 and s > 0
    ]
    convincing = sum(s >= 1 for s in supports)
    if recurring and (convincing or np.median([s for _, s in valid]) >= 1):
        return {"mode": "layer", "group": bool(convincing >= 2 and convincing * 2 > len(valid))}
    return keep


def draft_pairs(rows, assigned=()):
    """Conflicting links stay suggestions. Never join projects via transitive similarity."""
    from collections import Counter

    used = set(assigned)
    pending = [
        r
        for r in rows
        if r["group"]
        and r["mode"] in {"layer", "answer"}
        and r["a"] != r["b"]
        and r["a"] not in used
        and r["b"] not in used
    ]
    counts = Counter(x for r in pending for x in (r["a"], r["b"]))
    return [r for r in pending if counts[r["a"]] == counts[r["b"]] == 1]
