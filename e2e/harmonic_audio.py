"""Verify the actual local JS pitch shifter on held-out Freesound previews."""

from pathlib import Path
import sys
import json
import subprocess
import numpy as np
import soundfile as sf
from scipy.signal import resample_poly
from sketch_data import ROOT
from train_sketch import rows
from ranking.beat_sync import frames


def run(folder):
    sounds = []
    shifts = []
    kinds = []
    for r in rows(folder, "test"):
        if r["kind"] not in ("piano", "guitar", "vocal"):
            continue
        with sf.SoundFile(ROOT / "previews" / (str(r["id"]) + ".mp3")) as f:
            y = f.read(6 * f.samplerate, dtype="float32", always_2d=True).mean(1)
            x = resample_poly(y, 48000, f.samplerate)
        assert len(x) == 288000
        sounds.append(x)
        shifts.append([-5, 4, -2, 1, 6, -3][len(sounds) % 6])
        kinds.append(r["kind"])
    data = np.stack(sounds).astype("float32")
    result = subprocess.run(
        [
            "node",
            "--experimental-strip-types",
            "--input-type=module",
            "-e",
            """
        import {transpose} from "./frontend/src/lib/pair-mix.ts";
        import {readFileSync} from "node:fs";
        const data=readFileSync(0),all=new Float32Array(data.buffer,data.byteOffset,data.byteLength/4);
        const steps=JSON.parse(process.argv[1]);
        steps.forEach((s,i)=>{
          const y=all.subarray(i*288000,(i+1)*288000);
          const [a,b]=transpose([y,y],48000,s);
          if(a.length!==y.length || a.some((v,j)=>!Number.isFinite(v)||b[j]!==v))throw Error("invalid render");
          process.stdout.write(Buffer.from(a.buffer));
        });
    """,
            json.dumps(shifts),
        ],
        input=data.tobytes(),
        capture_output=True,
        check=True,
    )
    edited = np.frombuffer(result.stdout, dtype="float32").reshape(data.shape)
    report = {}
    for x, y, shift, k in zip(data, edited, shifts, kinds):
        a, b = [frames(z, 48000).chroma for z in (x, y)]
        guessed = int(np.argmax([(np.roll(a, j, axis=0) * b).sum() for j in range(12)]))
        out = report.setdefault(k, dict(n=0, correct=0))
        out["n"] += 1
        out["correct"] += int((guessed - shift) % 12 == 0)
    print("render", json.dumps(report))


if __name__ == "__main__":
    run(Path(sys.argv[1]))
