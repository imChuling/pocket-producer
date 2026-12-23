"""Opt-in meter and short-range musical context from stored frames only."""

import numpy as np
from scipy.special import softmax

from ranking import beat_sync

BINS = 96
WIDTH = 16
MULT = np.array([0.5, 1, 1.5, 2, 3, 4, 6, 8, 12, 16])
LAGS = beat_sync.SAMPLE_RATE / beat_sync.HOP_LENGTH * 0.5 * 2 ** (np.arange(BINS) / BINS)
CHANNELS = 9 * len(MULT)
_DISTANCE = np.minimum(np.arange(BINS), BINS - np.arange(BINS))
_NEAR = np.stack([np.roll((_DISTANCE <= 4).astype(float), i) for i in range(BINS)])
_FAR = np.stack([np.roll((_DISTANCE >= 11).astype(float), i) for i in range(BINS)])


def views(clip):
    """Look for a shared period across accents, energy, pitch motion and returns."""
    pitch = clip.chroma.astype(float)
    pitch = np.maximum(pitch - np.median(pitch, axis=0), 0)
    pitch /= np.maximum(np.linalg.norm(pitch, axis=0), 1e-7)
    pitch *= clip.rms > beat_sync.SILENT_RMS
    flux = np.linalg.norm(np.diff(pitch, axis=1, prepend=pitch[:, :1]), axis=0)
    rows = []
    lags = LAGS[:, None] * MULT
    freq = 4096 * MULT / LAGS[:, None]
    for curve in (clip.onset, clip.rms, flux, np.abs(np.diff(clip.rms, prepend=clip.rms[0]))):
        x = np.sqrt(curve.astype(float))
        x -= x.mean()
        x /= max(1e-7, np.linalg.norm(x))
        ac = np.correlate(x, x, "full")[len(x) - 1 :]
        spec = abs(np.fft.rfft(x, n=4096))
        for raw, pos in ((ac, lags), (spec, freq)):
            values = np.interp(pos, np.arange(len(raw)), raw, right=0)
            rows.append(values / max(1e-6, np.max(abs(values))))
    pitch -= pitch.mean(1, keepdims=True)
    ac = sum(np.correlate(c, c, "full")[len(c) - 1 :] for c in pitch)
    rows.append(np.interp(lags, np.arange(len(ac)), ac, right=0) / max(1e-7, ac[0]))
    return np.column_stack(rows)


def weights(data, key, shape):
    array = np.asarray(data.get(key), float)
    if array.shape != shape or not np.isfinite(array).all() or np.max(abs(array)) > 1e4:
        raise ValueError("Invalid context parameters")
    return array


class Meter:
    def __init__(self, data):
        self.w = weights(data, "w", (WIDTH, CHANNELS))
        self.b = weights(data, "b", (WIDTH,))
        self.head = weights(data, "head", (WIDTH,))

    def predict(self, clip):
        return softmax(np.tanh(views(clip) @ self.w.T + self.b) @ self.head)


def odds(a, others):
    # Integrate the whole distribution. Uncertain regions carry less weight.
    near = (a @ _NEAR) @ others.T
    far = (a @ _FAR) @ others.T
    return np.log((near + 0.003) / (far + 0.003))


def _cos(a, b):
    return float((a * b).sum() / max(1e-8, np.linalg.norm(a) * np.linalg.norm(b)))


def _center(x):
    return x - x.mean(0)


def _scale(clip, n, width):
    from ranking.library_match import TRIADS

    stop = n * width
    level = clip.rms[:stop].astype(float).reshape(n, width).mean(1)
    strength = np.sqrt(clip.onset[:stop].astype(float)).reshape(n, width).mean(1)
    active = level > max(beat_sync.SILENT_RMS, np.quantile(level, 0.85) * 0.10)
    pitch = clip.chroma[:, :stop].astype(float).reshape(12, n, width).mean(2).T
    pitch = np.maximum(pitch - np.median(pitch, axis=1, keepdims=True), 0) * active[:, None]
    pitch /= np.maximum(np.linalg.norm(pitch, axis=1, keepdims=True), 1e-7)
    # Retain all plausible chords and circular interval transitions.
    chords = softmax(pitch @ TRIADS.T * 3, axis=1)
    intervals = np.fft.irfft(np.fft.rfft(pitch[1:]) * np.fft.rfft(pitch[:-1]).conj(), n=12)
    intervals /= np.maximum(intervals.sum(1, keepdims=True), 1e-7)
    move = np.diff(pitch, axis=0)
    rate = np.linalg.norm(move, axis=1)
    rise = np.diff(np.log1p(level / max(beat_sync.SILENT_RMS, level.max() * 0.05)))
    rest = np.diff(active.astype(float))
    return (
        pitch,
        chords,
        np.diff(chords, axis=0),
        move,
        intervals,
        rate,
        rise,
        rest,
        strength,
        np.sqrt(level),
        np.maximum(rest, 0),
        np.maximum(-rest, 0),
    )


