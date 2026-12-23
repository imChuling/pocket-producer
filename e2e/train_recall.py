"""Fit the R17 pulse network and choose both gates using only R16 train/dev."""

import json
import sys
from itertools import combinations
from pathlib import Path
import numpy as np
from sketch_data import ROOT, labels, pair_label
from train_sketch import rows, allowed, sm
from ranking import pulse_match as pulse
from ranking.beat_sync import decode_frames
from ranking.part_match import describe
from ranking.cross_role import role


def read(folder, extra, split):
    hints = json.loads((extra / "hints.json").read_text())
    vectors = {
        int(d["item_id"][5:]): d["embedding"]
        for d in map(json.loads, (ROOT / "items_msclap_packonly.jsonl").open())
    }
    out = []
    for d in rows(folder, split):
        r = d.pop("record")
        f = decode_frames(r)
        if sm.extract(f) is None or describe(f) is None:
            continue
        idx = d["id"]
        h = hints[str(idx)]
        doc = dict(
            _id=str(idx),
            type="audio",
            tags=[h] if h else [],
            role_hint=h,
            representations=dict(
                beat_frames=r, audio_semantic=dict(vector=vectors[idx])
            ),
        )
        out.append(dict(d, x=sm.extract(f), profile=pulse.profile(f), doc=doc))
    return out


def fit(data):
    import torch
    from torch import nn

    torch.manual_seed(17)
    torch.set_num_threads(1)
    rng = np.random.default_rng(17)
    pairs = []
    for i, j in combinations(range(len(data)), 2):
        a, b = data[i], data[j]
        if allowed(a, b):
            y = labels(a, b)[0]
            if y is not None:
                pairs.append((i, j, y))
    i, j, y = np.array(pairs).T
    # Precompute symmetric Gram matrices once per view.
    cols = [np.asarray(v) for v in zip(*(d["profile"] for d in data))]
    x = np.stack([(v @ v.T)[i, j] for v in cols], axis=-1)
    mean = x.mean(0)
    scale = x.std(0).clip(min=0.01)
    inputs = torch.tensor(((x - mean) / scale).clip(-6, 6), dtype=torch.float32)
    targets = torch.tensor(y, dtype=torch.float32)
    net = nn.Sequential(nn.Linear(pulse.N, pulse.H), nn.Tanh(), nn.Linear(pulse.H, 1))
    optimizer = torch.optim.AdamW(net.parameters(), lr=0.007, weight_decay=0.025)
    idx = [np.flatnonzero(y == k) for k in (0, 1)]
    for _ in range(1250):
        batch = np.concatenate([rng.choice(ind, 128) for ind in idx])
        loss = nn.functional.binary_cross_entropy_with_logits(
            net(inputs[batch]).flatten(), targets[batch]
        )
        optimizer.zero_grad()
        loss.backward()
        optimizer.step()
    result = dict(
        mean=mean.tolist(),
        scale=scale.tolist(),
        w=net[0].weight.tolist(),
        b=net[0].bias.tolist(),
        head=net[2].weight[0].tolist(),
        bias=net[2].bias.tolist(),
    )
    np.testing.assert_allclose(
        pulse.Pulse(result).predict(x[:300]),
        net(inputs[:300]).flatten().sigmoid().detach().numpy(),
        atol=1e-5,
    )
    print(len(data), len(y), int(y.sum()), flush=True)
    return result


def fit_clock(data):
    import torch
    from torch import nn

    torch.manual_seed(1717)
    torch.set_num_threads(1)
    x = torch.tensor(
        np.stack(
            [
                pulse.clock(decode_frames(d["doc"]["representations"]["beat_frames"]))
                for d in data
            ]
        ),
        dtype=torch.float32,
    )
    pos = np.log2(120 / np.array([d["tempo"] for d in data])) * pulse.BINS
    delta = (pos[:, None] - np.arange(pulse.BINS) + 48) % pulse.BINS - 48
    y = torch.tensor(-0.5 * (delta / 2.1) ** 2, dtype=torch.float32).softmax(-1)
    net = nn.Sequential(
        nn.Linear(pulse.CHANNELS, pulse.H), nn.Tanh(), nn.Linear(pulse.H, 1, bias=False)
    )
    opt = torch.optim.AdamW(net.parameters(), lr=0.018, weight_decay=0.05)
    for _ in range(440):
        indices = torch.randint(len(data), (64,))
        loss = nn.functional.cross_entropy(net(x[indices]).squeeze(-1), y[indices])
        opt.zero_grad()
        loss.backward()
        opt.step()
    result = dict(
        w=net[0].weight.tolist(), b=net[0].bias.tolist(), head=net[2].weight[0].tolist()
    )
    model = pulse.Clock(result)
    np.testing.assert_allclose(
        model.predict(decode_frames(data[0]["doc"]["representations"]["beat_frames"])),
        net(x[0]).flatten().softmax(-1).detach().numpy(),
        atol=1e-5,
    )
    return result


