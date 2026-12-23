"""Optional local R25. Infer persistent displacement, never infer a musician's consent."""

import numpy as np
from scipy.ndimage import gaussian_filter1d
from scipy.special import softmax

from ranking import functional as fn
from ranking import harmonic_search as hs
from ranking.melody_fit import HOP
from ranking.preserve import OFFSETS

TICKS = np.arange(-50, 51)
KEY_WIDTH = 2 * (12 * 4 + 1) + 1
TIME_WIDTH = 24


def key_features(view):
    x = view.channels[0]
    valid = x[view.sound]
    # Shared weights across tonics. Two different sets of relative weights
    # allow the same collection of pitches to support major or minor.
    summary = [valid.mean(0), (valid**3).mean(0), valid[:5].mean(0), valid[-5:].mean(0)]
    z = np.column_stack([hs.unit(v)[OFFSETS] for v in summary] + [np.ones(12)])
    design = np.kron(np.eye(2), z)
    prior = fn.analyze(x)["key"]
    return np.column_stack((design, np.log(0.0001 + prior)))


def curves(c, step):
    sound = c.rms > max(0.003, 0.05 * c.rms.max())
    p = np.roll(c.chroma.T.astype(float), step, axis=1)
    p = hs.unit(np.maximum(0, p - np.median(p, axis=1, keepdims=True))) * sound[:, None]
    d = np.gradient(p, axis=0)
    energy = np.log(0.004 + c.rms)
    gradient = np.gradient(energy)
    attack = np.sqrt(np.maximum(0, c.onset))
    return p, np.column_stack(
        (attack, gradient, np.abs(gradient), np.linalg.norm(d, axis=1), energy)
    )


def evidence(a, b, steps):
    # Every candidate uses a common interior. Never wrap an event around a
    # boundary or match the start of a zero-padded file to the first note.
    p, x = curves(a, 0)
    q, y = curves(b, steps)
    n = min(len(x), len(y))
    t = np.arange(55, n - 55)
    indices = t[None, :] - TICKS[:, None]

    def norm(z):
        d = z - z.mean(0)
        return np.clip(d / d.std(0).clip(min=0.01), -3, 3)

    def smooth(v, width):
        return gaussian_filter1d(v, width, axis=0)

    def corr(left, right):
        return np.einsum("tc,ltc->lc", left[t], right[indices]) / len(t)

    first = corr(norm(x), norm(y))
    joint = np.einsum("tc,ltc->lt", p[t], q[indices])
    # Equal votes for distinct interior sections. The weakest and median
    # regions distinguish persistent delays from a single pickup or an echo.
    blocks = np.stack([part.mean(1) for part in np.array_split(joint, 4, axis=1)])
    cues = [joint.mean(1), *first.T, blocks.min(0), np.median(blocks, axis=0)]
    for width in (1.5, 5.0):
        u, v = smooth(p, width), smooth(q, width)
        cues.extend(corr(norm(smooth(x, width)), norm(smooth(y, width))).T)
        cues.append(corr(u, v).sum(1))
        cues.append(corr(norm(np.gradient(u, axis=0)), norm(np.gradient(v, axis=0))).mean(1))
        cues.append(corr(norm(u), norm(v)).mean(1))
    return np.stack(cues, axis=1)


def decide(z, cost):
    # Integrate uncertainty inside a small tolerance. Require separation
    # from both the native clock and any distinct competing pulse.
    prob = softmax(z)
    distance = abs(TICKS[:, None] - TICKS)
    mass = (distance <= 8) @ prob
    peak = int(mass.argmax())
    local = distance[peak] <= 8
    lag = int(round(np.average(TICKS[local], weights=prob[local])))
    if mass[peak] < 0.26 or mass[peak] - mass[distance[peak] > 16].max() < 0.06:
        return "abstain", 0
    if abs(lag) <= 6:
        return "keep", 0
    if mass[peak] - mass[50] <= cost:
        return "abstain", 0
    return "adjust", int(round(lag * HOP))


class Intent:
    def __init__(self, data):
        for field, width in (("time", TIME_WIDTH), ("key", KEY_WIDTH)):
            w = np.asarray(data.get(field), float)
            if w.shape != (width,) or not np.isfinite(w).all() or np.max(abs(w)) > 1e4:
                raise ValueError("Invalid intent weights")
            setattr(self, field, w)
        self.cost = float(data["cost"])
        self.tonal = float(data["tonal"])
        self.pitch = float(data["pitch"])
        if not (0 <= self.cost <= 1 and 0 <= self.pitch <= 1 and 0 <= self.tonal <= 10):
            raise ValueError("Invalid decision costs")

        self.scale = float(data["scale"])
        self.gain = float(data["gain"])
        self.strength = float(data["strength"])
        if not (0 <= self.scale <= 1 and 0 < self.gain <= 3 and 0 <= self.strength <= 3):
            raise ValueError("Invalid intent mixture")

        self.repair = np.asarray(data["repair"], float)
        if self.repair.shape != (3,) or not (
            0 < self.repair[0] <= 3 and 0 <= self.repair[1] <= 3 and 0 <= self.repair[2] <= 1
        ):
            raise ValueError("Invalid repair policy")

    def offset(self, fine, coarse, policy):
        if not np.isfinite(coarse).any():
            return "abstain", 0
        prior = np.where(np.isfinite(coarse), coarse, coarse.max() - 20)
        gain, strength, cost = policy
        z = gain * fine + strength * np.interp(TICKS, hs.LAGS * 10, prior)
        state, ms = decide(z, cost)
        if not np.isfinite(coarse[round(ms / hs.MS) + 5]):
            return "abstain", 0
        return state, ms

    def align(self, a, b, steps, logits):
        fine = evidence(a, b, 0) @ self.time
        fixed = self.offset(fine, logits[:, 5], self.repair)
        if steps:
            fine = evidence(a, b, steps) @ self.time
        state, ms = self.offset(fine, logits[:, steps + 5], (self.gain, self.strength, self.cost))
        return state, ms, fixed


def tonic(view, key, old, scale):
    from ranking.preserve import key_design

    p = softmax(key_features(view) @ key).reshape(2, 12)
    major, minor = p[0], np.roll(p[1], 3)
    major, minor = major.clip(min=1e-100), minor.clip(min=1e-100)
    total = major + minor
    weight = softmax(
        (1 - scale) * (key_design(view.channels[0]) @ old) + scale * np.log(total + 1e-7)
    )
    return np.r_[weight * major / total, np.roll(weight * minor / total, -3)]


def tonal_support(left, right, key):
    def posterior(view):
        return softmax(key_features(view) @ key).reshape(2, 12)

    a, b = posterior(left), posterior(right)
    # Preserve tonic and mode separately, with partial credit for relative modes.
    same = sum(v[hs.ROTATE] @ u for u, v in zip(a, b))
    relative = [p[0] + np.roll(p[1], 3) for p in (a, b)]
    return np.log(0.02 + same + 0.5 * (relative[1][hs.ROTATE] @ relative[0]))
