"""Frozen evaluation. Reference is never seen by the retrieval model."""

from dataclasses import replace
from collections import Counter
from pathlib import Path
import sys
import json
import hashlib
import numpy as np
from scipy.stats import rankdata
from train_harmonic import hs, instruments, sections, load, sm
from context_transfer import instrumental, _frames


def reference(back, part, pitch=0, lag=0):
    # Different resolution and metric from the training teacher. Compare
    # centered, raw chroma in ~1s blocks with no learned weights.
    x, y = back.chroma[:, max(0, lag) :], part.chroma[:, max(0, -lag) :]
    n = min(x.shape[1], y.shape[1]) // 43

    def blocks(p):
        raw = p[:, : n * 43].reshape(12, n, 43).mean(2).T
        return hs.unit(raw - raw.mean(1, keepdims=True))

    return float((blocks(x) * np.roll(blocks(y), pitch, axis=1)).sum() / n)


def recovery(pairs, head):
    counts = Counter()
    for k, (a, b) in enumerate(pairs):
        pitch = (-4, -2, 1, 3, 5)[k % 5]
        lag = (-4, 2, 4, -2)[k % 4]

        def translate(x):
            padded = np.pad(x, [(0, 0)] * (x.ndim - 1) + [(40, 40)])
            start = 40 - lag * hs.STEP
            return padded[..., start : start + x.shape[-1]]

        changed = replace(
            b,
            chroma=translate(np.roll(b.chroma, pitch, axis=0)),
            onset=translate(b.onset),
            rms=translate(b.rms),
        )
        left, right = map(hs.profile, (a, changed))
        counts["n"] += 1
        if not left or not right:
            continue
        proposal = head.choose(hs.grid(left, right), a, changed)
        if proposal is None:
            continue
        _, key, ms, _ = proposal
        p = (key + pitch) % 12 == 0
        t = abs(round(ms / hs.MS) + lag) <= 1
        static = int(
            np.argmax(
                [
                    a.chroma.mean(1) @ np.roll(changed.chroma.mean(1), j)
                    for j in range(12)
                ]
            )
        )
        counts.update(
            offered=1,
            static=int((static + pitch) % 12 == 0),
            pitch=int(p),
            lag=int(t),
            both=int(p and t),
        )
    return counts


def summary(x):
    x = np.array(x)
    rng = np.random.default_rng(20)
    ci = np.quantile(rng.choice(x, (5000, len(x))).mean(1), [0.025, 0.975])
    return dict(
        mean=round(float(x.mean()), 4),
        wins=int((x > 1e-7).sum()),
        losses=int((x < -1e-7).sum()),
        ci=ci.round(4).tolist(),
    )


def compare(queries, candidates, library):
    per_song = []
    total = 0
    for a, b in queries:
        left = hs.profile(a)
        if left is None:
            continue
        stats = []
        for _, c, right in candidates:
            g = hs.grid(left, right)
            trial = library.harmonic.choose(g, a, c)
            if trial is None:
                continue
            _, key, ms, _ = trial
            raw = np.array(
                [a.chroma.mean(1) @ np.roll(c.chroma.mean(1), j) for j in range(12)]
            )
            baseline = library.context.refine(a, c, False)
            stats.append(
                [
                    reference(b, c),
                    raw[0],
                    baseline,
                    g[hs.ZERO] @ library.harmonic.w,
                    reference(b, c, int(raw.argmax())),
                    reference(b, c, key, round(ms / hs.MS) * hs.STEP),
                    trial[0],
                    reference(b, c, key),
                ]
            )
        if len(stats) < 2:
            continue
        total += len(stats)
        mat = np.array(stats)
        ref = mat[:, 0]
        ranks = rankdata(ref)
        per_song.append(
            [
                *(
                    (ranks[mat[:, j].argmax()] - 1) / (len(stats) - 1)
                    for j in (1, 2, 3)
                ),
                *[np.mean(mat[:, j]) for j in (0, 4, 5, 7)],
                mat[mat[:, 6].argmax(), 5],
                *[float(mat[:, j].argmax() == ref.argmax()) for j in (1, 2, 3)],
                *mat[mat[:, 6].argmax(), [0, 4]],
                ref[mat[:, 2].argmax()],
                (rankdata(mat[:, 5])[mat[:, 6].argmax()] - 1) / (len(stats) - 1),
            ]
        )
    x = np.array(per_song)
    return dict(
        songs=len(x),
        pairs=total,
        original_percentiles=x[:, :3].mean(0).round(4).tolist(),
        top1=x[:, 8:11].sum(0).tolist(),
        selected_vs_unedited=summary(x[:, 7] - x[:, 11]),
        selected_vs_static=summary(x[:, 7] - x[:, 12]),
        selected_vs_r19_unedited=summary(x[:, 7] - x[:, 13]),
        selected_percentile=round(float(x[:, 14].mean()), 4),
        rank_vs_r19=summary(x[:, 2] - x[:, 1]),
        original_static_edited_pitchonly_selected=x[:, 3:8].mean(0).round(4).tolist(),
        edited_vs_original=summary(x[:, 5] - x[:, 3]),
        edited_vs_static=summary(x[:, 5] - x[:, 4]),
        lag_gain=summary(x[:, 5] - x[:, 6]),
    )


def run(parts, fs, model, external, extra=None):
    print("sha256", hashlib.sha256(model.read_bytes()).hexdigest())
    library = sm.load_model(model).library
    test = load(parts / "test")
    assert not {v[0] for v in test.values()} & {
        v[0] for p in ("fit", "dev") for v in load(parts / p).values()
    }
    queries = {}
    for key, clips in sections(test):
        queries.setdefault(key, clips[:2])
    q = list(queries.values())
    candidates = list(instruments(fs, "test"))
    for name in ("piano", "guitar"):
        peers = [r for r in candidates if r[0] == name]
        print(
            name,
            json.dumps(dict(candidates=len(peers), **compare(q, peers, library))),
            flush=True,
        )
    print("musdb", json.dumps(recovery(q, library.harmonic)), flush=True)
    if extra is not None:
        second = [list(map(_frames, pairs[0][1])) for _, pairs in test.values()]
        print("second", json.dumps(recovery(second, library.harmonic)), flush=True)
        from train_sketch import rows

        train = rows(fs, "train") + rows(fs, "dev")
        transfer = rows(extra, "transfer")
        for k in ("user", "digest", "pack"):
            assert not {d[k] for d in train} & {d[k] for d in transfer}
        peers = list(instruments(extra, "transfer"))
        print(
            "short",
            json.dumps(dict(candidates=len(peers), **compare(second, peers, library))),
            flush=True,
        )
    ext = [list(map(_frames, pair[0])) for pair in instrumental(external)]
    print("babyslakh", json.dumps(recovery(ext, library.harmonic)), flush=True)


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
