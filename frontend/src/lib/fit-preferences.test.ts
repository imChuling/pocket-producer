import { it, expect, afterEach } from "vitest";
import { readProfile, saveChoice, resetChoices, setLearning, personalize, preferenceCheck } from "./fit-preferences";

const part = (id:string, value:number) => ({id,taste:Array(14).fill(value)});
const a=part("a",.9), b=part("b",-.9);
afterEach(()=>localStorage.clear());
it("learns only from explicit decisions and only within one account",()=>{
  expect(readProfile("me").enabled).toBe(false);
  saveChoice("me","q",a,"yes");
  expect(readProfile("me").votes).toHaveLength(0);
  setLearning("me",true);
  saveChoice("me","q",a,"yes");
  saveChoice("me","q",a,"yes");
  expect(readProfile("me").votes).toHaveLength(1);
  saveChoice("me","q",b,"no");
  const pool=[part("c",-.8),part("d",.8)];
  expect(personalize(readProfile("me"),"other",pool).shown[0].id).toBe("d");
  expect(personalize(readProfile("other"),"other",pool).shown).toEqual(pool);
  expect(personalize(readProfile("me"),"q",[]).shown).toEqual([]);
  setLearning("me",false);
  expect(personalize(readProfile("me"),"other",pool).shown).toEqual(pool);
});
it("supports reversed pairs, corrections, undo and complete erasure",()=>{
  setLearning("me",true);
  saveChoice("me","q",a,"no");
  expect(personalize(readProfile("me"),"a",[part("q",.9)]).shown).toEqual([]);
  saveChoice("me","a",part("q",.9),"yes");
  expect(readProfile("me").votes).toHaveLength(1);
  expect(personalize(readProfile("me"),"q",[b,a]).shown[0]).toEqual(a);
  saveChoice("me","q",a,"undo");
  expect(readProfile("me").votes).toHaveLength(0);
  resetChoices("me");
  expect(localStorage.length).toBe(0);
});

it("learns a small but repeated timbre preference against a shared acoustic background",()=>{
  const subtle=(id:string,t:number)=>{const p=part(id,.25);p.taste[9]=t;return p;};
  setLearning("me",true);
  for(let i=0;i<8;i++){
    saveChoice("me","q"+i,subtle("a"+i,.63),"yes");
    saveChoice("me","q"+i,subtle("b"+i,.51),"no");
  }
  expect(personalize(readProfile("me"),"new",[subtle("left",.49),subtle("right",.62)]).shown[0].id).toBe("right");
});

it("checks later decisions without training on either clip and withdraws invalidated checks",()=>{
  setLearning("me",true);
  const stats=()=>preferenceCheck(readProfile("me"));
  for(let i=0;i<4;i++) saveChoice("me","q"+i,part("a"+i,i%2?-.8:.8),i%2?"no":"yes");
  saveChoice("me","q0",part("a1",-.9),"no");
  expect(stats().tested).toBe(0);
  saveChoice("me","fresh",part("fresh2",.8),"yes");
  expect(stats()).toEqual({tested:1,correct:1,baseline:0});
  saveChoice("me","q1",part("a1",-.8),"undo");
  expect(stats().tested).toBe(0);
  expect(preferenceCheck(readProfile("other")).tested).toBe(0);
});

it("learns temporal differences alongside older votes without inferring missing motion",()=>{
  const movement = (id:string,v:number) => ({id,taste:[...part(id,.3).taste,v,0,0,0,0,0]});
  setLearning("me",true);
  saveChoice("me","old",a,"yes");
  saveChoice("me","old",b,"no");
  for(let i=0;i<5;i++){
    saveChoice("me","q"+i,movement("x"+i,.7),"yes");
    saveChoice("me","q"+i,movement("y"+i,-.7),"no");
  }
  const items=[movement("j",-.7),movement("k",.7)];
  expect(personalize(readProfile("me"),"other",items).shown[0].id).toBe("k");
  expect(readProfile("me").votes.length).toBe(12);
});

it("can follow a changed preference and keep older explicit labels",()=>{
  setLearning("me",true);
  for(let i=0;i<42;i++){
    const now=i>=25;
    saveChoice("me","q"+i,part("a"+i,.9),now?"yes":"no");
    saveChoice("me","q"+i,part("b"+i,-.9),now?"no":"yes");
  }
  const p=readProfile("me");
  expect(personalize(p,"new",[b,a]).shown[0].id).toBe("a");
  expect(personalize(p,"q0",[part("a0",.9)]).shown).toHaveLength(0);
});
it("prevents a single overplayed source from dominating independent contrasts",()=>{
  setLearning("me",true);
  for(let i=0;i<7;i++){
    saveChoice("me","q"+i,part("a"+i,.9),"yes");
    saveChoice("me","q"+i,part("b"+i,-.9),"no");
  }
  for(let i=0;i<16;i++){
    saveChoice("me","one",part("a2-"+i,.9),"no");
    saveChoice("me","one",part("b2-"+i,-.9),"yes");
  }
  expect(personalize(readProfile("me"),"new",[b,a]).shown[0].id).toBe("a");
});

