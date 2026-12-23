"""Optional R23 joint vocal/part likelihood. All offsets move the right recording."""

import numpy as np
from scipy.ndimage import gaussian_filter1d
from scipy.special import softmax

from ranking import harmonic_search as hs
from ranking import melody_fit as mf
from ranking.preserve import key_design, near

ZERO = 5
WIDTH = 17 + 2 + 4 + 2 + 5 + 4


def observed(p):
    # Keep alternate roots and modes alive across a short arpeggio.
    x = hs.unit(gaussian_filter1d(p.channels[0], 1, axis=0))
    return softmax(6 * (x @ hs.TRIADS.T), axis=1).reshape(-1, 2, 12)


def infer(x, w):
    logits = (mf.design(x) @ w).transpose(0, 2, 1)
    return softmax(logits, axis=(1, 2))


def accent(a, b):
    def curves(c):
        o = np.sqrt(np.maximum(c.onset, 0))
        level = np.log(0.003 + c.rms)
        return np.stack(
            [
                gaussian_filter1d(o, 1.5),
                gaussian_filter1d(o, 4),
                gaussian_filter1d(level, 3, order=1),
                gaussian_filter1d(level, 6),
            ]
        )

    left, right = curves(a), curves(b)
    # A common interior supports every lag, without circular or padded correlation.
    t = np.arange(50, min(left.shape[1], right.shape[1]) - 50)

    def norm(x):
        return hs.unit(x - x.mean(-1, keepdims=True))

    return (norm(left[:, t])[:, None, :] * norm(right[:, t - hs.STEP * hs.LAGS[:, None]])).sum(-1).T


def features(a, b, other, grid, voice, chords, key):
    x, pred = voice
    n = len(x)
    pos = np.arange(n) - hs.LAGS[:, None]
    valid = (pos >= 0) & (pos < len(other.sound))
    idx = pos.clip(0, len(other.sound) - 1)
    mask = valid & other.sound[idx] & (x[:, :, 0].max(1) > 0)
    den = mask.sum(1).clip(min=8)

    def corr(left, right, weight=mask):
        joint = left.T @ (right[idx] * weight[..., None])
        return joint[:, np.arange(12), hs.ROTATE].sum(-1) / den[:, None]

    y = other.channels[0]
    back = mf.center(y)
    global_pitch = softmax(key_design(x[:, :, 0]) @ key)
    other_pitch = softmax(key_design(y) @ key)
    same = other_pitch[hs.ROTATE] @ global_pitch
    inferred = corr(pred, back)
    full = mf.contrast(mf.center(pred.mean(0, keepdims=True)), mf.center(y.mean(0, keepdims=True)))
    cues = [
        same,
        near(global_pitch, other_pitch),
        inferred,
        full,
        corr(mf.center(x[:, :, 1]), back),
        corr(mf.center(x[:, :, 4]), back),
        corr(mf.center(x[:, :, 6]), back),
    ]
    hypotheses = infer(x, chords)
    target = observed(other)
    prev = np.pad(mask[:, :-1], ((0, 0), (1, 0)))
    movement = np.zeros_like(inferred)
    for k in range(2):
        u, v = hypotheses[:, k], target[:, k]
        cues.append(corr(mf.center(u), mf.center(v)))
        movement += corr(
            mf.center(np.diff(u, axis=0, prepend=u[:1])),
            mf.center(np.diff(v, axis=0, prepend=v[:1])),
            mask & prev,
        )
    implied = mf.center(hypotheses.reshape(n, 24) @ hs.TRIADS)
    cues.extend([movement / 2, corr(implied, back)])
    timing = np.column_stack([hs.entrances(a, b), accent(a, b)])
    return np.concatenate(
        [
            grid,
            np.broadcast_to(timing[:, None], (*grid.shape[:2], 6)),
            np.stack(np.broadcast_arrays(*cues), axis=-1),
        ],
        axis=-1,
    )


def decide(z, pitch_cost, time_cost):
    mass = softmax(z)

    def choose(p, cost):
        best = int(p.argmax())
        return best if p[best] - p[ZERO] > cost else ZERO

    return choose(mass.sum(1), time_cost), choose(mass.sum(0), pitch_cost)


