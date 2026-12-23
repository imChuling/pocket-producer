// No audio, account or survey data. Deterministic paired decisions and an
// unseen grid of correction sizes. Run from the repository root with Node.
import {correctionLimits,readProfile,saveChoice,setLearning} from "../frontend/src/lib/fit-preferences.ts";
import assert from "node:assert/strict";

const local=new Map();
Object.defineProperty(globalThis,"localStorage",{value:{getItem:k=>local.get(k),setItem:(k,v)=>local.set(k,v)}});
globalThis.window=new EventTarget();
let seed=25;
function rand() {seed=(1664525*seed+1013904223)>>>0;return seed/4294967296;}
for(const axis of ["ms","steps"]) {
  const result={profiles:0,hints:0,correct:0,total:0,tooLarge:0,absoluteError:0,conflictHints:0};
  const max=axis==="ms"?1250:6;
  for(let i=0;i<20;i++){
    const user=axis+i;
    setLearning(user,true);
    for(const instrument of ["piano","guitar"]){
      const limit=axis==="ms"?100+Math.floor(900*rand()):1+Math.floor(4*rand());
      function take(j,size){
        const ms=axis==="ms"?size:0;
        const s=axis==="steps"?size:0;
        return {id:instrument+"take"+j,instrument,edit:{semitones:s,offset_ms:ms},
                taste:[...Array(24).fill(0),s/6,ms/1250,0,0,0,s/6]};
      }
      for(let j=0;j<8;j++){
        const a=Math.floor((limit+1)*rand());
        const b=limit+1+Math.floor((max-limit)*rand());
        const left=instrument+j;
        saveChoice(user,left,take(j,a),"yes");
        saveChoice(user,left,take(j,b),"no");
        if(j<2)assert.equal(correctionLimits(readProfile(user),"new",take(9,0))[axis],undefined);
      }
      result.profiles++;
      const estimate=correctionLimits(readProfile(user),"new",take(9,0))[axis];
      if(estimate!==undefined) {
        result.hints++;
        result.absoluteError+=Math.abs(estimate-limit);
        for(let m=0;m<=max;m+=axis==="ms"?25:1) {
          result.total++;
          result.correct+=Number((m<=limit)===(m<=estimate));
          result.tooLarge+=Number(m>limit && m<=estimate);
        }
      }
      for(let j=8;j<16;j++){
        saveChoice(user,instrument+j,take(j,0),"no");
        saveChoice(user,instrument+j,take(j,max),"yes");
      }
      result.conflictHints+=Number(correctionLimits(readProfile(user),"new",take(19,0))[axis]!==undefined);
    }
  }
  assert.equal(result.conflictHints,0);
  console.log(axis,JSON.stringify(result));
}
