"""Offline blind comparisons. Held-out backing is read only by evaluation."""

from collections import Counter
from dataclasses import replace
import json
import sys
import hashlib
from pathlib import Path
import numpy as np
from train_melody import mf, hs, load, sections, sm, instruments, displace
from train_context import _frames
from harmonic_eval import summary


def flex(c, steps, ms, curve, n):
    # Map a right-source time to the query clock. No wrapping at either end.
    time = np.arange(len(c.rms)) * mf.HOP
    placed = time + ms + np.interp(time, np.arange(6) * 2000, [0, *curve])

    def warp(y):
        return np.interp(np.arange(n) * mf.HOP, placed, y, left=0, right=0)

    return replace(
        c,
        chroma=np.stack([warp(v) for v in np.roll(c.chroma, steps, axis=0)]),
        rms=warp(c.rms),
        onset=warp(c.onset),
    )


def agreement(back, trial):
    def blocks(c):
        x = c.chroma[:, : len(c.onset) // 43 * 43].T.reshape(-1, 43, 12)
        return mf.center(x.mean(1))

    return float((blocks(back) * blocks(trial)).sum() / len(blocks(back)))


def recover(pairs, head):
    counts = Counter()
    for k, (a, b) in enumerate(pairs):
        pitch = (-4, -2, 1, 3, 5)[k % 5]
        lag = (-4, 2, 4, -2)[k % 4]
        counts["n"] += 1
        other = displace(b, pitch, lag)
        x, y = hs.profile(a), hs.profile(other)
        if not x or not y:
            continue
        g = hs.grid(x, y)
        base = head.choose(g, a, other)
        if not base:
            continue
        _, old, offset, _ = base
        _, new, _, _, _ = hs.propose(head, x, y, a, other, head.melody.encode(a))
        ms, curve = mf.follow(a, other, new, offset, head.melody.threshold, head.melody.guard)
        counts["offered"] += 1
        for key, s, t in (("r20", old, offset), ("r21", new, ms)):
            p = (s + pitch) % 12 == 0
            ok = abs(round(t / hs.MS) + lag) <= 1
            counts[key + "_pitch"] += int(p)
            counts[key + "_entry"] += int(ok)
            counts[key + "_both"] += int(p and ok)
    return counts


def drift(pairs, head, mode):
    rows = []
    for k, (a, b) in enumerate(pairs):
        sign = (-1) ** k
        movement = (
            np.array(
                {
                    "steady": [0] * 6,
                    "linear": [0, 100, 200, 300, 400, 500],
                    "rubato": [0, 120, 240, 120, 0, -120],
                }[mode]
            )
            * sign
        )
        t = np.arange(len(b.onset)) * mf.HOP
        delay = np.interp(t, np.arange(6) * 2000, movement)

        def warp(y):
            return np.interp(t + delay, t, y, left=0, right=0)

        c = replace(
            b,
            onset=warp(b.onset),
            rms=warp(b.rms),
            chroma=np.stack([warp(y) for y in b.chroma]),
        )
        x, y = hs.profile(a), hs.profile(c)
        if not x or not y:
            continue
        g = hs.grid(x, y)
        proposal = head.choose(g, a, c)
        if proposal is None:
            continue
        _, steps, prior, _, _ = hs.propose(head, x, y, a, c, head.melody.encode(a))
        ms, curve = mf.follow(a, c, steps, prior, head.melody.threshold, head.melody.guard)
        interior = movement[1:5]
        rows.append(
            [
                np.mean(abs(interior - prior)),
                np.mean(abs(interior - ms - curve[:4])),
                int(any(curve)),
                np.mean(abs(interior - ms)),
            ]
        )
    x = np.array(rows)
    return dict(
        n=len(pairs),
        offered=len(rows),
        warped=int(x[:, 2].sum()),
        mae_ms=x.mean(0)[[0, 3, 1]].round(2).tolist(),
        improvement=summary(x[:, 0] - x[:, 1]),
    )


def cross(pairs, peers, head):
    results = []
    for a, b in pairs:
        view = hs.profile(a)
        if not view:
            continue
        encoded = head.melody.encode(a)
        choices = []
        for _, c, right in peers:
            old = hs.propose(head, view, right, a, c)
            if old:
                new = hs.propose(head, view, right, a, c, encoded)
                choices.append((old, new, c))
        if not choices:
            continue
        old, _, first = max(choices, key=lambda v: v[0][0])
        _, new, c = max(choices, key=lambda v: v[1][0])
        ms, curve = mf.follow(a, c, new[1], new[2], head.melody.threshold, head.melody.guard)

        def score(clip, pitch=0, offset=0, path=None):
            return agreement(
                b, flex(clip, pitch, offset, path or [0] * 5, len(b.onset))
            )

        static = int(
            np.argmax(
                [a.chroma.mean(1) @ np.roll(c.chroma.mean(1), i) for i in range(12)]
            )
        )
        results.append(
            [
                score(first, old[1], old[2]),
                score(c),
                score(c, static),
                score(c, new[1], ms),
                score(c, new[1], ms, curve),
            ]
        )
    x = np.array(results)
    return dict(
        songs=len(x),
        scores=x.mean(0).round(4).tolist(),
        vs20=summary(x[:, 4] - x[:, 0]),
        vs_static=summary(x[:, 4] - x[:, 2]),
        warp=summary(x[:, 4] - x[:, 3]),
    )


def run(parts, fs, new, model):
    print("sha256", hashlib.sha256(model.read_bytes()).hexdigest())
    songs = load(parts / "test")
    assert not {v[0] for v in songs.values()} & {
        v[0] for s in ("fit", "dev") for v in load(parts / s).values()
    }
    pairs = {}
    for key, clips in sections(songs):
        pairs.setdefault(key, clips[:2])
    extra = []
    for f in sorted(new.glob("*.json")):
        assert f.stem in songs
        extra.append(list(map(_frames, json.loads(f.read_text()))))
    groups = dict(
        first=list(pairs.values()),
        fresh=[v[:2] for v in extra],
        hum=[(h, b) for _, b, h in extra],
    )
    head = sm.load_model(model).library.harmonic
    peers = list(instruments(fs, "test"))
    for key, q in groups.items():
        print(key, json.dumps(recover(q, head)), flush=True)
        for mode in ("steady", "linear", "rubato"):
            print(key + "_" + mode, json.dumps(drift(q, head, mode)), flush=True)
        for name in ("guitar", "piano"):
            print(
                key + "_" + name,
                json.dumps(cross(q, [p for p in peers if p[0] == name], head)),
                flush=True,
            )


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
