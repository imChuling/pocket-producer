// Library-only, device-local taste model. No titles, files or individual embeddings.
import { useSyncExternalStore } from "react";
import type { PairEdit } from "../types/index";

export type Choice = "yes" | "no" | "undo";
type Instrument = "piano" | "guitar";
type Item = { id: string; taste?: number[]; edit?: PairEdit; instrument?: Instrument };
// A shifted recording has a direction. An explicit rejection applies only to
// the heard arrangement, never to the underlying performance.
const versionKey = (left:string,item:Item) => item.edit ?
  JSON.stringify([left,item.edit.semitones,item.edit.offset_ms,...(item.edit.drift_ms?.some(Boolean) ? item.edit.drift_ms : [])]) : undefined;
const labelKey = (pair:string, version?:string) => JSON.stringify([pair,version]);
type Decision = "yes" | "no";
type Vote = {
  pair: string;
  anchor?: string;
  instrument?: Instrument;
  features: number[];
  motion?: number[];
  arrangement?: number[];
  version?: string;
  choice: Decision;
  check?: { prediction: Decision; baseline: Decision; version?: number };
};
type Profile = { enabled: boolean; votes: Vote[] };
const size = 30;
const legacySize = 14;
const limit = 128;
const event = "pp:pair-preferences";
const key = (user: string) => "pp:pair-preferences:v1:" + user;
const pairKey = (a: string, b: string) => JSON.stringify([a,b].sort());
const valid = (x: unknown): x is number[] => Array.isArray(x) && (x.length === legacySize || x.length === 20 || x.length === 26 || x.length === size) &&
  x.every(v => typeof v === "number" && Number.isFinite(v) && Math.abs(v) <= 1);

function raw(user: string) {
  try { return user ? localStorage.getItem(key(user)) : null; }
  catch { return null; }
}

function validPair(pair: string) {
  const ids = JSON.parse(pair);
  return Array.isArray(ids) && ids.length === 2 && ids.every(id => typeof id === "string" && id) &&
    ids[0] !== ids[1] && pairKey(ids[0], ids[1]) === pair;
}

function parse(value: string | null): Profile {
  if (value) {
    try {
      const p = JSON.parse(value);
      if (typeof p.enabled === "boolean" && Array.isArray(p.votes) &&
        p.votes.length <= limit && p.votes.every((v: Vote) =>
          typeof v.pair === "string" && validPair(v.pair) &&
          (v.instrument===undefined || v.instrument==="piano" || v.instrument==="guitar") &&
          (v.anchor === undefined || JSON.parse(v.pair).includes(v.anchor)) && valid(v.features) && v.features.length === legacySize &&
          (v.motion === undefined || (Array.isArray(v.motion) && v.motion.length === 6 && valid([...v.features,...v.motion]))) &&
          (v.version === undefined ? v.arrangement === undefined :
            typeof v.version === "string" && v.version.length <= 256 && Array.isArray(JSON.parse(v.version)) && JSON.parse(v.version)[0] === v.anchor &&
            !!v.motion && Array.isArray(v.arrangement) && [6,10].includes(v.arrangement.length) &&
            valid([...v.features,...v.motion,...v.arrangement])) &&
          ["yes","no"].includes(v.choice) && (!v.check ||
            [v.check.prediction,v.check.baseline].every(x => x === "yes" || x === "no")))) {
        return p;
      }
    } catch { /* Ignore damaged local state. */ }
  }
  return {enabled:false, votes:[]};
}

function subscribe(listener: () => void) {
  window.addEventListener(event,listener);
  window.addEventListener("storage",listener);
  return () => {
    window.removeEventListener(event,listener);
    window.removeEventListener("storage",listener);
  };
}

export function useProfile(user: string) {
  return parse(useSyncExternalStore(subscribe, () => raw(user), () => null));
}

export function readProfile(user: string) {
  return parse(raw(user));
}

function store(user: string, profile: Profile | null) {
  if (!user) throw new Error("Missing owner");
  if (profile) localStorage.setItem(key(user), JSON.stringify(profile));
  else localStorage.removeItem(key(user));
  window.dispatchEvent(new Event(event));
}

export const setLearning = (user: string, enabled: boolean) =>
  store(user,{...readProfile(user),enabled});
export const resetChoices = (user: string) => store(user,null);

