export type Stereo = [Float32Array, Float32Array];

export function align(parts: Stereo[], rate: number, offsetMs: number): Stereo[] {
  const shift = Math.round(rate * offsetMs / 1000);
  const delays = [Math.max(0, -shift), Math.max(0, shift)];
  const length = Math.min(rate * 10, ...parts.map(([a], i) => a.length + delays[i]));
  if (length <= Math.abs(shift)) throw new Error("No overlap");
  const fade = Math.max(1, Math.round(rate * 0.005));
  return parts.map((part, i) => part.map(channel => {
    const out = new Float32Array(length);
    out.set(channel.subarray(0, length - delays[i]), delays[i]);
    for (let k = 0; k < Math.min(fade, length - delays[i]); k++) {
      out[k + delays[i]] *= k / fade;
      out[length - 1 - k] *= k / fade;
    }
    return out;
  }) as Stereo);
}

export function levels(balance: number) {
  return [0.9 * (100 - balance) / 100, 0.9 * balance / 100];
}

export function wav(parts: Stereo[], rate: number, balance: number) {
  const size = parts[0][0].length * 4;
  const buffer = new ArrayBuffer(44 + size);
  const out = new DataView(buffer);
  const tag = (at: number, name: string) => {
    for (let i = 0; i < name.length; i++) out.setUint8(at + i, name.charCodeAt(i));
  };
  tag(0, "RIFF");
  out.setUint32(4, 36 + size, true);
  tag(8, "WAVEfmt ");
  out.setUint32(16, 16, true);
  out.setUint16(20, 1, true);
  out.setUint16(22, 2, true);
  out.setUint32(24, rate, true);
  out.setUint32(28, rate * 4, true);
  out.setUint16(32, 4, true);
  out.setUint16(34, 16, true);
  tag(36, "data");
  out.setUint32(40, size, true);
  const [a, b] = levels(balance);
  for (let i = 0; i < size / 4; i++) {
    for (let c = 0; c < 2; c++) {
      const sample = parts[0][c][i] * a + parts[1][c][i] * b;
      out.setInt16(44 + i * 4 + c * 2, Math.round(Math.max(-1, Math.min(1, sample)) * 32767), true);
    }
  }
  return buffer;
}

// Time-domain overlap-add for short local auditions. A grain reads at the
// desired pitch ratio, while the grain centers follow the inverse time map.
// Use the same waveform alignment on both channels to preserve stereo timing.
export function transpose(input: Stereo, rate: number, steps: number, drift?: number[] | null): Stereo {
  if (!Number.isInteger(steps) || Math.abs(steps) > 6) throw new Error("Invalid transposition");
  const offsets = [0,...(drift ?? [0,0,0,0,0])];
  if (offsets.length !== 6 || offsets.some((x,i)=>!Number.isInteger(x) || (i && Math.abs(x-offsets[i-1])>160))) {
    throw new Error("Invalid phrase timing");
  }
  const moving = offsets.some(x=>x!==0);
  if (!steps && !moving) return input;
  const knots = offsets.map((x,i)=>(i*2+x/1000)*rate);
  const segment = 2*rate;
  function sourceTime(index:number) {
    if (!moving) return index;
    const i = Math.min(4,knots.filter(k=>k<=index).length-1);
    return (i+(index-knots[i])/(knots[i+1]-knots[i]))*segment;
  }
  const ratio = 2 ** (steps / 12);
  const hop = Math.round(.024 * rate);
  const radius = Math.round(.007 * rate);
  const end = input[0].length / segment;
  const last = Math.min(4,Math.floor(end));
  const n = moving ? Math.round(knots[last]+(end-last)*(knots[last+1]-knots[last])) : input[0].length;
  const output: Stereo = [new Float32Array(n), new Float32Array(n)];
  const fade = Float32Array.from({length:hop}, (_,i)=>.5-.5*Math.cos(Math.PI*i/hop));
  const side = input[0].some(x => Math.abs(x) > .001) ? 0 : 1;
  const source = input[side], target = output[side];
  for (let pos=0;pos<n;pos+=hop) {
    const center=Math.round(sourceTime(pos+hop)-hop*ratio);
    let start=pos===0 ? 0 : center;
    let best=-Infinity;
    const test=(at:number)=>{
      let dot=0, power=1e-10;
      for(let i=0;i<hop && pos+i<n;i+=12){
        const x=source[at+Math.round(i*ratio)] ?? 0;
        dot+=x*target[pos+i];
        power+=x*x;
      }
      const score=dot/Math.sqrt(power)-1e-6*Math.abs(at-center);
      if(score>best){best=score;start=at;}
    };
    if(pos>0) {
      for(let d=-radius;d<=radius;d+=4) test(center+d);
      const peak=start;
      for(let d=-3;d<=3;d++) test(peak+d);
    }
    for(let i=0;i<2*hop && pos+i<n;i++){
      const p=start+i*ratio, k=Math.floor(p), frac=p-k;
      const amount=i>=hop || !pos ? 1 : fade[i];
      for(let ch=0;ch<2;ch++) {
        const v=(input[ch][k]??0)*(1-frac)+(input[ch][k+1]??0)*frac;
        output[ch][pos+i]+=(v-output[ch][pos+i])*amount;
      }
    }
  }
  return output;
}

export function cueOffset(left:number,right:number) {
  if (![left,right].every(n=>Number.isInteger(n) && n>=0 && n<10000) || Math.abs(left-right)>1250) return null;
  return left-right;
}

export function overview(parts:Stereo[],rate:number) {
  return parts.map(([a,b])=>{
    const peaks=Array<number>(240).fill(0);
    for(let i=0;i<a.length;i++) {
      const col=Math.floor(i*peaks.length/a.length);
      peaks[col]=Math.max(peaks[col],Math.abs(a[i]),Math.abs(b[i]));
    }
    const scale=Math.max(.001,...peaks);
    return {peaks:peaks.map(x=>x/scale),last:Math.max(0,Math.ceil(a.length*1000/rate)-1)};
  });
}

// Play the two original excerpts in order. Both channels have the same total
// length so preview, loop and WAV export use exactly the same sample offsets.
export function inTurns(parts: Stereo[], rate: number): Stereo[] {
  const start = parts[0][0].length + Math.round(rate * 0.35);
  const size = start + parts[1][0].length;
  const fade = Math.max(1, Math.round(rate * 0.005));
  return parts.map((part, i) => part.map(channel => {
    const out = new Float32Array(size);
    const offset = i === 0 ? 0 : start;
    out.set(channel, offset);
    for (let k = 0; k < Math.min(fade, channel.length / 2); k++) {
      out[offset + k] *= k / fade;
      out[offset + channel.length - 1 - k] *= k / fade;
    }
    return out;
  }) as Stereo);
}
