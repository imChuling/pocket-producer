"""Separate pitch errors from entry errors on the same held-out fifth windows."""

import json
from pathlib import Path
import sys
import numpy as np
from preserve_eval import finish, render, hs, displace, _frames, sm, summary


def measure(group, heads):
    results = []
    for i, (a, b) in enumerate(group):
        lag = (-4, 2, 4, -2)[i % 4]
        shifted = displace(b, 0, lag)
        if not render(heads[0], a, b) or not render(heads[0], a, shifted):
            continue
        song = []
        for head in heads:
            _, entry, _ = finish(head, a, shifted, render(head, a, shifted))
            exact = wrong = abstain = 0
            for s in range(1, 12):
                moved = displace(b, s, 0)
                correction = render(head, a, moved)[1]
                if (s + correction) % 12 == 0:
                    exact += 1
                elif correction:
                    wrong += 1
                else:
                    abstain += 1
            song.append(
                [exact, wrong, abstain, abs(entry + lag * hs.MS) <= hs.MS + 0.51]
            )
        results.append(song)
    x = np.array(results)
    return dict(
        n=len(x),
        counts=x.sum(0).tolist(),
        pitch_delta=summary((x[:, 1, 0] - x[:, 0, 0]) / 11),
    )


if __name__ == "__main__":
    folder, old, new = map(Path, sys.argv[1:])
    heads = [sm.load_model(p).library.harmonic for p in (old, new)]
    docs = [
        list(map(_frames, json.loads(p.read_text())))
        for p in sorted(folder.glob("*.json"))
    ]
    for name, idx in (("voice", 0), ("hum", 2)):
        print(name, json.dumps(measure([(a[idx], a[1]) for a in docs], heads)))