export function saveChoice(user:string, left:string, item:Item, choice:Choice) {
  const current=readProfile(user);
  if (!current.enabled || !left || !item.id || left===item.id) return;
  const pair=pairKey(left,item.id);
  const version = versionKey(left,item);
  const previous = current.votes.findIndex(v => v.pair === pair && v.version === version);
  if (previous >= 0 && current.votes[previous].choice === choice) return;
  // A correction invalidates subsequent forecasts which might depend on it.
  const votes = previous < 0 ? [...current.votes] : [
    ...current.votes.slice(0, previous),
    ...current.votes.slice(previous + 1).map(v => ({ ...v, check: undefined })),
  ];
  if (choice !== "undo") {
    if (!valid(item.taste) || Boolean(version) !== (item.taste.length >= 26)) return;
    const check = previous < 0 ? forecast(votes, left, item.id, item.taste) : undefined;
    votes.push({pair,anchor:left,instrument:item.instrument,choice,features:item.taste.slice(0,legacySize),check,
      motion:item.taste.length>=20 ? item.taste.slice(legacySize,20) : undefined,
      version,arrangement:version ? item.taste.slice(20) : undefined});
  }
  store(user,{enabled:true,votes:votes.slice(-limit)});
}

const dot=(a:number[],b:number[])=>a.reduce((s,v,i)=>s+v*b[i],0);

// Refit a balanced elastic-net logistic head from the current labels.
// Replacing or undoing a vote leaves no stale gradient behind.
function learn(votes:Vote[]) {
  const positive=votes.filter(v=>v.choice==="yes").length;
  const negative=votes.length-positive;
  const w=Array<number>(size).fill(0);
  if (!positive || !negative) return () => 0;
  // Cosines vary much less than categorical flags. Scale from this user's votes only.
  // Older votes and percussion have no pitched motion. Missing dimensions
  // contribute zero after normalization, and never bias the observed mean.
  const rows = votes.map(v=>[...v.features,...(v.motion ?? []),...(v.arrangement ?? [])]);
  const columns = w.map((_,i)=>rows.filter(x=>x.length>i).map(x=>x[i]));
  const mean = columns.map(c=>c.reduce((s,x)=>s+x,0)/Math.max(c.length,1));
  const scale = columns.map((c,i)=>Math.max(.06, Math.sqrt(
    c.reduce((s,x)=>s+(x-mean[i])**2,0)/Math.max(c.length,1))));
  const normalize=(x:number[])=>mean.map((m,i)=>
    Math.max(-2.5,Math.min(2.5,((x[i]??m)-m)/scale[i])));
  // Only compare explicit opposite answers with the same query recording.
  // Older votes have no known anchor. Keep them as individual examples.
  const groups = new Map<string, number[]>();
  votes.forEach((v,i) => {
    const id = v.anchor === undefined ? "pair:"+v.pair : "anchor:"+v.anchor;
    const group = groups.get(id) ?? [];
    group.push(i);
    groups.delete(id);
    groups.set(id,group);
  });
  const examples = rows.map(normalize);
  const evidence: {x:number[]; y:number; mass:number}[] = [];
  let order = 0;
  for (const group of groups.values()) {
    // Count distinct recording contexts, not elapsed wall time or repeated clicks.
    const mass = 2 ** (-(groups.size-1-order++)/12);
    for (const i of group) {
      evidence.push({x:examples[i],y:Number(votes[i].choice==="yes"),mass:mass/group.length});
    }
    const kept = group.filter(i=>votes[i].choice==="yes");
    const rejected = group.filter(i=>votes[i].choice==="no");
    if (!kept.length || !rejected.length) continue;
    const gap = mean.map((_,k) => {
      const a = kept.filter(i=>rows[i].length>k);
      const b = rejected.filter(i=>rows[i].length>k);
      if (!a.length || !b.length) return 0;
      const average = (ids:number[]) => ids.reduce((s,i)=>s+examples[i][k],0)/ids.length;
      return (average(a)-average(b))/2;
    });
    evidence.push({x:gap,y:1,mass:mass/2},{x:gap.map(v=>-v),y:0,mass:mass/2});
  }
  const totals = [0,0];
  for (const {y,mass} of evidence) totals[y]+=mass;
  for(let step=0;step<48;step++){
    const grad=w.map(v=>.16*v);
    for(const {x,y,mass} of evidence){
      const error=(1/(1+Math.exp(-dot(w,x)))-y)*mass/(2*totals[y]);
      for(let i=0;i<size;i++) grad[i]+=error*x[i];
    }
    // Shrink incidental cues in small personal histories. Independent
    // repeated contrasts survive the soft threshold.
    for(let i=0;i<size;i++) {
      const next = w[i] - .12*grad[i];
      w[i] = Math.sign(next) * Math.max(0,Math.abs(next)-.12*.045);
    }
  }
  return (features:number[])=>dot(w,normalize(features));
}

