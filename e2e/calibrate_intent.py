"""Calibrate matched time and pitch risks without using the evaluation partitions."""

import json
from pathlib import Path
import sys

import numpy as np
from scipy.special import logsumexp, softmax
from train_intent import model, load, examples, pair, hs, annotated
from train_joint import jf
from train_context import sm
from ranking import functional as fn


def validation(head, rows, key, scale):
    guard = head.melody.guard
    joint = guard.joint
    for a, b, *_ in rows:
        for j, lag in enumerate((0, 0, 0, -36, 20, 29, -23, 39, -18)):
            left, right = pair(a, b, lag, j % 3)
            u, v = hs.profile(left), hs.profile(right)
            if not u or not v:
                continue
            voice = head.melody.encode(left)
            g = hs.grid(u, v)
            d = jf.features(left, right, v, g, voice, joint.chords, guard.key)
            z = d @ joint.weights + joint.amount * fn.similarity(
                voice[0],
                v,
                fn.observation(right, v, model.tonic(v, key, guard.key, scale)),
                joint.functions,
            )
            if g[:, :, 10].max() < 0.32:
                continue
            z = np.where(g[:, :, 10] >= 0.32, z, z.max() - 20)
            yield lag, z, model.tonal_support(u, v, key), left, right


def calibrate(base, fs, path, dest):
    raw = json.loads(path.read_text())
    data = raw["library"]["harmonic"]["melody"]["preserve"]["joint"]
    cfg = data.pop("intent")
    head = sm.Model(raw).library.harmonic
    key = np.array(cfg["key"])
    # Compare pitch distributions for both the true backing and independent
    # tagged development loops, without requiring an exact key for transposed fifths.
    clips = [(r, hs.profile(c)) for r, c in annotated(fs, "dev")]

    def estimates(amount):
        for _, v in clips:
            p = softmax(model.key_features(v) @ key).reshape(2, 12)
            p = p[0] + np.roll(p[1], 3)
            from ranking.preserve import key_design

            scores = key_design(v.channels[0]) @ head.melody.guard.key
            yield softmax(scores * (1 - amount) + np.log(p + 1e-7) * amount)

    losses = []
    for alpha in (0, 0.25, 0.5, 0.75, 1):
        p = np.stack(list(estimates(alpha)))
        y = [r["key"] for r, _ in clips]
        losses.append(
            (
                -np.log(p[np.arange(len(y)), y]).mean(),
                alpha,
                int((p.argmax(1) == y).sum()),
            )
        )
    print("scale", losses)
    cfg["scale"] = min(losses)[1]
    dev = list(validation(head, examples(load(base / "dev")), key, cfg["scale"]))
    lag, z, tonal, left, right = zip(*dev)
    truth = np.array(lag)
    z = np.stack(z)
    prior = logsumexp(z, axis=1)
    # Voice/backing transposition is selected by calibrated log loss, then a
    # separate cost allows native pitch when an alternative is weak.
    costs = []
    for amount in (0, 0.05, 0.1, 0.2, 0.4, 0.8, 1.6):
        q = softmax(prior + amount * np.array(tonal), axis=1)
        costs.append((-np.log(q[:, 5]).mean(), amount))
    cfg["tonal"] = min(costs)[1]
    print("pitch support", costs)
    p = softmax(prior + cfg["tonal"] * np.array(tonal), axis=1)
    best = p.argmax(1)
    candidates = []
    for cost in np.arange(0, 0.4, 0.005):
        move = p.max(1, keepdims=True) - p > cost
        correct = ((move.sum(1) - move[:, 5]) * (best == 5)).mean() / 11
        wrong = ((move.sum(1) - move[:, 5]) * (best != 5)).mean() / 11
        keep = 1 - move[:, 5].mean()
        if correct >= 0.94 * (best == 5).mean():
            candidates.append(
                (keep + correct - 0.25 * wrong, float(cost), keep, correct, wrong)
            )
    chosen = max(candidates)
    print("pitch", chosen)
    cfg["pitch"] = chosen[1]
    stack = []
    for i, (a, b) in enumerate(zip(left, right)):
        fixed = model.evidence(a, b, 0) @ np.array(cfg["time"])
        idx = best[i] if p[i, best[i]] - p[i, 5] > cfg["pitch"] else 5
        free = (
            fixed
            if idx == 5
            else model.evidence(a, b, int(hs.SHIFTS[idx])) @ np.array(cfg["time"])
        )
        stack.extend([(fixed, z[i, :, 5], truth[i]), (free, z[i, :, idx], truth[i])])
    fine, coarse, y = map(np.stack, zip(*stack))
    prior = np.stack([np.interp(model.TICKS, hs.LAGS * 10, row) for row in coarse])
    choices = []
    for gain in (0.25, 0.5, 0.75, 1, 1.5):
        for strength in (0, 0.25, 0.5, 0.75, 1, 1.5):
            scores = fine * gain + prior * strength
            # Reuse the peak and its advantage instead of rescanning every threshold.
            offsets = np.array([model.decide(v, 0)[1] for v in scores]) / (
                512000 / 22050
            )
            mass = softmax(scores, axis=1) @ (
                abs(model.TICKS[:, None] - model.TICKS) <= 8
            )
            for cost in np.arange(0, 0.51, 0.02):
                est = np.where(mass.max(1) - mass[:, 50] > cost, offsets, 0)
                err = abs(est - y)
                keep = (est[y == 0] == 0).mean()
                hit = (err[y != 0] <= 10).mean()
                wrong = ((est[y != 0] != 0) & (err[y != 0] > 10)).mean()
                utility = keep + hit - 0.4 * wrong - 0.008 * err.mean()
                choices.append(
                    (utility, gain, strength, float(cost), keep, hit, wrong, err.mean())
                )
    for floor in (0.7, 0.8, 0.85, 0.9):
        print(
            "frontier",
            floor,
            max((c for c in choices if c[4] >= floor), key=lambda c: c[5]),
        )
    chosen = max(
        c
        for c in choices
        if c[4] >= 0.80 and c[5] >= 0.75 * max(v[5] for v in choices if v[4] >= 0.80)
    )
    print("selected", chosen)
    cfg.update(gain=chosen[1], strength=chosen[2], cost=chosen[3])
    repair = max((c for c in choices if c[4] >= 0.8), key=lambda c: c[5])
    cfg["repair"] = list(repair[1:4])
    # Keep the artifact layout stable across local rebuilds.
    data["intent"] = {
        k: cfg[k]
        for k in (
            "time",
            "key",
            "cost",
            "tonal",
            "pitch",
            "scale",
            "gain",
            "strength",
            "repair",
        )
    }
    sm.Model(raw)
    dest.write_text(json.dumps(raw, allow_nan=False))


if __name__ == "__main__":
    calibrate(*map(Path, sys.argv[1:]))
