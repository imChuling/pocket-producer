"""Frozen waveform test. Real margins, controlled pickup and pitch. No silence in lag probes."""

import json
from pathlib import Path
import sys
import zipfile

import numpy as np
import soxr
from part_data import partition, read, windows, SAMPLE_RATE
from preserve_eval import sm, finish, render, summary
from ranking.beat_sync import frames, encode_frames, decode_frames


def run(archive, old, new, window=4):
    import librosa

    heads = [sm.load_model(p).library.harmonic for p in (old, new)]
    rows = []
    kinds = ("native", "offset", "both", "pickup", "pickup_offset", "other")
    seen = None
    with zipfile.ZipFile(archive) as z:
        for i, path in enumerate(partition(z.namelist())["test"]):
            v, sr = read(z, path)
            starts = list(windows(v, sr, window))
            if len(starts) < window:
                continue
            start = (starts[-1] + 10) * sr
            lag = (0.47, -0.58, 0.81, -0.72)[i % 4]
            pitch = (-2, 4, 1, -3, 2)[i % 5]
            shift = round(sr * lag)
            if start - shift + 11 * sr > len(v):
                continue
            mix, rate = read(z, path.replace("vocals.wav", "mixture.wav"))
            assert sr == rate
            b = mix - v

            def encode(y, low=True):
                clip = frames(soxr.resample(y, sr, SAMPLE_RATE), SAMPLE_RATE, bass=low)
                return decode_frames(encode_frames(clip))

            voice = encode(v[start : start + 10 * sr], False)
            if voice is None:
                continue
            changed = librosa.effects.pitch_shift(
                b[start - shift - sr : start - shift + 11 * sr], sr=sr, n_steps=pitch
            )[sr:-sr]
            # Remove the first backing attacks only. The singer retains the
            # original lead-in to the next phrase. No other events are moved.
            early = b[start - sr : start + 11 * sr].copy()
            early[: round(1.85 * sr)] = 0

            def clip(y, t):
                return encode(y[t : t + 10 * sr])

            cases = [
                clip(b, start),
                clip(b, start - shift),
                encode(changed),
                clip(early, sr),
                clip(early, sr - shift),
                seen,
            ]
            seen = cases[0]
            row = {}
            for name, c in zip(kinds, cases):
                if c is None:
                    continue
                models = []
                for index, head in enumerate(heads):
                    proposal = render(head, voice, c)
                    if proposal is None:
                        break
                    step, ms, curve = finish(head, voice, c, proposal)
                    moving = bool(ms or any(curve))
                    state = (
                        "adjust"
                        if moving
                        else proposal[4][2]
                        if len(proposal[4]) >= 3
                        else "unchanged"
                    )
                    delayed = name in ("both", "offset", "pickup_offset")
                    err = np.mean(
                        abs(ms + np.array(curve[:4]) + (lag * 1000 if delayed else 0))
                    )
                    ok = err <= 232 if delayed else not moving
                    tone = (step + (pitch if name == "both" else 0)) % 12 == 0
                    models.append(
                        [
                            tone,
                            ok,
                            tone and ok,
                            not moving,
                            moving and not ok,
                            state == "abstain",
                            err,
                        ]
                    )
                    if len(proposal[4]) == 4 and (
                        index == 1
                        or len(heads) == 2
                        and heads[1].melody.guard.joint.intent
                    ):
                        state, ms = proposal[4][3]
                        err = abs(ms + (lag * 1000 if delayed else 0))
                        ok = err <= 232 if delayed else ms == 0
                        tone = name != "both"
                        models.append(
                            [
                                tone,
                                ok,
                                tone and ok,
                                ms == 0,
                                ms != 0 and not ok,
                                state == "abstain",
                                err,
                            ]
                        )
                if len(models) == 4:
                    models[1], models[2] = models[2], models[1]
                if len(models) in (3, 4):
                    row[name] = models
            rows.append(row)
            print(i + 1, flush=True)
    result = {}
    for k in kinds:
        x = np.array([r[k] for r in rows if k in r])
        result[k] = dict(
            n=len(x),
            counts=x[:, :, :6].sum(0).astype(int).tolist(),
            mae=x[:, :, 6].mean(0).round(2).tolist(),
            gain=summary(x[:, 0, 6] - x[:, 1, 6]),
            locked_gain=summary(x[:, -2, 6] - x[:, -1, 6])
            if x.shape[1] == 4
            else summary(x[:, 0, 6] - x[:, 2, 6]),
            transitions=[
                int((x[:, 1, 1] > x[:, 0, 1]).sum()),
                int((x[:, 1, 1] < x[:, 0, 1]).sum()),
            ],
        )
    print("phrase", json.dumps(result))


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:4]), int(sys.argv[4]) if len(sys.argv) > 4 else 4)
