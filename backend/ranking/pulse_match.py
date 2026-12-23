"""Phase-insensitive periodic evidence for independently recorded parts."""

import numpy as np

from ranking.beat_sync import HOP_LENGTH, SAMPLE_RATE

BINS = 96
N = 16
H = 12
_LAGS = (SAMPLE_RATE / HOP_LENGTH) * 0.5 * 2 ** (np.arange(BINS) / BINS)
_FREQ = np.arange(96, 864) / 96
_DFT = _FREQ * 2048 * HOP_LENGTH / SAMPLE_RATE


def _center(x):
    x = x - np.mean(x)
    return x / max(np.linalg.norm(x), 1e-7)


def profile(clip):
    """Each row is unit length. No file duration, annotation or wall time is used."""
    rows = []
    for curve in (clip.onset, clip.rms):
        x = _center(np.sqrt(curve.astype(float)))
        a = np.correlate(x, x, "full")[len(x) - 1 :]
        lags = np.arange(len(a))
        ac = np.maximum(a, 0)
        p = np.interp(np.arange(6, 150), lags, ac)
        rows.extend([_center(p), _center(p**2)])
        folded = []
        for scale in (0.5, 1.0, 2.0):
            folded.append(
                sum(
                    np.interp(_LAGS * scale * k, lags, ac, right=0) / np.sqrt(k)
                    for k in (1, 2, 3, 4)
                )
            )
        rows.append(_center(np.max(folded, axis=0)))
        rows.append(_center(np.sum(folded, axis=0)))
        spectrum = abs(np.fft.rfft(x, n=2048))
        energy = np.interp(_DFT, np.arange(len(spectrum)), spectrum)
        rows.extend([_center(energy), _center(energy**2), _center(energy**4)])
        # Harmonics of the same underlying clock can dominate in different parts.
        clock = np.sum(
            [
                np.interp(2 ** (np.arange(BINS) / BINS) * k, _FREQ, energy**2, right=0)
                for k in range(1, 9)
            ],
            axis=0,
        )
        rows.append(_center(clock))
    return tuple(rows)


def compare(a, b):
    return np.stack([np.sum(x * y, axis=-1) for x, y in zip(a, b, strict=True)], axis=-1)


class Pulse:
    def __init__(self, data):
        if not isinstance(data, dict):
            raise ValueError("Invalid pulse network")
        for name, shape in (
            ("mean", (N,)),
            ("scale", (N,)),
            ("w", (H, N)),
            ("b", (H,)),
            ("head", (H,)),
            ("bias", (1,)),
        ):
            v = np.asarray(data.get(name), dtype=float)
            if v.shape != shape or not np.isfinite(v).all() or np.max(abs(v)) > 1e4:
                raise ValueError("Invalid pulse network parameter")
            setattr(self, name, v)
        if np.min(self.scale) < 1e-6:
            raise ValueError("Invalid pulse normalization")

    def predict(self, x):
        z = np.clip((x - self.mean) / self.scale, -6, 6)
        logit = np.tanh(z @ self.w.T + self.b) @ self.head + self.bias[0]
        return 1 / (1 + np.exp(-np.clip(logit, -30, 30)))


_HARMONICS = np.array([1, 0.5, 1.5, 2, 2.5, 3, 4, 5, 6, 8])
CHANNELS = 4 * len(_HARMONICS)
_DIST = np.minimum(np.arange(BINS), BINS - np.arange(BINS))
_NEAR = np.stack([np.roll(np.exp(-0.5 * (_DIST / 4) ** 2), i) for i in range(BINS)])


def clock(clip):
    views = []
    for values in (clip.onset, clip.rms):
        x = _center(np.sqrt(values.astype(float)))
        ac = np.correlate(x, x, "full")[len(x) - 1 :]
        spec = abs(np.fft.rfft(x, n=2048))
        multiple = _HARMONICS[None, :]
        for raw, positions in (
            (ac, _LAGS[:, None] * multiple),
            (spec, 2048 * multiple / _LAGS[:, None]),
        ):
            view = np.interp(positions, np.arange(len(raw)), raw, right=0)
            views.append(view / max(np.max(abs(view)), 1e-6))
    return np.concatenate(views, axis=1)


def agreement(a, b):
    return (a @ _NEAR) @ b


class Clock:
    def __init__(self, data):
        if not isinstance(data, dict):
            raise ValueError("Invalid clock network")
        for name, shape in (("w", (H, CHANNELS)), ("b", (H,)), ("head", (H,))):
            v = np.asarray(data.get(name), dtype=float)
            if v.shape != shape or not np.isfinite(v).all() or np.max(abs(v)) > 1e4:
                raise ValueError("Invalid clock parameter")
            setattr(self, name, v)

    def predict(self, clip):
        logits = np.tanh(clock(clip) @ self.w.T + self.b) @ self.head
        e = np.exp(logits - logits.max())
        return e / e.sum()
