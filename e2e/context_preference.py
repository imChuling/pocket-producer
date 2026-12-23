"""Test learning from synthetic musical preferences on real, disjoint local features."""

import json
import subprocess
import sys
from pathlib import Path

import numpy as np
from train_recall import read, allowed
from ranking.cross_role import _taste


def trials(rows, seed):
    rng = np.random.default_rng(seed)
    data = [d for d in rows if d["kind"] != "drums"]
    out = []
    for a in data:
        peers = [d for d in data if allowed(a, d)]
        if len(peers) < 2:
            continue
        items = []
        for i in rng.choice(len(peers), 2, replace=False):
            b = peers[i]
            x = _taste(a["doc"], b["doc"], include_motion=True)["taste"]
            items.append(dict(id=str(b["id"]), taste=x))
        if all(len(item["taste"]) == 20 for item in items):
            out.append([str(a["id"]), items])
    return out


def run(folder, extra):
    train = read(folder, extra, "train")
    test = read(folder, extra, "test")
    for key in ("user", "pack", "digest"):
        assert not {d[key] for d in train} & {d[key] for d in test}
    payload = dict(train=trials(train, 1909)[:64], test=trials(test, 1910))
    subprocess.run(
        [
            "node",
            "--experimental-strip-types",
            "--input-type=module",
            "-e",
            """
    import {personalize} from "./frontend/src/lib/fit-preferences.ts";
    import {readFileSync} from "node:fs";
    const {train,test}=JSON.parse(readFileSync(0,"utf8"));
    for(const k of [9,14,15,16,19]){
      for(const sign of [1,-1]){
        const delta=([a,b])=>sign*(a.taste[k]-b.taste[k]);
        const votes=train.filter(([q,p])=>delta(p)!==0).flatMap(([anchor,p])=>
          p.map(({id,taste},i)=>({pair:JSON.stringify([anchor,id].sort()),anchor,
            features:taste.slice(0,14),motion:taste.slice(14),
            choice:Number(delta(p)<0)===i?"yes":"no"})));
        let n=0,before=0,after=0;
        for(const [q,p] of test){
          if(!delta(p))continue;
          const {shown}=personalize({enabled:true,votes},q,p);
          if(shown.length!==2)throw Error("unexpected abstention");
          before+=Number(delta(p)>0);
          after+=Number(delta(shown)>0);
          n++;
        }
        console.log(JSON.stringify({k,sign,trainingVotes:votes.length,n,before,after}));
      }
    }
    """,
        ],
        check=True,
        text=True,
        input=json.dumps(payload),
    )


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