it("learns harmonic edits separately and never hides an unedited take for a rejected shift",()=>{
  const variant=(id:string,steps:number)=>({id,edit:{semitones:steps,offset_ms:232},
      taste:[...Array(20).fill(0),0,0,0,0,Math.abs(steps)/6,0]});
  setLearning("me",true);
  for(let i=0;i<8;i++){
    saveChoice("me","song"+i,variant("take"+i,1),"yes");
    saveChoice("me","song"+i,variant("part"+i,5),"no");
  }
  const p=readProfile("me");
  expect(p.votes).toHaveLength(16);
  expect(personalize(p,"new",[variant("hi",5),variant("lo",1)]).shown[0].id).toBe("lo");
  expect(personalize(p,"song0",[variant("part0",5)]).hidden).toHaveLength(1);
  expect(personalize(p,"song0",[variant("part0",1),part("part0",0)]).hidden).toHaveLength(0);
  expect(personalize(p,"part0",[variant("song0",5)]).hidden).toHaveLength(0);
  saveChoice("me","song0",variant("part0",5),"undo");
  expect(readProfile("me").votes).toHaveLength(15);
});

it("distinguishes different phrase adjustments and learns warp preference without losing old votes",()=>{
  setLearning("me",true);
  saveChoice("me","old",a,"yes");
  const item=(id:string,value:number)=>({id,edit:{semitones:2,offset_ms:0,drift_ms:[value,0,value,0,value]},
    taste:[...Array(28).fill(.1),value/160,.33]});
  for(let i=0;i<6;i++){
    saveChoice("me","q"+i,item("x"+i,120),"no");
    saveChoice("me","q"+i,item("x"+i,0),"yes");
  }
  const p=readProfile("me");
  expect(p.votes).toHaveLength(13);
  expect(personalize(p,"q0",[item("x0",120),item("x0",0)]).hidden).toHaveLength(1);
  expect(personalize(p,"fresh",[item("a1",120),item("b1",0)]).shown[0].id).toBe("b1");
  saveChoice("me","q0",item("x0",120),"undo");
  expect(readProfile("me").votes).toHaveLength(12);
});

it("suggests a version from independent same-take comparisons and retracts it on undo",async()=>{
  const {preferredVersion} = await import("./fit-preferences");
  setLearning("me",true);
  const variants=(id:string)=>{
    const item=(s:number)=>({edit:{semitones:s,offset_ms:0,drift_ms:[0,0,0,0,0]},
      taste:[...Array(24).fill(0),Math.abs(s)/6,0,0,0,0,s/6]});
    return {id,...item(1),original:item(0),explore:item(-3)};
  };
  for(let i=0;i<3;i++){
    const q="song"+i, fit=variants("take"+i);
    saveChoice("me",q,fit,"no");
    saveChoice("me",q,{...fit,...fit.original},"yes");
  }
  const hint=(q="fresh")=>preferredVersion(readProfile("me"),q,variants("unheard"));
  expect(hint()).toBe("original");
  expect(hint("song1")).toBeUndefined();
  saveChoice("me","song1",variants("take1"),"undo");
  expect(hint()).toBeUndefined();
});

it("separates opposite piano and guitar preferences, including pause and undo",async()=>{
  const {preferredVersion}=await import("./fit-preferences");
  const version=(s:number)=>({edit:{semitones:s,offset_ms:0,drift_ms:[0,0,0,0,0]},
    taste:[...Array(24).fill(0),s/6,0,0,0,0,s/6]});
  const fit=(instrument:"piano"|"guitar",i:number)=>({id:instrument+i,instrument,...version(1),
    original:version(0),explore:version(4)});
  setLearning("me",true);
  for(const kind of ["piano","guitar"] as const) {
    for(let i=0;i<3;i++){
      const f=fit(kind,i);
      saveChoice("me","song"+kind+i,{...f,...f.original},kind==="piano"?"yes":"no");
      saveChoice("me","song"+kind+i,{...f,...f.explore},kind==="piano"?"no":"yes");
    }
  }
  const hint=(kind:"piano"|"guitar")=>preferredVersion(readProfile("me"),"fresh",fit(kind,9));
  expect(hint("piano")).toBe("original");
  expect(hint("guitar")).toBe("explore");
  setLearning("me",false);
  expect(hint("guitar")).toBeUndefined();
  setLearning("me",true);
  const f=fit("guitar",1);
  saveChoice("me","songguitar1",{...f,...f.explore},"undo");
  expect(hint("guitar")).toBeUndefined();
  expect(hint("piano")).toBe("original");
});

it("does not mistake contradictory timing comparisons for a preference",async()=>{
  const {preferredVersion}=await import("./fit-preferences");
  setLearning("me",true);
  const option=(ms:number)=>({edit:{semitones:0,offset_ms:ms,drift_ms:[0,0,0,0,0]},
    taste:[...Array(25).fill(0),Math.abs(ms)/1250,0,0,0,0]});
  const trial=(i:number)=>({id:"clip"+i,instrument:"piano" as const,...option(480),
    original:option(0),explore:option(960)});
  const hint=()=>preferredVersion(readProfile("me"),"new",trial(12));
  for(let i=0;i<6;i++){
    const t=trial(i);
    saveChoice("me","a"+i,t,i<2?"yes":"no");
    saveChoice("me","a"+i,{...t,...t.original},i<2?"no":"yes");
  }
  expect(hint()).toBeUndefined();
  for(let i=0;i<2;i++)saveChoice("me","a"+i,trial(i),"undo");
  expect(hint()).toBe("original");
});

