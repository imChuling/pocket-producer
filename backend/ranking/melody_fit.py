"""Infer likely accompaniment pitch classes from a sung line. No text or key labels."""

import numpy as np
from scipy.ndimage import gaussian_filter1d
from scipy.special import softmax

from ranking.harmonic_search import MS, ROTATE, SHIFTS, STEP, profile, unit

SCALES = np.stack(
    [np.roll(np.isin(np.arange(12), [0, 2, 4, 5, 7, 9, 11]), i) for i in range(12)]
).astype(float)
D = 9
WIDTH = 12 * D
PITCH = 10


def context(a):
    """Pool short stable notes and longer tonal context. Keep uncertainty at ambiguous entries."""
    p = profile(a)
    if p is None:
        return None
    n = len(p.sound)
    raw = a.chroma[:, : n * STEP].T.astype(float)
    raw = np.maximum(0, raw - np.median(raw, axis=1, keepdims=True))
    sharp = unit(raw**3)
    smooth = gaussian_filter1d(sharp, 2, axis=0)
    # A soft monophonic line retains ties under pitch rotation.
    line = softmax(9 * smooth, axis=1)
    level = a.rms[: n * STEP]
    stable = (line.max(1) - 1 / 12) * np.clip(level / (np.median(level) + 0.001), 0, 1)
    held = line * stable[:, None]
    notes = held.reshape(n, STEP, 12).mean(1) * p.sound[:, None]

    def blur(size):
        return gaussian_filter1d(notes, size, axis=0, mode="nearest")

    local = blur(2)
    slow = blur(6)
    total = np.broadcast_to(notes.mean(0), notes.shape)
    key = softmax(unit(total) @ SCALES.T * 5, axis=1) @ SCALES
    return np.stack(
        [p.channels[0], notes, p.channels[5], local, slow, total, key, local * key, slow * key],
        axis=-1,
    )


def design(x):
    return x[:, (np.arange(12)[:, None] + np.arange(12)) % 12].reshape(len(x), 12, WIDTH)


def center(x):
    return unit(x - x.mean(axis=-1, keepdims=True))


def predict(features, w):
    y = design(features) @ w
    return center(y)


def contrast(x, y):
    return (x.T @ y)[np.arange(12), ROTATE].sum(-1) / len(x)


def pitch_features(x, pred, b, grid, lag):
    p = profile(b)
    # Both sides refer to the same interval, without wrapping.
    i = max(lag, 0)
    j = max(-lag, 0)
    n = min(len(x) - i, len(p.sound) - j)
    voice = x[i : i + n]
    y = p.channels[0, j : j + n]
    back = center(y)
    inferred = pred[i : i + n]

    def global_score(u):
        return contrast(center(u.mean(0, keepdims=True)), center(y.mean(0, keepdims=True)))

    return np.stack(
        [
            contrast(inferred, back),
            global_score(inferred),
            contrast(center(voice[:, :, 1]), back),
            global_score(voice[:, :, 1]),
            global_score(voice[:, :, 0]),
            contrast(center(voice[:, :, 4]), back),
            contrast(center(voice[:, :, 6]), back),
            grid[lag + 5, :, 0],
            grid[lag + 5, :, 4],
            grid[lag + 5, :, 1],
        ],
        axis=-1,
    )


