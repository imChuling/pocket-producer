"""Local R19 training. All inputs come from earlier private fit/development caches."""

import json
from pathlib import Path
import sys
import numpy as np
from train_library import read, load, sm, lib, role, allowed, pair_label, _frames
from ranking import music_context as mc
from scipy.optimize import minimize
from scipy.special import expit


def train_meter(data):
    import torch
    from torch import nn

    torch.manual_seed(1919)
    torch.set_num_threads(1)
    x = torch.tensor(
        np.stack([mc.views(_frames(d["doc"])) for d in data]), dtype=torch.float32
    )
    pos = np.log2(120 / np.array([d["tempo"] for d in data])) * 96
    distance = (pos[:, None] - np.arange(96) + 48) % 96 - 48
    y = torch.tensor(-0.5 * (distance / 1.55) ** 2, dtype=torch.float32).softmax(-1)
    net = nn.Sequential(
        nn.Linear(mc.CHANNELS, mc.WIDTH), nn.Tanh(), nn.Linear(mc.WIDTH, 1, bias=False)
    )
    opt = torch.optim.AdamW(net.parameters(), lr=0.012, weight_decay=0.06)
    for _ in range(560):
        idx = torch.randint(len(data), (64,))
        loss = nn.functional.cross_entropy(net(x[idx]).squeeze(-1), y[idx])
        opt.zero_grad()
        loss.backward()
        opt.step()
    obj = dict(
        w=net[0].weight.tolist(), b=net[0].bias.tolist(), head=net[2].weight[0].tolist()
    )
    model = mc.Meter(obj)
    np.testing.assert_allclose(
        model.predict(_frames(data[0]["doc"])),
        net(x[0]).flatten().softmax(0).detach().numpy(),
        atol=1e-5,
    )
    return obj


def song_pairs(songs):
    for _, pairs in songs.values():
        rows = []
        for pair in pairs:
            for i in range(2):
                a = _frames(pair[i][0])
                rows.append([mc.temporal(a, _frames(pair[j][1])) for j in (i, 1 - i)])
        yield np.array(rows)


def sequence(parts):
    train, dev = [load(parts / p) for p in ("fit", "dev")]
    assert not {a for a, _ in train.values()} & {a for a, _ in dev.values()}
    examples = list(song_pairs(train))
    check = list(song_pairs(dev))
    x = np.concatenate([r[:, 0] - r[:, 1] for r in examples])
    valid = np.stack([(r[:, 0] - r[:, 1]).mean(0) for r in check])
    scale = np.maximum(x.std(0), 0.08)
    options = []
    for penalty in (0.025, 0.10, 0.40):

        def objective(w):
            z = (x / scale) @ w
            return (
                np.logaddexp(0, -z).mean() + penalty * w @ w / 2,
                -(x / scale).T @ expit(-z) / len(x) + penalty * w,
            )

        res = minimize(objective, np.zeros(x.shape[1]), jac=True)
        assert res.success
        w = res.x / scale
        val = valid @ w
        options.append((np.logaddexp(0, -val).mean(), penalty, w))
        print(
            "sequence dev",
            len(train),
            len(x),
            penalty,
            (val > 0).sum(),
            len(val),
            options[-1][0],
        )
    w = min(options)[2]
    # Shrink non-harmonic terms if the development artists prefer it.
    shrink = min(
        (1.0, 0.5, 0.25),
        key=lambda r: np.logaddexp(
            0, -valid @ (w * np.tile([1, 1, 1] + [r] * 13, 2))
        ).mean(),
    )
    w = w * np.tile([1, 1, 1] + [shrink] * 13, 2)
    print("temporal shrink", shrink, "dev wins", sum(valid @ w > 0))
    # Center the bonus at a typical adjacent negative, not at silence.
    bias = -np.median(np.concatenate(examples)[:, 1] @ w)
    return dict(sequence=[*w, bias])


def prepare(folder, extra, parts, prior, out):
    old = sm.load_model(prior)
    train = read(folder, extra, "train")
    dev = read(folder, extra, "dev")
    obj = dict(meter=train_meter(train), **sequence(parts))
    from sketch_data import labels
    from train_sketch import fit

    curves = [mc.accents(_frames(d["doc"])) for d in train]
    rng = np.random.default_rng(19)
    pairs = [
        (i, j, labels(a, b)[0])
        for i, a in enumerate(train)
        for j, b in enumerate(train[:i])
        if allowed(a, b) and labels(a, b)[0] is not None
    ]
    subset = [pairs[i] for i in rng.choice(len(pairs), 18000, replace=False)]
    obj["drift"] = fit(
        np.stack([mc.drift(curves[i], curves[j]) for i, j, _ in subset]),
        np.array([y for _, _, y in subset]),
    )
    (out / "heads.json").write_text(json.dumps(obj, allow_nan=False))
    meter = mc.Meter(obj["meter"])
    data = dev + train
    docs = [old.route(d["doc"]) for d in data]
    kinds = [sm.instrument(d) for d in docs]
    xs = [lib.describe(old, d) for d in docs]
    new = np.stack([meter.predict(_frames(d)) for d in docs])
    oldgrid = np.stack([v[1] for v in xs])
    rows = []
    for i, q in enumerate(dev):
        mask = np.array(
            [
                not (
                    (kinds[i] and kinds[i] == k) or role(docs[i]) == role(d) == "voice"
                )
                for k, d in zip(kinds, docs)
            ]
        )
        lab = np.array(
            [pair_label(q, d) if allowed(q, d) else None for d in data], float
        )
        drum = np.array(["drums" in (kinds[i], k) for k in kinds])
        x = lib.evidence(old, xs[i], xs, drum)
        base = old.library.blended(x, old.prior)
        harmonic = lib.legacy(x, old.prior)
        rows.append(
            [
                mask,
                lab,
                drum,
                base,
                harmonic,
                mc.odds(new[i], new),
                mc.odds(oldgrid[i], oldgrid),
                x[:, 7],
            ]
        )
    np.save(out / "dev.npy", np.array(rows))
    print("meter dev", len(dev), flush=True)


if __name__ == "__main__":
    prepare(*map(Path, sys.argv[1:]))
