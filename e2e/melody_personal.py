"""Local annotated-key checks and simulated preferences. No network or survey answers."""

import json
import sys
import subprocess
from pathlib import Path
from train_context import sm, read, allowed
from harmonic_personal import check
from ranking.cross_role import find_fits


def trials(data, model):
    for d in data:
        d["doc"].update(tags=[d["kind"]], user_edited_fields=["tags"])
    for a in data:
        if a["kind"] != "vocal":
            continue
        peers = {
            str(d["id"]): d
            for d in data
            if d["kind"] in ("guitar", "piano") and allowed(a, d)
        }
        r = find_fits(
            a["doc"],
            [v["doc"] for v in peers.values()],
            None,
            sketch=model,
            harmony=True,
            personal=True,
        )
        yield a, peers, r


def run(fs, extra, prior, new):
    model = sm.load_model(new)
    data = read(fs, extra, "test")
    train = list(trials(read(fs, extra, "train"), model))
    test = list(trials(data, model))
    print(
        "r20", json.dumps(check(list(trials(data, sm.load_model(prior))))), flush=True
    )
    print("r21", json.dumps(check(test)), flush=True)
    print(
        "warp_examples",
        [
            (i, j)
            for i, (_, _, r) in enumerate(test)
            for j, d in enumerate(r[:3])
            if any(d["edit"]["drift_ms"]) and d["edit"]["semitones"]
        ],
        flush=True,
    )

    def cases(items):
        return [[str(a["id"]), r] for a, _, r in items if len(r) > 1]

    subprocess.run(
        [
            "node",
            "--experimental-strip-types",
            "--input-type=module",
            "-e",
            """
    import {personalize,saveChoice,readProfile,setLearning} from "./frontend/src/lib/fit-preferences.ts";
    import {readFileSync} from "node:fs";
    const {train,test}=JSON.parse(readFileSync(0,"utf8"));
    const storage=new Map();
    Object.defineProperty(globalThis,"localStorage",{value:{getItem:k=>storage.get(k),setItem:(k,v)=>storage.set(k,v)}});
    globalThis.window=new EventTarget();
    for (const k of [24,27,28,29]) for(const sign of [1,-1]){
      const user=k+"_"+sign;
      setLearning(user,true);
      const cmp=([a,b])=>sign*(a.taste[k]-b.taste[k]);
      let before=0,after=0,n=0;
      for(const [q,items] of train){
        for(let i=0;i+1<Math.min(6,items.length);i+=2){
          const pair=items.slice(i,i+2);
          if(cmp(pair))pair.forEach((item,j)=>saveChoice(user,q,item,j===Number(cmp(pair)<0)?"yes":"no"));
        }
      }
      const profile=readProfile(user);
      for(const [q,items] of test){
        const pair=items.slice(0,2);
        if(!cmp(pair))continue;
        const out=personalize(profile,q,pair);
        if(out.hidden.length)throw Error("leak");
        before+=Number(cmp(pair)>0);
        after+=Number(cmp(out.shown)>0);
        n++;
      }
      console.log(JSON.stringify({k,sign,before,after,n,votes:profile.votes.length}));
    }
    """,
        ],
        input=json.dumps(dict(train=cases(train), test=cases(test))),
        text=True,
        check=True,
    )


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
