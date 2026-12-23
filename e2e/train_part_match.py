"""Fit and validate Part Match locally. Evaluation never calls an optimizer."""

import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
from part_data import artist, partition
from ranking.cross_role import _fit_rows, role, shortlist_rows
from ranking.fusion_ranker import load_weights
from ranking.grouping import resolve_artifact
from ranking.part_match import DIM, HIDDEN, VERSION, Network, describe, feature_grid
from tools.part_evidence import _frames


def load(folder):
    songs = {}
    for p in sorted(folder.glob("*.json")):
        data = json.loads(p.read_text())
        samples = []
        for pair in data["pairs"]:
            if all(describe(_frames(doc)) is not None for half in pair for doc in half):
                samples.append(pair)
        if samples:
            songs[p.stem] = (data["artist"], samples)
        else:
            print("Excluded, no valid 20 s pair", p.stem[:10])
    return songs


def train(fit, dev):
    import torch
    from torch import nn
    from torch.nn.functional import cross_entropy

    torch.manual_seed(1515)
    torch.set_num_threads(1)
    rng = np.random.default_rng(1515)

    def training_pairs(songs):
        return [
            [[[describe(_frames(d)) for d in half] for half in pair] for pair in song]
            for _, song in songs.values()
        ]

    examples = training_pairs(fit)
    val = training_pairs(dev)

    def batch():
        left, right = [], []
        for idx in rng.permutation(len(examples))[:24]:
            song = examples[idx]
            take = song[rng.integers(len(song))]
            t = rng.integers(2)
            left.append(take[t][0])
            right.append(take[t if rng.random() < 0.5 else 1 - t][1])
        return feature_grid(left, right)

    calibration = np.concatenate([batch().reshape(-1, DIM) for _ in range(10)])
    mean = calibration.mean(axis=0)
    scale = calibration.std(axis=0).clip(min=0.01)

    def inputs(x):
        return torch.tensor(np.clip((x - mean) / scale, -5, 5))

    held = [
        inputs(feature_grid([x[0][0][r] for x in val], [x[0][t][1 - r] for x in val]))
        for r in (0, 1)
        for t in (0, 1)
    ]
    model = nn.Sequential(
        nn.Linear(DIM, HIDDEN), nn.Tanh(), nn.Linear(HIDDEN, 1, bias=False)
    )
    optimizer = torch.optim.AdamW(model.parameters(), lr=0.008, weight_decay=0.02)
    best = float("inf")
    for step in range(401):
        if step % 25 == 0:
            with torch.no_grad():
                loss = float(
                    torch.stack(
                        [
                            cross_entropy(model(x).squeeze(-1), torch.arange(len(x)))
                            for x in held
                        ]
                    ).mean()
                )
            print("step", step, "development loss", round(loss, 4), flush=True)
            if step > 0 and loss < best:
                best = loss
                params = dict(
                    mean=mean.tolist(),
                    scale=scale.tolist(),
                    w=model[0].weight.tolist(),
                    b=model[0].bias.tolist(),
                    head=model[2].weight[0].tolist(),
                )
                chosen = dict(
                    version=VERSION, step=step, params=params, blend=1.0, dev_loss=best
                )
        if step == 400:
            break
        x = inputs(batch())
        scores = model(x).squeeze(-1)
        y = torch.arange(len(scores))
        loss = 0.5 * (cross_entropy(scores, y) + cross_entropy(scores.T, y))
        optimizer.zero_grad()
        loss.backward()
        optimizer.step()
    test = batch()
    with torch.no_grad():
        check = nn.Sequential(*list(model.children()))
        check[0].weight.copy_(torch.tensor(chosen["params"]["w"]))
        check[0].bias.copy_(torch.tensor(chosen["params"]["b"]))
        check[2].weight.copy_(torch.tensor(chosen["params"]["head"])[None, :])
        np.testing.assert_allclose(
            Network(chosen).score(test),
            check(inputs(test)).squeeze(-1).numpy(),
            atol=2e-5,
        )
    return chosen