def gates(data, model, large=False):
    m = len(data)
    docs = [model.route(d["doc"]) for d in data]
    clocks = (
        [
            model.clock.predict(decode_frames(doc["representations"]["beat_frames"]))
            for doc in docs
        ]
        if model.clock
        else None
    )
    kinds = [sm.instrument(doc) for doc in docs]
    targets = np.full((m, m), -1)
    drum = np.zeros((m, m), dtype=bool)
    scores = np.zeros((m, m))
    for i, j in combinations(range(m), 2):
        a, b = data[i], data[j]
        if not allowed(a, b):
            continue
        lab = pair_label(a, b)
        if lab is None:
            continue
        targets[i, j] = targets[j, i] = lab
        if (kinds[i] and kinds[i] == kinds[j]) or role(docs[i]) == role(
            docs[j]
        ) == "voice":
            continue
        perc = "drums" in (kinds[i], kinds[j])
        drum[i, j] = drum[j, i] = perc
        x = sm.compare(a["x"], b["x"])
        shared = pulse.agreement(clocks[i], clocks[j]) if clocks else None
        scores[i, j] = scores[j, i] = model.score(
            x, perc, pulse.compare(a["profile"], b["profile"]), shared
        )
    rng = np.random.default_rng(1701)
    if large:
        multiples = [1.0]
        ratios = model.strength(scores, drum, 8)
        for n in [16, 32, 64, 100]:
            maxima = []
            for i in range(m):
                neg = np.flatnonzero(targets[i] == 0)
                if len(neg):
                    for _ in range(48):
                        maxima.append(
                            ratios[
                                i, rng.choice(neg, min(n, len(neg)), replace=False)
                            ].max()
                        )
            cut = float(
                np.nextafter(np.quantile(maxima, 0.92, method="higher"), np.inf)
            )
            multiples.append(max(multiples[-1], cut))
        return multiples
    absent = []
    present = []
    for i in range(m):
        neg, pos = [np.flatnonzero(targets[i] == k) for k in (0, 1)]
        if len(neg) < 8:
            continue
        for _ in range(48):
            candidates = rng.choice(neg, 8, replace=False)
            absent.append((i, candidates))
            if len(pos):
                present.append((i, np.r_[rng.choice(pos), candidates[1:]]))

    def table(rows):
        a, b = zip(*rows)
        ij = (np.array(a)[:, None], np.array(b))
        s = scores[ij]
        return s / np.maximum(1 - s, 1e-9), drum[ij]

    neg, dn = table(absent)
    pos, dp = table(present)
    options = []
    for ratio in np.geomspace(0.75, 24, 36):
        cut = np.nextafter(
            np.quantile((neg / np.where(dn, ratio, 1)).max(1), 0.92, method="higher"),
            1.0,
        )
        vals = pos / np.where(dp, ratio, 1)
        first = (vals[:, 0] >= cut) & (vals[:, 0] > vals[:, 1:].max(1))
        offered = vals.max(1) >= cut
        # Reward recovered firsts, penalize incorrect firsts at the same budget.
        options.append(
            (
                int(2 * first.sum() - offered.sum()),
                int(first.sum()),
                float(cut),
                float(cut * ratio),
            )
        )
    utility, hits, tonal, drums = max(options)
    print("dev first", hits, len(present), "negative pools", len(absent))
    return utility, dict(
        threshold=drums / (1 + drums), pitched_threshold=tonal / (1 + tonal)
    )


def run(folder, extra, old, dest):
    obj = json.loads(old.read_text())
    train, dev = read(folder, extra, "train"), read(folder, extra, "dev")
    obj["pulse_net"] = fit(train)
    obj["clock_net"] = fit_clock(train)
    choices = []
    for alpha in (0, 0.25, 0.5, 0.75, 1):
        utility, gate = gates(dev, sm.Model(dict(obj, clock_mix=alpha)))
        choices.append((utility, -alpha, gate))
        print("mix", alpha, "utility", utility, flush=True)
    _, mix, gate = max(choices)
    obj.update(gate, clock_mix=-mix)
    if not mix:
        del obj["clock_net"]
    sm.Model(obj)
    print(obj["threshold"], obj["pitched_threshold"])
    with dest.open("x") as stream:
        json.dump(obj, stream, allow_nan=False)


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
