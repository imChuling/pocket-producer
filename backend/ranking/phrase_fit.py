"""Separate vocal and backing temporal encoders. Lag delays the backing."""

import numpy as np
from scipy.ndimage import gaussian_filter1d, maximum_filter1d

from ranking.melody_fit import HOP

LAGS = np.arange(-50, 51)
LAYERS = ((12, 8, 7), (12, 12, 5), (8, 12, 3))


def inputs(c):
    level = np.log(0.002 + c.rms)
    p = c.chroma.T
    p = p / np.maximum(np.linalg.norm(p, axis=1, keepdims=True), 1e-6)
    d = np.gradient(level)
    out = [np.sqrt(np.maximum(0, c.onset)), level, d, abs(d), p.max(1)]
    for k in (1, 4, 10):
        out.append(1 - (p * p[np.maximum(np.arange(len(p)) - k, 0)]).sum(1))
    x = np.stack(out, axis=1)
    return np.clip((x - x.mean(0)) / x.std(0).clip(min=0.025), -4, 4)


def encode(x, layers):
    for w, bias in layers:
        k = w.shape[-1]
        z = np.pad(x, ((k // 2, k // 2), (0, 0)))
        frames = np.lib.stride_tricks.sliding_window_view(z, k, axis=0)
        x = np.tanh(frames.reshape(len(x), -1) @ w.reshape(len(w), -1).T + bias)
    return x - x.mean(0)


def match(left, right):
    # Fixed common support prevents rewarding shorter overlaps. Discard
    # convolution boundaries even at maximum lag, in both directions.
    t = np.arange(60, min(len(left), len(right)) - 60)
    raw = np.einsum("ti,lti->tl", left[t], right[t - LAGS[:, None]])
    return np.stack([x.mean(0) for x in np.array_split(raw, 4)])


def action(evidence, cost):
    # A single loud pickup or fill cannot decide the clock. Allow neighboring
    # frames to agree, require three separated regions to support the peak.
    z = gaussian_filter1d(evidence, 1, axis=1)
    z -= z.mean(1, keepdims=True)
    pooled = np.sort(z, axis=0)[1:3].mean(0)
    local = maximum_filter1d(z, 9, axis=1)
    supported = (local > cost).sum(0) >= 3
    peaks = np.where(supported, pooled, -np.inf)
    i = int(peaks.argmax())
    if peaks[i] <= cost:
        return "abstain", 0
    if abs(i - 50) <= 5:
        return "keep", 0
    if peaks[i] - max(0, pooled[46:55].max()) <= cost:
        return "abstain", 0
    return "adjust", i - 50


class Clock:
    def __init__(self, data):
        self.cost = float(data["cost"])
        if not 0 <= self.cost <= 8:
            raise ValueError("Invalid phrase cost")
        self.towers = []
        for role in ("voice", "backing"):
            layers = []
            for shape, layer in zip(LAYERS, data[role], strict=True):
                w, b = (np.asarray(x, float) for x in layer)
                if (
                    w.shape != shape
                    or b.shape != (shape[0],)
                    or not all(np.isfinite(x).all() and np.max(abs(x)) < 100 for x in (w, b))
                ):
                    raise ValueError("Invalid temporal encoder")
                layers.append((w, b))
            self.towers.append(layers)

    def infer(self, a, b):
        evidence = match(*(encode(inputs(c), w) for c, w in zip((a, b), self.towers)))
        state, lag = action(evidence, self.cost)
        return state, int(round(lag * HOP))


def regional(clock, a, b):
    scores = match(*(encode(inputs(c), w) for c, w in zip((a, b), clock.towers)))
    # Robust against one anomalous event. Pool the fine clock into a soft
    # prior for each coarse joint hypothesis.
    z = gaussian_filter1d(scores, 1, axis=1)
    z -= z.mean(1, keepdims=True)
    prior = np.sort(z, axis=0)[1:3].mean(0)
    return scores, gaussian_filter1d(prior, 3)[::10]


def policy(mass, cost):
    # Utility over a +/- one-bin target, with a penalty for large mistakes.
    dist = abs(np.arange(11)[:, None] - np.arange(11))
    reward = mass @ ((dist <= 1).astype(float) - 0.055 * dist)
    i = reward.argmax(-1)
    gain = reward.max(-1) - reward[..., 5]
    return np.where(gain > cost, i, 5)


def resolve(clock, raw, mass, cost):
    state, tick = action(raw, clock.cost)
    if state != "abstain":
        return state, int(round(tick * HOP))
    i = int(policy(mass, cost))
    if i != 5:
        return "adjust", int(round((i - 5) * 10 * HOP))
    return ("keep" if mass[4:7].sum() > 0.55 else "abstain"), 0


def locked(clock, raw, logits, cost):
    """Condition on unchanged pitch. Decline the edit if the overlap is invalid."""
    from scipy.special import softmax

    fixed = logits[:, 5]
    if not np.isfinite(fixed).any():
        return "abstain", 0
    state, ms = resolve(clock, raw, softmax(fixed), cost)
    if not np.isfinite(fixed[round(ms / (10 * HOP)) + 5]):
        return "abstain", 0
    return state, ms
