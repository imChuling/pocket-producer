"""Functional check of the browser learner. Simulated labels never enter a user profile."""

import json
import subprocess
import sys
from pathlib import Path

import numpy as np
from train_recall import read, allowed
from ranking.cross_role import _taste


def cases(data, seed):
    # Draw two alternatives per source, without filtering by any model prediction.
    rng = np.random.default_rng(seed)
    out = []
    for a in data:
        options = [d for d in data if allowed(a, d)]
        if len(options) < 2:
            continue
        pair = []
        for i in rng.choice(len(options), 2, replace=False):
            b = options[i]
            pair.append(dict(id=str(b["id"]), **_taste(a["doc"], b["doc"])))
        out.append([str(a["id"]), pair])
    return out


def run(folder, extra):
    payload = dict(
        train=cases(read(folder, extra, "train"), 17)[:64],
        test=cases(read(extra, extra, "transfer"), 1781),
    )
    # Use the exact same on-device implementation with in-memory data only.
    subprocess.run(
        [
            "node",
            "--experimental-strip-types",
            "--input-type=module",
            "-e",
            """
        import {personalize} from "./frontend/src/lib/fit-preferences.ts";
        import {readFileSync} from "node:fs";
        const {train,test}=JSON.parse(readFileSync(0,'utf8'));
        for(const sign of [1,-1]){
          // Contrasting synthetic preference for timbral similarity vs contrast.
          const wanted=([a,b])=>Number(sign*b.taste[9]>sign*a.taste[9]);
          const votes=train.flatMap(([q,pair])=>pair.map((item,i)=>({
              pair:JSON.stringify([q,item.id].sort()),anchor:q,features:item.taste,
              choice:i===wanted(pair)?"yes":"no"
          })));
          let before=0,after=0;
          for(const [q,pair] of test){
            const predicted=personalize({enabled:true,votes},q,pair).shown;
            if(predicted.length!==2||predicted.some(x=>!pair.includes(x))) throw Error('eligibility');
            before+=Number(!wanted(pair));
            after+=Number(predicted[0]===pair[wanted(pair)]);
          }
          console.log(JSON.stringify({sign,n:test.length,before,after}));
        }
    """,
        ],
        input=json.dumps(payload),
        text=True,
        check=True,
    )


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
