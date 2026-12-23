"""Post-hoc, fixed coefficients. Remove predicted backing from both shift and ranking."""

import json
import sys
from pathlib import Path
import numpy as np
from melody_eval import hs, sm, mf, _frames, instruments, flex, agreement, summary


def run(fs, extra, model):
    head = sm.load_model(model).library.harmonic
    pairs = [
        list(map(_frames, json.loads(f.read_text())))
        for f in sorted(extra.glob("*.json"))
    ]
    candidates = list(instruments(fs, "test"))
    for name in ("guitar", "piano"):
        records = []
        for a, b, _ in pairs:
            voice = head.melody.encode(a)
            if voice is None:
                continue
            blank = (voice[0], np.zeros_like(voice[1]))
            trials = []
            for kind, c, right in candidates:
                if kind != name:
                    continue
                grid = hs.grid(hs.profile(a), right)
                base = head.choose(grid, a, c)
                if not base:
                    continue
                both = []
                for v in (blank, voice):
                    shift, features, _, support = head.melody.choose(v, c, grid, base)
                    both.append((features @ head.w + 2 * support, shift, base[2], c))
                trials.append(both)
            if not trials:
                continue
            scores = []
            for i in range(2):
                _, shift, prior, c = max((p[i] for p in trials), key=lambda x: x[0])
                ms, curve = mf.follow(a, c, shift, prior, head.melody.threshold)
                scores.append(agreement(b, flex(c, shift, ms, curve, len(b.onset))))
            records.append(scores)
        x = np.array(records)
        print(
            name,
            json.dumps(
                dict(
                    songs=len(x),
                    means=x.mean(0).round(4).tolist(),
                    effect=summary(x[:, 1] - x[:, 0]),
                )
            ),
            flush=True,
        )


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