// Shadow evaluation. No current choice, shared take or future label enters a forecast.
function forecast(votes: Vote[], left: string, right: string, features: number[]): Vote["check"] {
  const independent = votes.filter(v => {
    const ids: string[] = JSON.parse(v.pair);
    return !ids.includes(left) && !ids.includes(right);
  });
  const yes = independent.filter(v => v.choice === "yes").length;
  const no = independent.length - yes;
  if (Math.min(yes, no) < 2) return;
  const baseline = yes >= no ? "yes" : "no";
  const score = learn(independent)(features);
  return { version: 21, baseline, prediction: score === 0 ? baseline : score > 0 ? "yes" : "no" };
}

export function preferenceCheck(profile: Profile) {
  let tested = 0, correct = 0, baseline = 0;
  for (const {choice, check} of profile.votes) {
    if (check?.version !== 21) continue;
    tested++;
    correct += Number(check.prediction === choice);
    baseline += Number(check.baseline === choice);
  }
  return {tested, correct, baseline};
}

export function personalize<T extends Item>(profile:Profile, left:string, items:T[]) {
  const votes=profile.enabled ? profile.votes : [];
  const labels=new Map(votes.map(v=>[labelKey(v.pair,v.version),v.choice]));
  const choice=(item:T)=>labels.get(labelKey(pairKey(left,item.id),versionKey(left,item)));
  const predict=learn(votes);
  const ranked=items.map((item,i)=>{
    const x=valid(item.taste)?predict(item.taste):0;
    const score=(choice(item)==="yes"?5:0)-i*.3 + Math.tanh(x);
    return {item,score};
  });
  const shown=ranked.filter(r=>choice(r.item)!=="no").sort((a,b)=>b.score-a.score).map(r=>r.item);
  return {shown,hidden:items.filter(item=>choice(item)==="no"),choice};
}

// A hint may compare versions of the same performance. It never changes playback.
// Only paired, opposite votes provide evidence about the treatment itself.
type Variant = {edit: PairEdit; taste?: number[]};
type AlternateItem = Item & {original?: Variant; explore?: Variant; timing?: Variant; pitch?: Variant};
export function preferredVersion(profile:Profile,left:string,item:AlternateItem) {
  if (!profile.enabled || !item.original || !item.explore || !item.edit) return;
  const groups=new Map<string,Vote[]>();
  for (const vote of profile.votes) {
    if (!vote.anchor || !vote.version || vote.arrangement?.length!==10) continue;
    if (vote.pair===pairKey(left,item.id) && vote.anchor===left) return;
    // A musician may prefer untouched piano but adventurous guitar edits.
    // Legacy votes still inform global ranking. Don't infer their instrument.
    if (item.instrument && vote.instrument!==item.instrument) continue;
    const ids:string[]=JSON.parse(vote.pair);
    if (ids.includes(left) || ids.includes(item.id)) continue;
    const key=labelKey(vote.pair,vote.anchor);
    groups.set(key,[...(groups.get(key)??[]),vote]);
  }
  // Presence of edits matters separately from their size and direction.
  const cues=(a:number[])=>[Number(a[4]===0),Number(a[5]===0),Number(a[8]===0),
    a[4],a[5],a[8],a[9],a[7],a[6],
    // A taste for subtle corrections can coexist with rejecting both extremes.
    ...[4,5,8].map(i=>a[i]===0 ? 0 : Math.exp(-(((a[i]-.2)/.24)**2)))];
  const used=new Set<string>();
  const dimensions=cues(Array(10).fill(0)).length;
  const w=Array<number>(dimensions).fill(0);
  const contrasts:number[][]=[];
  for(const group of [...groups.values()].reverse()) {
    const ids:string[]=JSON.parse(group[0].pair);
    if(ids.some(id=>used.has(id)))continue;
    const yes=group.filter(v=>v.choice==="yes");
    const no=group.filter(v=>v.choice==="no");
    if(!yes.length || !no.length)continue;
    const mass=2**(-used.size/24);
    ids.forEach(id=>used.add(id));
    const delta=Array<number>(dimensions).fill(0);
    for(const v of group) {
      const sign=v.choice==="yes"?1/yes.length:-1/no.length;
      cues(v.arrangement!).forEach((x,i)=>{delta[i]+=sign*x;});
    }
    contrasts.push(delta);
    delta.forEach((v,i)=>{w[i]+=mass*v;});
  }
  if(used.size<6)return;
  const limits=correctionLimits(profile,left,item);
  const options={suggested:item,original:item.original,explore:item.explore,timing:item.timing,pitch:item.pitch};
  const seen=new Set<string>();
  const candidates=(Object.keys(options) as (keyof typeof options)[]).flatMap(name=>{
    const option=options[name];
    if (!option) return [];
    const outside=option.edit && (Math.abs(option.edit.semitones)>(limits.steps??Infinity) ||
        Math.abs(option.edit.offset_ms)>(limits.ms??Infinity));
    const key=versionKey(left,{...option,id:item.id});
    if(!key || seen.has(key) || !valid(option.taste) || option.taste.length!==30)return [];
    seen.add(key);
    const features=cues(option.taste.slice(20));
    return [{name,features,outside,score:dot(w,features)}];
  }).sort((a,b)=>b.score-a.score);
  if(candidates.length<2 || candidates[0].outside || candidates[0].score-candidates[1].score<=.15)return;
  // Check each distinct alternative. Repeating one loud contrast should
  // never drown out a split history. Ignore uninformative comparisons.
  for(const other of candidates.slice(1)) {
    const difference=candidates[0].features.map((v,i)=>v-other.features[i]);
    const votes=contrasts.map(x=>dot(x,difference)).filter(x=>Math.abs(x)>.005);
    if(votes.length<3 || votes.filter(x=>x>0).length<.75*votes.length)return;
  }
  return candidates[0].name;
}