def temporal(a, b):
    """Symmetric multi-resolution cues. Align on the original timeline, no wrap."""
    steps = []
    for width in (10, 26):
        n = min(len(a.onset), len(b.onset)) // width
        if n < 4:
            raise ValueError("Insufficient context")
        x, y = (_scale(c, n, width) for c in (a, b))
        row = [_cos(_center(u), _center(v)) for u, v in zip(x, y, strict=True)]
        # Entrances that answer the other voice, harmonic change near a breath.
        for i, j in ((10, 11), (5, 7), (6, 5), (8, 9)):
            u, v = _center(x[i]), _center(y[i])
            r, s = _center(x[j]), _center(y[j])
            if j == 7:
                r, s = _center(abs(x[j])), _center(abs(y[j]))
            row.append(0.5 * (_cos(u, s) + _cos(v, r)))
        steps.extend(row)
    return np.array(steps)


TEMPORAL_DIM = 32


def accents(clip):
    """Relative accents. Avoid rewarding silence or a common DC component."""
    return np.stack([np.sqrt(clip.onset), np.sqrt(clip.rms)]).astype(float)


def drift(left, right):
    # A delay that explains the first half should also explain the second.
    # Compare five seconds per half at most, with up to one second of offset.
    n = min(left.shape[1], right.shape[1]) // 2
    radius = min(n // 3, 43)
    out = []
    for a, b in zip(left, right, strict=True):
        halves = []
        for start in (0, n):
            u = _center(a[start : start + n])
            v = _center(b[start : start + n])
            cross = np.correlate(u, v, "full")[n - 1 - radius : n + radius]
            halves.append(cross / max(1e-8, np.linalg.norm(u) * np.linalg.norm(v)))
        x, y = halves
        shared = (x + y) * 0.5
        out.extend([shared.max(), np.minimum(x, y).max(), _cos(x, y), shared.std()])
    return np.array(out)


class Context:
    def __init__(self, data):
        self.meter = Meter(data["meter"])
        self.sequence = weights(data, "sequence", (TEMPORAL_DIM + 1,))
        self.drift = weights(data, "drift", (9,))
        self.mix = weights(data, "mix", (3,))
        if np.max(abs(self.mix)) > 4:
            raise ValueError("Invalid combination")

    def score(self, base, drums, query, others):
        a, b, offset = self.mix
        new = odds(query[2], np.stack([v[2] for v in others]))
        old = odds(query[1], np.stack([v[1] for v in others]))
        return a * base + new + b * old + offset * np.asarray(drums)

    def sequence_bonus(self, a, b):
        return 0.32 * np.tanh(temporal(a, b) @ self.sequence[:-1] + self.sequence[-1])

    def timing_bonus(self, x, y):
        return 0.45 * np.tanh((drift(x, y) @ self.drift[:-1] + self.drift[-1]) * 0.5)

    def refine(self, a, b, drum):
        return self.timing_bonus(accents(a), accents(b)) + (
            0 if drum else self.sequence_bonus(a, b)
        )


class Agreement:
    """Map scores to a common upper-tail scale, calibrated jointly on dev."""

    def __init__(self, data):
        self.knots = weights(data, "knots", (3, 256))
        if np.any(np.diff(self.knots, axis=1) <= 0):
            raise ValueError("Invalid score quantiles")

    def score(self, old, new):
        a, b, tail = self.knots
        return 0.5 * (np.interp(old, a, tail) + np.interp(new, b, tail))
