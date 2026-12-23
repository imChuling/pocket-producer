"""Optional decision layer for vocal sketches. Time and pitch can abstain independently."""

import numpy as np
from scipy.special import softmax

from ranking import harmonic_search as hs
from ranking import melody_fit as mf

OFFSETS = (np.arange(12)[:, None] + np.arange(12)) % 12
ZERO = 5


def key_design(pitch):
    # Rotate a recording into each possible key, sharing one relative template.
    return mf.center(pitch.mean(0))[OFFSETS]


def keys(c, w):
    return softmax(key_design(hs.profile(c).channels[0]) @ w)


def near(left, right):
    same = right[hs.ROTATE] @ left
    return same + np.roll(same, 5) + np.roll(same, -5)


def tonal(x, b, raw, scores, key):
    a = softmax(key_design(x[:, :, 0]) @ key)
    other = keys(b, key)
    close = near(a, other)
    same = other[hs.ROTATE] @ a
    return np.stack([scores, close, same, raw[:, 1], raw[:, 0]], axis=1)


def pick(prob, cost):
    # Require an expected gain over the original, including its close fifths.
    utility = prob + 0.4 * (np.roll(prob, 5) + np.roll(prob, -5))
    best = int(utility.argmax())
    return best if utility[best] - utility[ZERO] > cost else ZERO


def timing(a, b, steps, prior, threshold, extended=False):
    gain, offset, curve, _ = mf.path(a, b, steps, prior)
    if gain <= threshold:
        offset, curve = prior, [0] * 5
    # Independent evidence for moving the entrance, without pitch labels.
    align = hs.entrances(a, b)
    j = int(np.clip(round(offset / hs.MS) + ZERO, 0, len(align) - 1))
    cues = np.r_[
        1,
        align[j],
        align[j] - align[ZERO],
        align.max(0) - align[ZERO],
        abs(offset) / 1250,
        min(gain, 2),
        np.mean(np.abs(curve)) / 500,
    ]
    if extended:
        x, y = hs.profile(a), hs.profile(b)
        shared = hs.grid(x, y)[:, 0, 10]
        cues = np.r_[
            cues,
            shared[j] - shared[ZERO],
            shared.max() - shared[ZERO],
            np.mean(np.abs(np.diff([0, *curve]))) / 160,
            abs(offset - prior) / 1250,
        ]
    return cues, offset, curve


class Guard:
    def __init__(self, data):
        from ranking.joint_fit import Joint

        self.joint = Joint(data["joint"]) if "joint" in data else None
        self.extended = data.get("revision") == 2
        for name, size in (("key", 12), ("pitch", 5), ("timing", 14 if self.extended else 10)):
            v = np.asarray(data.get(name), float)
            if v.shape != (size,) or not np.isfinite(v).all() or np.max(abs(v)) > 1000:
                raise ValueError("Invalid preservation weights")
            setattr(self, name, v)
        self.cost = float(data["cost"])
        self.threshold = float(data["threshold"])
        if not 0 <= self.cost <= 1 or not -100 <= self.threshold <= 100:
            raise ValueError("Invalid preservation thresholds")

    def distribution(self, x, b, raw, scores):
        return softmax(tonal(x, b, raw, scores, self.key) @ self.pitch)

    def follow(self, a, b, steps, prior, threshold):
        if self.joint and self.joint.intent:
            # A constant offset preserves rubato and pickup lengths. Local
            # retiming remains an explicit alternate audition only.
            return prior, [0] * 5
        if self.joint and self.joint.entry and not self.joint.clock:
            prior = self.joint.entry.choose(a, b, prior)
        cues, offset, curve = timing(a, b, steps, prior, threshold, self.extended)
        if self.joint:
            # The joint model already selected an entry. Retain it unless
            # a supported local curve starts close to that clock.
            if (
                (self.joint.clock and not prior and abs(offset) > 70)
                or not any(curve)
                or abs(offset - prior) > hs.MS
                or cues @ self.timing <= self.threshold
            ):
                return prior, [0] * 5
            return offset, curve
        if cues @ self.timing <= self.threshold:
            return 0, [0] * 5
        return offset, curve


def variants(row, head, voice, a, b, locked=None):
    """Expose the original and the less constrained R21 treatment for the same take."""
    grid = hs.grid(hs.profile(a), hs.profile(b))
    trial = head.choose(grid, a, b)
    prior = trial[2]
    raw = mf.pitch_features(*voice, b, grid, round(prior / hs.MS))
    step = int(hs.SHIFTS[(raw @ head.melody.pitch).argmax()])
    offset, curve = mf.follow(a, b, step, prior, head.melody.threshold)
    cache = {}

    def version(steps, ms, path):
        result = {"edit": dict(semitones=steps, offset_ms=ms, drift_ms=path)}
        if "taste" in row:
            lag = int(np.clip(round(ms / hs.MS), -5, 5))
            if lag not in cache:
                cues = mf.pitch_features(*voice, b, grid, lag)
                cache[lag] = (
                    cues,
                    head.melody.guard.distribution(voice[0], b, cues, cues @ head.melody.pitch),
                )
            cues, probs = cache[lag]
            idx = steps + ZERO
            base = grid[lag + ZERO, idx]
            features = [
                *base[[1, 4, 5, 9]],
                abs(steps) / 6,
                abs(ms) / 1250,
                probs[idx],
                cues[idx, 0],
                np.mean(np.abs(np.diff([0, *path]))) / 160,
                steps / 6,
            ]
            result["taste"] = row["taste"][:20] + np.clip(features, -1, 1).round(3).tolist()
        return result

    edit = row["edit"]
    row.update(version(edit["semitones"], edit["offset_ms"], edit["drift_ms"]))
    row["original"] = version(0, 0, [0] * 5)
    if locked is not None:
        state, entry = locked
        # A rigid move preserves every inter-note interval, including rubato.
        row["timing"] = dict(version(0, entry, [0] * 5), timing_decision=state)
    if head.melody.guard.joint and head.melody.guard.joint.intent:
        row["pitch"] = version(edit["semitones"], 0, [0] * 5)
    row["explore"] = version(step, offset, curve)