// Estimate a soft ceiling from comparisons in which just one control moved.
// The signed settings are recovered from existing local version keys. No
// preference is inferred from a skip, a failed load or a change of direction.
export function correctionLimits(profile:Profile,left:string,item:Item):{steps?:number;ms?:number} {
  if (!profile.enabled || !item.instrument) return {};
  const groups=new Map<string,Vote[]>();
  for (const v of profile.votes) {
    if (v.instrument!==item.instrument || !v.anchor || !v.version || v.arrangement?.length!==10) continue;
    const ids:string[]=JSON.parse(v.pair);
    if(ids.includes(left) || ids.includes(item.id))continue;
    const key=labelKey(v.pair,v.anchor);
    groups.set(key,[...(groups.get(key)??[]),v]);
  }
  const midpoint=(axis:0|1)=>{
    const used=new Set<string>();
    const samples:number[]=[];
    let lower=0;
    let upper=Infinity;
    for(const group of [...groups.values()].reverse()){
      const ids:string[]=JSON.parse(group[0].pair);
      if(ids.some(id=>used.has(id))) continue;
      const deltas:number[]=[];
      let accepted=0;
      let rejected=Infinity;
      for(const yes of group.filter(v=>v.choice==="yes")){
        const a=JSON.parse(yes.version!).slice(1);
        if(!Array.isArray(a) || !a.every(Number.isFinite))continue;
        for(const no of group.filter(v=>v.choice==="no")){
          const b=JSON.parse(no.version!).slice(1);
          if(!Array.isArray(b) || !b.every(Number.isFinite) || a.length!==b.length ||
             a.some((value:number,i:number)=>i!==axis && b[i]!==value)) continue;
          const x=a[axis],y=b[axis];
          if(x*y<0 || Math.abs(x)===Math.abs(y))continue;
          deltas.push(Math.sign(Math.abs(y)-Math.abs(x))*(Math.abs(x)+Math.abs(y))/2);
          if (Math.abs(x)<Math.abs(y)) {
            accepted=Math.max(accepted,Math.abs(x));
            rejected=Math.min(rejected,Math.abs(y));
          }
        }
      }
      if(!deltas.length || deltas.some(x=>x*deltas[0]<0))continue;
      ids.forEach(id=>used.add(id));
      lower=Math.max(lower,accepted);
      upper=Math.min(upper,rejected);
      samples.push(deltas.sort((a,b)=>a-b)[Math.floor(deltas.length/2)]);
    }
    const support=samples.filter(x=>x>0).sort((a,b)=>a-b);
    if(support.length<3 || support.length<.75*samples.length)return;
    // The first rejected integer is outside the interval, even when
    // the observed boundary falls exactly between two semitones.
    if(lower>=upper)return;
    const i=Math.floor(support.length/2);
    const center=Math.floor((support[i]+support[support.length-1-i])/2);
    return Math.max(lower,Math.min(center,upper-1));
  };
  return {steps:midpoint(0),ms:midpoint(1)};
}