it("learns a preference for small timing changes over either extreme",async()=>{
  const {preferredVersion}=await import("./fit-preferences");
  setLearning("me",true);
  const option=(ms:number)=>({edit:{semitones:0,offset_ms:ms,drift_ms:[0,0,0,0,0]},
    taste:[...Array(25).fill(0),ms/1250,0,0,0,0]});
  const trial=(i:number)=>({id:"part"+i,...option(200),original:option(0),explore:option(1050)});
  for(let i=0;i<6;i++){
    const t=trial(i);
    saveChoice("me","q"+i,t,"yes");
    saveChoice("me","q"+i,{...t,...(i%2?t.explore:t.original)},"no");
  }
  expect(preferredVersion(readProfile("me"),"new",trial(12))).toBe("suggested");
});

it("can favor moving the entrance without also shifting pitch",async()=>{
  const {preferredVersion}=await import("./fit-preferences");
  setLearning("me",true);
  const option=(ms:number,s:number)=>({edit:{semitones:s,offset_ms:ms,drift_ms:[0,0,0,0,0]},
    taste:[...Array(24).fill(0),s/6,ms/1250,0,0,0,s/6]});
  const trial=(i:number)=>({id:"song"+i,...option(230,3),original:option(0,0),
    explore:option(900,4),timing:option(230,0)});
  for(let i=0;i<6;i++){
    const t=trial(i);
    saveChoice("me","take"+i,{...t,...t.timing},"yes");
    saveChoice("me","take"+i,i%2?t:{...t,...t.original},"no");
  }
  expect(preferredVersion(readProfile("me"),"fresh",trial(10))).toBe("timing");
});

it("estimates an instrument-specific timing boundary only from isolated contrasts",async()=>{
  const {correctionLimits}=await import("./fit-preferences");
  setLearning("me",true);
  const v=(i:number,ms:number,s=0)=>({id:"take"+i,instrument:"piano" as const,
    edit:{semitones:s,offset_ms:ms,drift_ms:[0,0,0,0,0]},
    taste:[...Array(24).fill(0),s/6,Math.abs(ms)/1250,0,0,0,s/6]});
  const limits=(id="new")=>correctionLimits(readProfile("me"),id,v(12,700));
  for(let i=0;i<3;i++){
    saveChoice("me","a"+i,v(i,100),"yes");
    saveChoice("me","a"+i,v(i,500,1),"no");
  }
  expect(limits().ms).toBeUndefined();
  for(let i=0;i<3;i++)saveChoice("me","a"+i,v(i,500),"no");
  expect(limits().ms).toBe(300);
  expect(limits("a1").ms).toBeUndefined();
  expect(correctionLimits(readProfile("me"),"new",{...v(12,700),instrument:"guitar"}).ms).toBeUndefined();
  saveChoice("me","a1",v(1,500),"undo");
  expect(limits().ms).toBeUndefined();
});

it("discards inconsistent, mixed direction or paused correction limits",async()=>{
  const {correctionLimits}=await import("./fit-preferences");
  setLearning("me",true);
  const v=(i:number,s:number)=>({id:"take"+i,instrument:"guitar" as const,
    edit:{semitones:s,offset_ms:0},taste:[...Array(24).fill(0),Math.abs(s)/6,0,0,0,0,s/6]});
  const limits=()=>correctionLimits(readProfile("me"),"new",v(15,5));
  for(let i=0;i<3;i++){
    saveChoice("me","a"+i,v(i,1),"yes");
    saveChoice("me","a"+i,v(i,-5),"no");
  }
  expect(limits().steps).toBeUndefined();
  for(let i=0;i<3;i++)saveChoice("me","a"+i,v(i,5),"no");
  expect(limits().steps).toBe(3);
  setLearning("me",false);
  expect(limits().steps).toBeUndefined();
  setLearning("me",true);
  for(let i=3;i<6;i++){
    saveChoice("me","a"+i,v(i,1),"no");
    saveChoice("me","a"+i,v(i,5),"yes");
  }
  expect(limits().steps).toBeUndefined();
});


it("does not round a one-semitone preference up to a repeatedly rejected two",async()=>{
  const {correctionLimits}=await import("./fit-preferences");
  setLearning("p",true);
  const item=(i:number,s:number)=>({id:"x"+i,instrument:"guitar" as const,
    edit:{semitones:s,offset_ms:0},taste:[...Array(24).fill(0),s/6,0,0,0,0,s/6]});
  for(let i=0;i<4;i++){
    saveChoice("p","a"+i,item(i,1),"yes");
    saveChoice("p","a"+i,item(i,2),"no");
  }
  expect(correctionLimits(readProfile("p"),"new",item(5,2)).steps).toBe(1);
});
