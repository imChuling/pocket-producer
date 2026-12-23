"""No fitting. Time discrimination on held-out songs and new instrumental windows."""

from pathlib import Path
import sys
import json
import numpy as np
import yaml
import soundfile as sf
from train_context import sm, mc, lib, load, _frames
from part_data import windows, extract


def instrumental(folder):
    for t in sorted(folder.glob("Track*")):
        metadata = yaml.safe_load((t / "metadata.yaml").read_text())["stems"]
        parts = [[], []]
        for f in sorted((t / "stems").glob("*.wav")):
            inst = metadata[f.stem]
            if inst["is_drum"]:
                continue
            y, sr = sf.read(f, always_2d=True, dtype="float32")
            assert sr == 16000
            parts[int(inst["inst_class"] not in ("Piano", "Guitar"))].append(y.mean(1))
        if not all(parts):
            continue
        n = min(len(y) for group in parts for y in group)
        left, right = [sum(y[:n] for y in group) for group in parts]
        excluded = next(windows(left, sr, 1), None)
        if excluded is None:
            continue
        for k in windows(left, sr, 10):
            if abs(k - excluded) < 20:
                continue
            pair = [
                extract(
                    [z[i * sr : (i + 10) * sr] for z in (left, right)], sr, None, None
                )
                for i in (k, k + 10)
            ]
            if all(
                h and all(sm.extract(_frames(d)) is not None for d in h) for h in pair
            ):
                yield pair
                break


def evaluate(pairs, prior, context):
    def scores(a, b):
        x = mc.temporal(a, b)
        w = context.sequence

        def omit(ids):
            mask = ~np.isin(np.arange(len(x)) % 16, ids)
            return x[mask] @ w[:-1][mask]

        return dict(
            r18=lib.motion(a, b) @ prior.sequence[:-1],
            static=mc._cos(a.chroma.mean(1), b.chroma.mean(1)),
            sequence=x @ w[:-1],
            without_harmony=omit([0, 1, 2, 5]),
            without_motion=omit([3, 4]),
            without_breaks=omit([7, 10, 11, 12, 13]),
            without_interplay=omit([12, 13, 14, 15]),
            combined=context.refine(a, b, False),
        )

    results = []
    for pair in pairs:
        advantages = []
        for i in range(2):
            a = _frames(pair[i][0])
            same, other = [scores(a, _frames(pair[j][1])) for j in (i, 1 - i)]
            advantages.append([same[k] - other[k] for k in same])
        results.append(np.mean(advantages, axis=0))
    x = np.array(results)
    wins = x > 0
    delta = wins[:, 2].astype(float) - wins[:, 0]
    draws = np.random.default_rng(19).choice(delta, (5000, len(delta))).mean(1)
    return dict(
        songs=len(results),
        wins=dict(zip(same, wins.sum(0).tolist())),
        rescued=int((delta > 0).sum()),
        lost=int((delta < 0).sum()),
        delta_ci=np.quantile(draws, [0.025, 0.975]).round(4).tolist(),
    )


def run(parts, external, old, new):
    prior = sm.load_model(old).library
    context = sm.load_model(new).library.context
    test = load(parts / "test")
    assert not {v[0] for v in test.values()} & {
        v[0] for name in ("fit", "dev") for v in load(parts / name).values()
    }
    assert all(len(pairs) == 1 for _, pairs in test.values())
    print(
        "heldout",
        json.dumps(evaluate([p[0] for _, p in test.values()], prior, context)),
        flush=True,
    )
    print("instrumental", json.dumps(evaluate(instrumental(external), prior, context)))


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