class Melody:
    def __init__(self, data):
        from ranking.preserve import Guard

        self.guard = Guard(data["preserve"]) if "preserve" in data else None
        self.threshold = float(data["threshold"]) if "threshold" in data else None
        if self.threshold is not None and not 0 <= float(self.threshold) <= 100:
            raise ValueError("Invalid timing threshold")
        for key, n in (("context", WIDTH), ("pitch", PITCH)):
            v = np.asarray(data.get(key), float)
            if v.shape != (n,) or not np.isfinite(v).all() or np.max(np.abs(v)) > 1e4:
                raise ValueError("Invalid vocal model")
            setattr(self, key, v)

    def encode(self, clip):
        x = context(clip)
        return None if x is None else (x, predict(x, self.context))

    def choose(self, voice, b, grid, proposal):
        if proposal is None or voice is None:
            return proposal
        _, _, ms, _ = proposal
        lag = round(ms / MS)
        raw = pitch_features(*voice, b, grid, lag)
        scores = raw @ self.pitch
        idx = int(np.argmax(scores))
        probs = softmax(scores)
        if self.guard:
            from ranking.preserve import pick

            probs = self.guard.distribution(voice[0], b, raw, scores)
            idx = pick(probs, self.guard.cost)
        features = grid[lag + 5, idx]
        # Use expected harmonic support rather than confidence alone for ranking.
        cue = raw[idx, 0]
        return (int(SHIFTS[idx]), features, float(probs[idx]), float(cue))


HOP = MS / STEP


def path(a, b, steps, prior):
    """Map right time to left time at 2s intervals. Each interval changes by at most 6 hops."""

    def cues(c):
        def whiten(x):
            z = gaussian_filter1d(x.astype(float), 1.15)
            return np.clip((z - z.mean()) / max(z.std(), 1e-5), -2, 3)

        return np.stack(
            [whiten(np.sqrt(np.maximum(0, c.onset))), whiten(np.gradient(np.log(0.003 + c.rms)))],
            axis=1,
        )

    fixed = (0.0, prior, [0] * 5, prior)
    if not np.any(a.onset) or not np.any(b.onset):
        return fixed
    left, right = cues(a), cues(b)
    grid = np.arange(-53, 54)
    t = np.arange(len(right))
    idx = grid[:, None] + t
    mask = (idx >= 0) & (idx < len(left))
    idx = idx.clip(0, len(left) - 1)
    corr = left[idx] * right
    pitch = center(a.chroma.T)[idx] * center(np.roll(b.chroma, steps, axis=0).T)
    reward = (corr[:, :, 0] + 0.45 * corr[:, :, 1] + 0.45 * pitch.sum(2)) * mask
    # Path score uses linearly interpolated lag inside each interval.
    delta = np.arange(-6, 7)
    pred = np.arange(len(grid))[:, None] - delta
    legal = (pred >= 0) & (pred < len(grid))
    pred = pred.clip(0, len(grid) - 1)
    bias = 0.0015 * np.abs(grid - prior / HOP)
    dp = -bias
    history = []
    const = np.zeros(len(grid))
    for k in range(5):
        times = t[(t >= k * 2000 / HOP) & (t < (k + 1) * 2000 / HOP)]
        phase = (times * HOP - k * 2000) / 2000
        offset = np.rint(delta[:, None] * (1 - phase)).astype(int)
        loc = np.arange(len(grid))[:, None, None] - offset
        val = reward[loc.clip(0, len(grid) - 1), times].sum(2) / 86
        const += val[:, 6] - bias
        choices = dp[pred] + val - 0.003 * delta**2 - bias[:, None]
        choices[~legal] = -np.inf
        history.append(choices.argmax(1))
        dp = choices.max(1)
    ix = int(dp.argmax())
    if const.max() < 0.25 and dp[ix] < 0.9:
        return fixed
    gain = float(dp[ix] - const.max())
    path = [ix]
    for best in reversed(history):
        ix = pred[ix, best[ix]]
        path.append(ix)
    offsets = np.rint(grid[path[::-1]] * HOP).astype(int)
    return (
        gain,
        int(offsets[0]),
        (offsets[1:] - offsets[0]).tolist(),
        int(round(grid[const.argmax()] * HOP)),
    )


def follow(a, b, steps, prior, threshold=None, guard=None):
    if guard:
        return guard.follow(a, b, steps, prior, threshold)
    gain, offset, curve, rigid = path(a, b, steps, prior)
    if threshold is None:
        if gain < 0.17:
            return rigid, [0] * 5
    elif gain <= threshold:
        return prior, [0] * 5
    return offset, curve
