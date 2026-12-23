"""Joint dev-null calibration, no adjustment to the two pretrained scorers."""

import json
import hashlib
import sys
from pathlib import Path
import numpy as np
from train_context import mc, sm, read, _frames


def quantiles(old, new):
    idx = np.arange(1, len(old) + 1)
    # Focus resolution on the extreme tail. Exclude ties and repeated endpoints.
    candidates = np.unique(np.geomspace(1, len(old) * 0.70, 4096).astype(int))
    a, b = [np.sort(x)[::-1][candidates - 1] for x in (old, new)]
    good = np.r_[True, (np.diff(a) < 0) & (np.diff(b) < 0)]
    sel = np.flatnonzero(good)
    assert len(sel) >= 256
    j = sel[np.linspace(0, len(sel) - 1, 256).astype(int)][::-1]
    return dict(
        knots=[
            a[j].tolist(),
            b[j].tolist(),
            np.log((len(idx) + 1) / candidates[j]).tolist(),
        ]
    )


def run(folder, extra, out, checkpoint, dest):
    model = sm.load_model(checkpoint)
    ctx = model.library.context
    m, y, d, b, _, p, q, _ = np.load(out / "dev.npy").transpose(1, 0, 2)
    clips = [
        _frames(r["doc"])
        for r in read(folder, extra, "dev") + read(folder, extra, "train")
    ]
    a, c, f = ctx.mix
    base = p + a * b + c * q + f * d
    mask = (m > 0) & (y == 0)
    total = int((y == 0).sum())
    # Fit exact joint tails. Impossible scores are excluded from the numerator.
    delta = np.zeros_like(base)
    for i, j in zip(*np.where(mask)):
        delta[i, j] = ctx.refine(clips[i], clips[j], d[i, j])
    obj = quantiles(b[mask], (base + delta)[mask])
    scores = np.sort(mc.Agreement(obj).score(b[mask], (base + delta)[mask]))
    cuts = [
        float(np.nextafter(scores[-int(0.06 * total / n) - 1], np.inf))
        for n in model.library.sizes
    ]
    data = json.loads(checkpoint.read_text())
    data["library"].update(agreement=obj, cuts=cuts)
    sm.Model(data)
    with dest.open("x") as stream:
        json.dump(data, stream, allow_nan=False)
    print(total, cuts, hashlib.sha256(dest.read_bytes()).hexdigest())


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
