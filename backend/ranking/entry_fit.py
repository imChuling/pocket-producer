"""Frame-rate evidence for a common entrance. Positive offsets delay the partner."""

import numpy as np
from scipy.ndimage import gaussian_filter1d
from scipy.special import softmax

from ranking.harmonic_search import unit
from ranking.melody_fit import HOP

TICKS = np.arange(-50, 51)
WIDTH = 23


def curves(c):
    x = np.sqrt(np.maximum(0, c.onset))
    level = np.log(0.003 + c.rms)
    change = np.linalg.norm(np.diff(unit(c.chroma.T), axis=0, prepend=unit(c.chroma.T)[:1]), axis=1)
    delta = np.gradient(level)

    def smooth(series, width):
        return gaussian_filter1d(series, width)

    return np.stack(
        [
            x,
            smooth(x, 1.5),
            smooth(x, 4),
            delta,
            smooth(delta, 2),
            smooth(delta, 5),
            smooth(level, 4),
            change,
            smooth(change, 2),
            np.maximum(delta, 0),
        ]
    )


def evidence(a, b):
    u, v = curves(a), curves(b)
    # Every tested shift sees one common interior in each direction.
    n = min(u.shape[1], v.shape[1])

    def corr(x, y):
        def norm(m):
            return unit(m - m.mean(-1, keepdims=True))

        core = norm(x[:, 50 : n - 50])
        windows = np.lib.stride_tricks.sliding_window_view(y[:, :n], n - 100, axis=1)
        return np.einsum("ij,ikj->ki", core, norm(windows))

    scores = (corr(u, v)[::-1] + corr(v, u)) / 2
    sharp = scores[:, [0, 1, 3, 4, 7]] - gaussian_filter1d(scores[:, [0, 1, 3, 4, 7]], 6, axis=0)
    # Test consistency with the actual sounding interval and chord motion.
    # Compare all pitch rotations so correcting pitch is never a prerequisite.
    from ranking import harmonic_search as hs

    grid = hs.grid(hs.profile(a), hs.profile(b))
    levels = np.column_stack(
        [grid[:, :, 10].mean(1), grid[:, :, [0, 1, 4, 6]].max(1), grid[:, 0, 8]]
    )
    context = np.stack([np.interp(TICKS, hs.LAGS * hs.STEP, y) for y in levels.T], axis=1)
    return np.column_stack(
        [scores, sharp, scores[:, 1] * scores[:, 4], scores[:, 0] * scores[:, 7], context]
    )


def delta(z):
    # Compare each posterior mode to the unshifted performance.
    prob = gaussian_filter1d(softmax(z, axis=-1), 2, axis=-1, mode="constant")
    best = prob.argmax(-1)
    gain = np.max(prob, axis=-1) - prob[..., 50]
    return TICKS[best], gain


class Entry:
    def __init__(self, data):
        self.w = np.asarray(data.get("weights"), float)
        self.cost = float(data["cost"])
        self.floor = float(data["floor"]) if "floor" in data else None
        if self.floor is not None and not -5 <= self.floor <= 5:
            raise ValueError("Invalid entrance evidence floor")
        if (
            self.w.shape != (WIDTH,)
            or not np.isfinite(self.w).all()
            or np.max(abs(self.w)) > 1e4
            or not 0 <= self.cost <= 1
        ):
            raise ValueError("Invalid fine entrance model")

    def support(self, a, b, prior):
        ticks = round(prior / HOP)
        z = evidence(a, b) @ self.w
        local = abs(TICKS - ticks) <= 6
        own = abs(TICKS) <= 6
        return float(z[local].max() - z[own].max())

    def choose(self, a, b, prior):
        if self.floor is not None:
            return prior if prior and self.support(a, b, prior) >= self.floor else 0
        lag, gain = delta(evidence(a, b) @ self.w)
        if gain <= self.cost or abs(lag) <= 2:
            return 0
        return int(round(lag * HOP))
