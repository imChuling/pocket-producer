"""Paired measurements. Validation labels are never inputs to the serving path."""

import json
import sys
import hashlib
from pathlib import Path
import numpy as np
from melody_eval import (
    hs,
    mf,
    sm,
    load,
    displace,
    instruments,
    agreement,
    flex,
    drift,
    _frames,
    summary,
)
from melody_personal import read, trials, check, allowed


def render(head, a, c, y=None):
    x = hs.profile(a)
    if not x:
        return
    if y is None:
        y = hs.profile(c)
    if y is None:
        return
    return hs.propose(head, x, y, a, c, head.melody.encode(a))


def finish(head, a, c, r):
    score, s, ms, _, _ = r
    ms, curve = mf.follow(a, c, s, ms, head.melody.threshold, head.melody.guard)
    return s, ms, curve


def native(pairs, h):
    rows = []
    for i, (a, b) in enumerate(pairs):
        pitch = (-4, -2, 1, 3, 5)[i % 5]
        lag = (-4, 2, 4, -2)[i % 4]
        c = displace(b, pitch, lag)
        r, t = render(h, a, b), render(h, a, c)
        if not r or not t:
            continue
        s, ms, path = finish(h, a, b, r)
        v, m, _ = finish(h, a, c, t)
        ok = (v + pitch) % 12 == 0
        time = abs(round(m / hs.MS) + lag) <= 1
        rows.append(
            [
                s == 0,
                ms == 0 and not any(path),
                s == 0 and ms == 0 and not any(path),
                ok,
                time,
                ok and time,
                v == 0,
                v != 0 and not ok,
            ]
        )
    return dict(n=len(rows), counts=np.sum(rows, axis=0).tolist())


def cross(pairs, peers, heads):
    rows = []
    for a, b in pairs:
        x = hs.profile(a)
        if not x:
            continue
        proposals = []
        for head in heads:
            voice = head.melody.encode(a)
            proposals.append([hs.propose(head, x, y, a, c, voice) for _, c, y in peers])
        if not any(proposals[0]):
            continue

        def best(items):
            return max((i for i, r in enumerate(items) if r), key=lambda i: items[i][0])

        for model, items in zip(heads, proposals):
            valid = [v for v in items if v]
            if isinstance(valid[0][0], tuple):
                from ranking.joint_fit import combine

                scores = iter(
                    combine([v[0] for v in valid], model.melody.guard.joint.mix)
                )
                items[:] = [(next(scores), *v[1:]) if v else None for v in items]
        i, j = map(best, proposals)

        def score(k, h=None):
            c = peers[k][1]
            edit = (
                finish(heads[h], a, c, proposals[h][k])
                if h is not None
                else (0, 0, [0] * 5)
            )
            return agreement(b, flex(c, *edit, len(b.onset)))

        rows.append([score(i, 0), score(i, 1), score(j, 0), score(j, 1), score(j)])
    x = np.array(rows)
    return dict(
        pool=len(peers),
        n=len(rows),
        scores=x.mean(0).round(5).tolist(),
        delta=summary(x[:, 3] - x[:, 0]),
        fixed21=summary(x[:, 1] - x[:, 0]),
        fixed22=summary(x[:, 3] - x[:, 2]),
        vs_raw=summary(x[:, 3] - x[:, 4]),
    )


def annotated(data, model):
    result = check(list(trials(data, model)))
    for name in ("guitar", "piano"):
        rows = []
        for a in data:
            if a["kind"] != "vocal" or a["key"] is None:
                continue
            for b in data:
                if b["kind"] != name or b["key"] is None or not allowed(a, b):
                    continue
                r = render(model.library.harmonic, _frames(a["doc"]), _frames(b["doc"]))
                if not r:
                    continue

                def near(s):
                    return ((a["key"] - b["key"] - s) * 7) % 12 in (0, 1, 11)

                rows.append(
                    [
                        near(0),
                        near(r[1]),
                        near(0) and not near(r[1]),
                        not near(0) and near(r[1]),
                        r[1] == 0,
                    ]
                )
        result[name + "_all"] = dict(n=len(rows), counts=np.sum(rows, axis=0).tolist())
    return result


def run(parts, fs, extra, old, new, folder):
    songs = load(parts / "test")
    assert not {v[0] for v in songs.values()} & {
        v[0] for s in ("fit", "dev") for v in load(parts / s).values()
    }
    samples = []
    for f in sorted(folder.glob("*.json")):
        assert f.stem in songs
        samples.append(list(map(_frames, json.loads(f.read_text()))))
    heads = [sm.load_model(p).library.harmonic for p in (old, new)]
    print(
        "hashes",
        json.dumps([hashlib.sha256(p.read_bytes()).hexdigest() for p in (old, new)]),
    )
    peers = list(instruments(fs, "test"))
    for group, pairs in (
        ("voice", [(v, b) for v, b, h in samples]),
        ("hum", [(h, b) for v, b, h in samples]),
    ):
        print(group, json.dumps([native(pairs, h) for h in heads]))
        for mode in ("steady", "linear", "rubato"):
            print(
                group + "_" + mode, json.dumps([drift(pairs, h, mode) for h in heads])
            )
        for name in ("piano", "guitar"):
            print(
                group + "_" + name,
                json.dumps(cross(pairs, [r for r in peers if r[0] == name], heads)),
            )
    data = read(fs, extra, "test")
    for i, path in enumerate((old, new)):
        print("fs" + str(21 + i), json.dumps(annotated(data, sm.load_model(path))))


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
