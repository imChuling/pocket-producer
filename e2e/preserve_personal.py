"""Frozen, synthetic preference tests on the actual browser feature vectors."""

from pathlib import Path
import json
import subprocess
import sys
from melody_personal import trials, read, sm


def run(fs, extra, path):
    model = sm.load_model(path)

    def sample(split):
        return [
            [str(a["id"]), items]
            for a, _, items in trials(read(fs, extra, split), model)
            if items
        ]

    inputs = dict(train=sample("train"), test=sample("test"))
    subprocess.run(
        [
            "node",
            "--experimental-strip-types",
            "--input-type=module",
            "-e",
            """
import {preferredVersion, readProfile, saveChoice, setLearning} from "./frontend/src/lib/fit-preferences.ts";
import {readFileSync} from "node:fs";
const {train,test}=JSON.parse(readFileSync(0,"utf8"));
const mem=new Map();
Object.defineProperty(globalThis,"localStorage",{value:{getItem:k=>mem.get(k),setItem:(k,v)=>mem.set(k,v)}});
globalThis.window=new EventTarget();
for(const k of [24,25,28,27]) for(const sign of [1,-1]){
  const user=k+"_"+sign;
  const options=row=>[row,row.original,row.explore,row.timing,row.pitch].filter(Boolean);
  const score=x=>sign*x.taste[k];
  setLearning(user,true);
  const used=new Set();
  for(const [left,items] of train){
    for(const row of items){
      if(used.has(row.id))continue;
      const sorted=options(row).sort((a,b)=>score(b)-score(a));
      if(score(sorted[0])===score(sorted.at(-1)))continue;
      saveChoice(user,left,{...row,...sorted.at(-1)},"no");
      saveChoice(user,left,{...row,...sorted[0]},"yes");
      used.add(row.id);
      break;
    }
  }
  const profile=readProfile(user);
  let eligible=0,offered=0,baseline=0,hits=0,songs=0;
  for(const [left,items] of test) {
    let answered=false;
    for(const row of items){
      const scores=options(row).map(score);
      const best=Math.max(...scores);
      if(Math.min(...scores)===best)continue;
      eligible++;
      const hint=preferredVersion(profile,left,row);
      if(!hint)continue;
      offered++; answered=true;
      baseline+=Number(score(row)===best);
      hits+=Number(score(hint==="suggested"?row:row[hint])===best);
    }
    songs+=Number(answered);
  }
  console.log(JSON.stringify({k,sign,pairs:used.size,eligible,offered,baseline,hits,songs}));
}
// Hold recordings and labels fixed. Compare instrument-specific hints with
// the same votes stripped of the instrument, as on the previous client.
if (train.some(([,rows])=>rows.some(r=>r.instrument))) {
  for(const direction of [1,-1]){
    const user="context"+direction;
    setLearning(user,true);
    const used=new Set();
    const choices=row=>[row,row.original,row.explore,row.timing,row.pitch].filter(Boolean);
    const score=(row,x)=>direction*(row.instrument==="guitar"?1:-1)*x.taste[24];
    for(const [left,rows] of train){
      for(const row of rows){
        if(!row.instrument || used.has(row.id)) continue;
        const ordered=choices(row).sort((a,b)=>score(row,b)-score(row,a));
        if(score(row,ordered[0])===score(row,ordered.at(-1)))continue;
        for(const i of [0,ordered.length-1])saveChoice(user,left,{...row,...ordered[i]},i?"no":"yes");
        used.add(row.id);
      }
    }
    const profile=readProfile(user);
    const previous={enabled:true,votes:profile.votes.map(v=>({...v,instrument:undefined}))};
    for(const instrument of ["piano","guitar"]){
      const count={eligible:0,prior:0,oldHits:0,offered:0,hits:0,both:0,matchedOld:0,matchedNew:0};
      for(const [left,items] of test)for(const row of items){
        if(row.instrument!==instrument)continue;
        const values=choices(row).map(x=>score(row,x));
        const best=Math.max(...values);
        if(Math.min(...values)===best)continue;
        count.eligible++;
        const old=preferredVersion(previous,left,{...row,instrument:undefined});
        const cur=preferredVersion(profile,left,row);
        const hit=h=>Number(score(row,h==="suggested"?row:row[h])===best);
        if(old){ count.prior++; count.oldHits+=hit(old); }
        if(cur){ count.offered++; count.hits+=hit(cur); }
        if(old && cur){count.both++; count.matchedOld+=hit(old); count.matchedNew+=hit(cur);}
      }
      console.log(JSON.stringify({instrument,direction,...count}));
    }
  }
}
""",
        ],
        input=json.dumps(inputs),
        text=True,
        check=True,
    )


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
