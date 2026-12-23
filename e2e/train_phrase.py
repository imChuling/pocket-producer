"""Local only. Learn a transposition-invariant relative clock from paired music."""

import json
import sys
from pathlib import Path

import numpy as np
from train_context import load, _frames
from ranking import phrase_fit as pf


def samples(folder):
    out = []
    for _, pairs in load(folder).values():
        for pair in pairs:
            for half in pair:
                a, b = map(_frames, half)
                if min(len(a.rms), len(b.rms)) >= 420:
                    out.append([pf.inputs(x)[:420] for x in (a, b)])
    return np.asarray(out, dtype=np.float32)


def train(base):
    import torch
    from torch import nn

    torch.manual_seed(2424)
    torch.set_num_threads(2)
    fit, dev = [
        torch.from_numpy(samples(base / k)).permute(0, 1, 3, 2) for k in ("fit", "dev")
    ]
    print("samples", len(fit), len(dev))
    towers = nn.ModuleList(
        [
            nn.Sequential(
                *[
                    m
                    for o, i, k in pf.LAYERS
                    for m in (nn.Conv1d(i, o, k, padding=k // 2), nn.Tanh())
                ]
            )
            for _ in range(2)
        ]
    )
    opt = torch.optim.AdamW(towers.parameters(), lr=0.005)
    t = torch.arange(60, 360)
    # Unlike cyclic shifts, every candidate lag compares the same amount of
    # interior audio. No discontinuities reveal the target. Train on native
    # diagonals. Vary the region to discourage reliance on one shared event.
    offsets = torch.arange(-50, 51)
    ix = t[:, None] - offsets

    def forward(batch, augment):
        a, b = [tower(batch[:, i]) for i, tower in enumerate(towers)]
        a, b = [x - x.mean(2, keepdim=True) for x in (a, b)]
        similarity = (a[:, :, t].transpose(1, 2) @ b)[
            :, torch.arange(len(t))[:, None], ix
        ]
        if augment:
            mask = torch.rand(len(batch), 4, 1, 1) > 0.25
            similarity = (similarity.view(len(batch), 4, 75, 101) * mask).flatten(1, 2)
        return similarity.mean(1) * 55

    target = torch.softmax(-(offsets.float() ** 2) / 5, 0)
    best = float("inf")
    for step in range(501):
        if step and step % 25 == 0:
            with torch.no_grad():
                z = forward(dev, False)
                loss = float(-(target * z.log_softmax(1)).sum(1).mean())
                print(step, round(loss, 4), int((abs(z.argmax(1) - 50) <= 5).sum()))
                if loss < best:
                    best = loss
                    data = {
                        role: [
                            [m.weight.tolist(), m.bias.tolist()]
                            for m in tower
                            if isinstance(m, nn.Conv1d)
                        ]
                        for role, tower in zip(("voice", "backing"), towers)
                    }
                    data.update(cost=0, step=step)
                    x = dev.numpy().transpose(0, 1, 3, 2)[0]
                    clock = pf.Clock(data)
                    check = pf.match(
                        *(pf.encode(y, w) for y, w in zip(x, clock.towers))
                    )
                    np.testing.assert_allclose(
                        check.mean(0) * 55, z[0].numpy(), atol=2e-5
                    )
        z = forward(fit[torch.randperm(len(fit))[:24]], True)
        loss = -(target * z.log_softmax(1)).sum(1).mean()
        opt.zero_grad()
        loss.backward()
        opt.step()
    # Simulate independent continuous cuts. Each region has actual music
    # before/after entry. Reject confident offsets for unrelated clock pairs.
    model = pf.Clock(data)
    scores, targets = [], []
    for i, (a, b) in enumerate(dev.numpy().transpose(0, 1, 3, 2)):
        for lag in (0, -33, -16, 23, 38, None):
            y = b if lag is not None else dev[(i + 2) % len(dev), 1].numpy().T
            start = 40 + (lag or 0)
            enc = [
                pf.encode(v, w)
                for v, w in zip((a[40:380], y[start : start + 340]), model.towers)
            ]
            scores.append(pf.match(*enc))
            targets.append(lag)
    trials = []
    for cost in np.linspace(0, 0.12, 61):
        choices = [pf.action(v, cost) for v in scores]
        kept = sum(s == "keep" for (s, _), t in zip(choices, targets) if t == 0)
        false = sum(s == "adjust" for (s, _), t in zip(choices, targets) if not t)
        correct = sum(abs(k - t) <= 10 for (_, k), t in zip(choices, targets) if t)
        wrong = sum(
            s == "adjust" and abs(k - t) > 10
            for (s, k), t in zip(choices, targets)
            if t
        )
        trials.append(
            (
                correct - wrong * 0.65 - false * 1.5 + kept * 0.35,
                float(cost),
                kept,
                false,
                correct,
                wrong,
            )
        )
    result = max(trials)
    print("dev utility,cost,keep,false,hit,wrong", result)
    data["cost"] = result[1]
    return data


if __name__ == "__main__":
    base, old, out = map(Path, sys.argv[1:])
    raw = json.loads(old.read_text())
    joint = raw["library"]["harmonic"]["melody"]["preserve"]["joint"]
    joint["phrase"] = train(base)
    out.write_text(json.dumps(raw))
