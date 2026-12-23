"""Private, unlabelled A/B listening packet, derived locally. No cloud services."""

import argparse
import base64
import hashlib
import io
import json
import zipfile
from collections import Counter
from pathlib import Path

import numpy as np
import soundfile as sf
import soxr
from train_sketch import pm, sm, usable, rows, transfer, scores, allowed
from sketch_data import ROOT
from part_data import windows, read

RATE = 22050
KEYS = [238748, 269545, 269549, 371966, 371969, 415913]
GUITARS = [14328, 157453, 157456, 317507, 404330]


def render_mix(a, b, n):
    def level(x):
        x = x[:n].astype(float)
        return x / max(0.00001, np.std(x))

    x = level(a) + level(b)
    ramp = np.linspace(0, 1, 220)
    x[:220] *= ramp
    x[-220:] *= ramp[::-1]
    return x * min(0.08, 0.96 / max(1e-6, abs(x).max()))


def ballot(key, votes):
    correct = {k["id"]: k["new"] for k in key}
    out = Counter()
    for idx, v in votes.items():
        if idx not in correct or v not in ("A", "B", "both", "neither", "unsure"):
            raise ValueError("Invalid answer")
        out[
            ("preferred_new" if v == correct[idx] else "preferred_old")
            if v in ("A", "B")
            else v
        ] += 1
    return dict(out)


def source_audio(z, paths, doc):
    if doc["user"].startswith("musdb/"):
        name = paths[doc["id"]]
        y, sr = read(z, name)
        pos = next(windows(y, sr, 1))
        if doc["kind"] == "drums":
            y, sr = read(z, name.replace("vocals.wav", "drums.wav"))
            pos += 10
        y = y[pos * sr : (pos + 10) * sr]
    else:
        y, sr = sf.read(
            ROOT / f"previews/{doc['id']}.mp3", dtype="float32", always_2d=True
        )
        y = y.mean(axis=1)
    return soxr.resample(y, sr, RATE)[: RATE * 10]


def trials(folder, model):
    data = usable(rows(folder / "fs", "test"))
    mus = transfer(folder / "songs.json")
    piano = [d for d in data if d["id"] in KEYS]
    guitar = [d for d in data if d["id"] in GUITARS]
    drums = [d for d in mus if d["kind"] == "drums"]
    vocals = [d for d in mus if d["kind"] == "vocal"]
    rng = np.random.default_rng(1601)
    old = pm.Network(json.loads(Path(".local-models/part-match-v1.json").read_text()))
    tasks = []
    for label, left, right in [
        ("人声 × 吉他", vocals, guitar),
        ("人声 × 钢琴", vocals, piano),
        ("人声 × 鼓组", vocals, drums),
        ("吉他 × 钢琴", guitar, piano),
    ]:
        count = 0
        for i in rng.permutation(len(left)):
            q = left[i]
            pool = [p for p in right if allowed(q, p)]
            pool = [pool[j] for j in rng.permutation(len(pool))[:8]]
            s = scores(q, pool, model)
            ratio = model.strength(s, label.endswith("鼓组"), len(pool))
            v1 = old.score(pm.feature_grid([q["y"]], [c["y"] for c in pool]))[0]
            a, b = int(ratio.argmax()), int(v1.argmax())
            if a == b:
                continue
            tasks.append((label, q, pool[a], pool[b], bool(ratio[a] >= 1)))
            count += 1
            if count == 3:
                break
    rng.shuffle(tasks)
    sides = rng.permutation(np.arange(len(tasks))) % 2
    for i, ((label, q, a, b, offered), side) in enumerate(zip(tasks, sides)):
        yield str(i + 1), label, q, ([b, a] if side else [a, b]), "AB"[side], offered


def build(args):
    dest = args.dest
    dest.mkdir(exist_ok=True, parents=True)
    model = sm.load_model(args.weights)
    key = []
    packet = []
    credits = set()
    meta = {
        m["freesound_id"]: m for m in map(json.loads, (ROOT / "manifest.jsonl").open())
    }
    with zipfile.ZipFile(args.archive) as z:
        paths = sorted(
            p
            for p in z.namelist()
            if p.startswith("test/") and p.endswith("/vocals.wav")
        )
        cache = {}
        for idx, label, q, choices, side, offered in trials(args.folder, model):
            print(idx, label, flush=True)
            sounds = []
            refs = []
            for doc in [q, *choices]:
                if doc["user"].startswith("musdb/"):
                    ref = paths[doc["id"]].split("/")[1] + " · MUSDB18-HQ"
                else:
                    m = meta[doc["id"]]
                    ref = f"{m['name']} · {m['username']} · freesound.org/s/{doc['id']}/ · {m['license_url']}"
                credits.add(ref)
                token = doc["kind"] + str(doc["id"])
                refs.append(token)
                if token not in cache:
                    cache[token] = source_audio(z, paths, doc)
                sounds.append(cache[token])
            n = min(map(len, sounds))
            pair = []
            for c in sounds[1:]:
                buf = io.BytesIO()
                sf.write(
                    buf,
                    render_mix(sounds[0], c, n),
                    RATE,
                    format="WAV",
                    subtype="PCM_16",
                )
                pair.append(base64.b64encode(buf.getvalue()).decode())
            packet.append(dict(id=idx, label=label, clips=pair))
            key.append(dict(id=idx, label=label, refs=refs, new=side, offered=offered))
    assert len(packet) >= 8
    code = hashlib.sha256(json.dumps(packet).encode()).hexdigest()[:16]
    template = Path(__file__).with_name("sketch_listen.html").read_text()
    html = (
        template.replace("__CODE__", code)
        .replace("__CREDITS__", json.dumps(sorted(credits)).replace("<", r"\u003c"))
        .replace("__AUDIO__", json.dumps(packet))
    )
    (dest / "index.html").write_text(html)
    (dest / "key.json").write_text(json.dumps(dict(code=code, items=key), indent=2))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("dest", type=Path)
    p.add_argument("--folder", type=Path)
    p.add_argument("--weights", type=Path)
    p.add_argument("--archive", type=Path)
    p.add_argument("--answers", type=Path)
    args = p.parse_args()
    if args.answers:
        key = json.loads((args.dest / "key.json").read_text())
        answer = json.loads(args.answers.read_text())
        if key["code"] != answer["code"]:
            raise ValueError("Packet mismatch")
        print(ballot(key["items"], answer["votes"]))
    else:
        build(args)