class Joint:
    def __init__(self, data):
        from ranking.entry_fit import Entry

        self.intent = None
        if "intent" in data:
            from ranking.intent_fit import Intent

            if "functional" not in data:
                raise ValueError("Intent model requires functional harmony")
            self.intent = Intent(data["intent"])
        self.clock = None
        if "phrase" in data or "functional" in data:
            from ranking.phrase_fit import Clock

            self.clock = Clock(data["phrase"])
            cfg = data["functional"]
            self.functions = np.asarray(cfg["weights"], float)
            self.amount = float(cfg["mix"])
            self.strength = float(cfg["strength"])
            self.time_cost = float(cfg["cost"])
            if (
                self.functions.shape != (mf.WIDTH, 7)
                or not np.isfinite(self.functions).all()
                or np.max(abs(self.functions)) > 1e4
                or not 0 <= self.amount <= 4
                or not 0 <= self.strength <= 40
                or not 0 <= self.time_cost <= 1
            ):
                raise ValueError("Invalid functional harmony weights")
        self.entry = Entry(data["entry"]) if "entry" in data else None
        self.mix = float(data.get("mix", 0))
        self.ranking = np.asarray(data.get("ranking", np.zeros(WIDTH)), float)
        if (
            not 0 <= self.mix <= 1
            or self.ranking.shape != (WIDTH,)
            or not np.isfinite(self.ranking).all()
            or np.max(abs(self.ranking)) > 1000
            or (self.mix and "ranking" not in data)
        ):
            raise ValueError("Invalid accompaniment weights")
        for name, shape in (("chords", (mf.WIDTH, 2)), ("weights", (WIDTH,))):
            v = np.asarray(data.get(name), float)
            if v.shape != shape or not np.isfinite(v).all() or np.max(abs(v)) > 1e4:
                raise ValueError("Invalid joint harmony model")
            setattr(self, name, v)
        self.costs = np.asarray(data.get("costs"), float)
        if self.costs.shape != (2,) or not np.all((self.costs >= 0) & (self.costs <= 1)):
            raise ValueError("Invalid edit costs")

    def propose(self, head, a, b, other, g, voice, defer=False):
        x = features(a, b, other, g, voice, self.chords, head.melody.guard.key)
        logits = np.where(g[:, :, 10] >= 0.32, x @ self.weights, -np.inf)
        if self.clock:
            from ranking import functional as fn
            from ranking import phrase_fit as pf

            prior = None
            if self.intent:
                from ranking.intent_fit import tonal_support, tonic

                prior = tonic(other, self.intent.key, head.melody.guard.key, self.intent.scale)
                if self.intent.tonal:
                    logits += self.intent.tonal * tonal_support(
                        hs.profile(a), other, self.intent.key
                    )
            else:
                local, z = pf.regional(self.clock, a, b)
                logits += self.strength * z[:, None]
            obs = fn.observation(b, other, prior)
            logits += self.amount * fn.similarity(voice[0], other, obs, self.functions)
        i, j = decide(logits, self.intent.pitch if self.intent else self.costs[0], self.costs[1])
        if not np.isfinite(logits[i, j]):
            i = int(logits[:, j].argmax())
        ms = int(round(hs.LAGS[i] * hs.MS))
        info = ()
        if self.intent:
            if defer:
                # Retain the grid only until the bounded shortlist is known.
                info = (logits,)
            else:
                state, ms, locked = self.intent.align(a, b, int(hs.SHIFTS[j]), logits)
                info = (state, locked)
        elif self.clock:
            state, ms = pf.resolve(self.clock, local, softmax(logits).sum(1), self.time_cost)
            if g[round(ms / hs.MS) + ZERO, j, 10] < 0.32:
                state, ms = "abstain", 0
            info = (state, pf.locked(self.clock, local, logits, self.time_cost))
        support = float(x[i, j, 25])
        score = float(g[i, j] @ head.w + 2 * support)
        if self.mix:
            score = (score, float(x[i, j] @ self.ranking))
        return (
            score,
            int(hs.SHIFTS[j]),
            ms,
            g[i, j],
            (float(softmax(logits).sum(0)[j]), support, *info),
        )


def combine(pairs, mix):
    scores = np.asarray(pairs)
    z = (scores - scores.mean(0)) / np.maximum(scores.std(0), 1e-6)
    return z @ np.array([1 - mix, mix])
