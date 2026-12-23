"""Cross-source checks with musician tags. Labels are never sent to the ranker."""

import sys
import json
import subprocess
from collections import Counter
from pathlib import Path
import numpy as np
from train_context import read, sm, allowed
from ranking.cross_role import find_fits


def examples(rows, model):
    for d in rows:
        d["doc"].update(tags=[d["kind"]], user_edited_fields=["tags"])
    for a in rows:
        if a["kind"] not in ("vocal", "guitar", "piano", "melody", "chords"):
            continue
        peers = {
            str(d["id"]): d
            for d in rows
            if allowed(a, d) and d["kind"] in ("piano", "guitar", "vocal")
        }
        ranked = find_fits(
            a["doc"],
            [d["doc"] for d in peers.values()],
            None,
            sketch=model,
            harmony=True,
            personal=True,
        )
        yield a, peers, ranked


def check(data):
    counts = {}
    for a, peers, ranked in data:
        if a["kind"] not in ("vocal", "piano", "guitar") or a["key"] is None:
            continue
        seen = set()
        for row in ranked:
            b = peers[row["id"]]
            k = b["kind"]
            if b["key"] is None or k in seen:
                continue
            seen.add(k)
            c = counts.setdefault(a["kind"] + "_" + k, Counter())

            def near(steps):
                return int(((a["key"] - b["key"] - steps) * 7) % 12 in (0, 1, 11))

            x = a["x"][2]
            y = b["x"][2]
            shift = int(np.argmax([x @ np.roll(y, i) for i in range(12)]))
            c.update(
                n=1,
                raw=near(0),
                static=near(shift),
                model=near(row["edit"]["semitones"]),
            )
    return counts


def run(fs, extra, model):
    m = sm.load_model(model)
    train = list(examples(read(fs, extra, "train"), m))
    test = list(examples(read(fs, extra, "test"), m))
    print("annotated", json.dumps(check(test)), flush=True)

    def cases(data):
        return [
            [
                str(a["id"]),
                [
                    dict(id=r["id"], taste=r["taste"], edit=r["edit"])
                    for r in ranked[:2]
                ],
            ]
            for a, _, ranked in data
            if len(ranked) > 1
        ]

    payload = dict(train=cases(train)[:64], test=cases(test))
    subprocess.run(
        [
            "node",
            "--experimental-strip-types",
            "--input-type=module",
            "-e",
            """
    import {personalize,saveChoice,setLearning,readProfile} from "./frontend/src/lib/fit-preferences.ts";
    import {readFileSync} from "node:fs";
    const {train,test}=JSON.parse(readFileSync(0,"utf8"));
    const memory=new Map();
    Object.defineProperty(globalThis,"localStorage",{value:{setItem:(k,v)=>memory.set(k,v),getItem:k=>memory.get(k)}});
    globalThis.window=new EventTarget();
    for(const k of [21,24,25])for(const sign of [1,-1]){
      const key=k+":"+sign;
      setLearning(key,true);
      const diff=([a,b])=>sign*(a.taste[k]-b.taste[k]);
      for(const [q,p] of train){
        if(!diff(p))continue;
        p.forEach((item,i)=>saveChoice(key,q,item,Number(diff(p)<0)===i?"yes":"no"));
      }
      const profile=readProfile(key);
      let n=0,before=0,after=0;
      for(const [q,p] of test){
        if(!diff(p))continue;
        const {shown}=personalize(profile,q,p);
        if(shown.length!==2) throw Error("unexpected filter");
        before+=Number(diff(p)>0);
        after+=Number(diff(shown)>0);
        n++;
      }
      console.log(JSON.stringify({k,sign,votes:profile.votes.length,n,before,after}));
    }
    """,
        ],
        input=json.dumps(payload),
        text=True,
        check=True,
    )


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