def evaluate(songs, network, known=False):
    weights = load_weights(resolve_artifact("artifacts/fusion-deploy/weights.json"))[
        "weights"
    ]

    def docs(t):
        result = []
        for i, (_, pairs) in enumerate(songs.values()):
            for k, d in enumerate(pairs[0][t]):
                doc = dict(d, _id=str(i * 2 + k))
                if known:
                    doc.update(
                        tags=[["lead vocal", "backing track"][k]],
                        role_hint=None,
                        user_edited_fields=["tags"],
                    )
                result.append(doc)
        return result

    left = docs(0)
    desc = [describe(_frames(x)) for x in left]
    summary = {}
    for t, label in enumerate(["aligned", "adjacent"]):
        pool = docs(t)
        score = network.score(feature_grid(desc, [describe(_frames(x)) for x in pool]))
        ranks = {k: [] for k in ["round14", "equal", "learned", "unrestricted"]}
        for i, source in enumerate(left):
            target = str(i ^ 1)
            rows = _fit_rows(source, pool, weights)
            for row in rows:
                row["learned"] = score[i, int(row["id"])]
            for name, blend in [
                ("round14", 0.0),
                ("equal", 0.5),
                ("learned", 1.0),
                ("unrestricted", 1.0),
            ]:
                if name == "unrestricted":
                    ordered = sorted(rows, key=lambda r: (-r["learned"], r["id"]))
                else:
                    ordered = shortlist_rows(rows, role(source), blend)
                ids = [r["id"] for r in ordered]
                ranks[name].append(ids.index(target) + 1 if target in ids else np.inf)
        summary[label] = {}
        base = np.array(ranks["round14"])
        samples = np.random.default_rng(15).integers(
            len(songs), size=(5000, len(songs))
        )
        for name, rank in ranks.items():
            rank = np.array(rank)
            differences = ((rank <= 3) * 1.0 - (base <= 3)).reshape(-1, 2).mean(axis=1)
            interval = np.quantile(differences[samples].mean(axis=1), [0.025, 0.975])
            summary[label][name] = dict(
                top1=int((rank == 1).sum()),
                top3=int((rank <= 3).sum()),
                mrr=round(float((1 / rank).mean()), 5),
                n=len(rank),
                delta_ci=interval.round(4).tolist(),
            )
    return summary


def main():
    import zipfile

    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=["train", "test"])
    p.add_argument("archive")
    p.add_argument("cache", type=Path)
    p.add_argument("artifact", type=Path)
    args = p.parse_args()
    with zipfile.ZipFile(args.archive) as z:
        parts = partition(z.namelist())
    artists = [set(map(artist, group)) for group in parts.values()]
    assert len(set.union(*artists)) == sum(map(len, artists))

    def read(split):
        folder = args.cache / split
        assert {p.stem for p in folder.glob("*.json")} == {
            hashlib.sha256(x.encode()).hexdigest() for x in parts[split]
        }
        records = load(folder)
        print(
            split,
            "songs",
            len(records),
            "windows",
            sum(len(pair) for _, pair in records.values()),
            flush=True,
        )
        return records

    if args.action == "train":
        fit, dev = read("fit"), read("dev")
        artifact = train(fit, dev)
        report = evaluate(dev, Network(artifact))
        print("development", json.dumps(report))
        if sum(v["equal"]["mrr"] - v["learned"]["mrr"] for v in report.values()) > 0:
            artifact["blend"] = 0.5
        artifact.update(seed=1515, fit_songs=len(fit), dev_songs=len(dev))
        args.artifact.parent.mkdir(parents=True, exist_ok=True)
        with args.artifact.open("x") as out:
            json.dump(artifact, out, allow_nan=False)
        print("frozen step", artifact["step"], "blend", artifact["blend"])
    else:
        data = args.artifact.read_bytes()
        print("frozen", hashlib.sha256(data).hexdigest())
        net = Network(json.loads(data))
        test = read("test")
        for known in (False, True):
            print(
                "known" if known else "auto",
                json.dumps(evaluate(test, net, known)),
                flush=True,
            )


if __name__ == "__main__":
    main()
