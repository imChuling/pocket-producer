import { expect, it } from "vitest";
import { align, wav } from "./pair-mix";

it("delays the second part, preserves stereo, and encodes a single pass", () => {
  const a = new Float32Array(12000).fill(0.5);
  const b = new Float32Array(12000).fill(-0.5);
  const shifted = align([[a,a],[b,a]],1000,200);
  expect(shifted[0][0].length).toBe(10000);
  expect(shifted[1][0][140]).toBe(0);
  expect(shifted[1][0][220]).toBe(-0.5);
  const view = new DataView(wav(shifted,1000,100));
  expect(view.getUint32(0)).toBe(0x52494646);
  expect(view.getUint32(40,true)).toBe(40000);
  expect(view.getInt16(44+220*4,true)).toBeLessThan(0);
  expect(view.getInt16(46+220*4,true)).toBeGreaterThan(0);
  expect(align([[a,a],[b,a]],1000,-200)[0][0][100]).toBe(0);
  expect(a[100]).toBe(0.5);
});

it("changes pitch without changing length or stereo phase",async()=>{
  const { transpose }=await import("./pair-mix");
  const rate=24000;
  const y=Float32Array.from({length:rate*2},(_,i)=>Math.sin(440*2*Math.PI*i/rate));
  for(const steps of [-5,4]){
    const [a,b]=transpose([y,y],rate,steps);
    expect(a.length).toBe(y.length);
    expect(a.every((s,i)=>s===b[i] && Number.isFinite(s))).toBe(true);
    const hz=a.slice(rate/2,rate*1.5).reduce((s,v,i)=>s+Number(v>0&&a[i+rate/2-1]<=0),0);
    expect(Math.abs(hz-440*2**(steps/12))).toBeLessThan(5);
  }
});

it("maps phrase times monotonically without changing a held pitch",async()=>{
  const {transpose}=await import("./pair-mix");
  const rate=24000, n=8*rate;
  const tone=Float32Array.from({length:n},(_,i)=>Math.sin(440*2*Math.PI*i/rate));
  const right=Float32Array.from(tone,(v,i)=>Math.abs(i-4*rate)<rate*.05?v:0);
  const [a,b]=transpose([tone,right],rate,0,[120,240,120,0,-120]);
  const where=b.findIndex(v=>Math.abs(v)>.2)/rate;
  expect(Math.abs(where-4.19)).toBeLessThan(.04);
  const hz=a.slice(rate,rate*3).reduce((s,v,i)=>s+Number(v>0&&a[i+rate-1]<=0),0)/2;
  expect(Math.abs(hz-440)).toBeLessThan(4);
  expect(a.length).toBe(n);
  expect(transpose([tone,tone],rate,0,[-100,-200,-300,-400,-500])[0].length).toBe(n-rate*.4);
  expect(()=>transpose([tone,tone],rate,0,[0,500,0,0,0])).toThrow();
});

it("lines up interior cues without stretching pickups, handles both directions and guards limits",async()=>{
  const {cueOffset,overview}=await import("./pair-mix");
  for(const [left,right] of [[1650,1100],[950,1700],[350,350]]) {
    const make=(at:number):[Float32Array,Float32Array]=>{
      const data=new Float32Array(4000);
      data[at]=1;data[at-200]=.5;data[at+600]=.25;
      return [new Float32Array(4000),data];
    };
    const ms=cueOffset(left,right);
    expect(ms).toBe(left-right);
    const pair=[make(left),make(right)];
    const curves=overview(pair,1000);
    expect(Math.max(...curves[0].peaks)).toBe(1);
    const parts=align(pair,1000,ms!);
    expect(parts[0][1]).toEqual(parts[1][1]);
    expect(parts[0][1][Math.max(left,right)-200]).toBe(.5);
    expect(parts[0][1][Math.max(left,right)+600]).toBe(.25);
  }
  expect(cueOffset(0,1251)).toBeNull();
  expect(cueOffset(0,1250)).toBe(-1250);
  expect(cueOffset(-1,0)).toBeNull();
  expect(cueOffset(12.5,20)).toBeNull();
});

it("places the response after the entire call and preserves both performances", async () => {
  const { inTurns } = await import("./pair-mix");
  const a = new Float32Array(1600);
  const b = new Float32Array(1300);
  a[50] = 0.7;
  a[1391] = 0.5;
  b[37] = 0.5;
  b[1203] = -0.3;
  const [first, next] = inTurns([[a, a], [b, b]], 1000);
  expect(first[0].length).toBe(3250);
  expect(first[1][1391]).toBe(0.5);
  expect(next[0][1987]).toBe(0.5);
  expect(next[1][3153]).toBeCloseTo(-0.3);
  expect(next[0].subarray(0,1950).some(Boolean)).toBe(false);
  expect(a[50]).toBeCloseTo(0.7);
});
