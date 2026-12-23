"use client";

import { useState } from "react";
import { cueOffset, type overview } from "@/lib/pair-mix";

export function CueAlignment({
  tracks,
  labels,
  onAlign,
}: {
  tracks: ReturnType<typeof overview>;
  labels: [string, string];
  onAlign: (ms: number) => void;
}) {
  const [cues, setCues] = useState<(number | null)[]>([null, null]);
  const [a, b] = cues;
  const ready = a !== null && b !== null;
  const shift = ready ? cueOffset(a, b) : null;
  return (
    <details className="border-y border-black/10 py-2">
      <summary className="cursor-pointer font-medium text-obsidian">Line up two cues</summary>
      <p className="my-2 leading-relaxed">
        Mark the same musical moment in both recordings. Aligning the cues moves one start
        without stretching either performance.
      </p>
      {tracks.map(({ peaks, last }, i) => {
        const cue = cues[i];
        const name = i === 0 ? "Left cue" : "Right cue";
        const update = (value: number) => setCues(cues.map((x, j) => (i === j ? value : x)));
        return (
          <div key={name} className="my-3">
            <div className="flex items-center justify-between gap-2">
              <span className="truncate">{labels[i]}</span>
              <span className="shrink-0 tabular-nums">
                {cue === null ? "Choose a cue" : cue + " ms"}
              </span>
            </div>
            <div className="relative my-1 h-12 overflow-hidden rounded-md bg-black/5 focus-within:ring-2">
              <svg
                aria-hidden
                viewBox="0 0 240 48"
                preserveAspectRatio="none"
                className="absolute inset-0 h-full w-full text-gravel"
              >
                <path
                  d={peaks.map((p, k) => `M${k + 0.5} ${23.6 - 21 * p}v${0.8 + 42 * p}`).join("")}
                  stroke="currentColor"
                  strokeWidth=".8"
                />
              </svg>
              {cue !== null && (
                <span
                  className="absolute inset-y-0 w-0.5 bg-orange-600"
                  style={{ left: `min(calc(100% - 2px), ${(100 * cue) / Math.max(1, last)}%)` }}
                />
              )}
              <input
                aria-label={name}
                aria-valuetext={cue === null ? "No cue selected" : cue + " milliseconds"}
                type="range"
                className="absolute inset-0 h-full w-full cursor-crosshair opacity-0"
                value={cue ?? 0}
                min={0}
                max={last}
                step={1}
                onPointerDown={(e) => {
                  const box = e.currentTarget.getBoundingClientRect();
                  update(
                    Math.round(last * Math.min(1, Math.max(0, (e.clientX - box.left) / box.width))),
                  );
                }}
                onChange={(e) => update(Number(e.currentTarget.value))}
                onKeyDown={(e) => {
                  if (e.key === "Home") update(0);
                }}
              />
            </div>
            <div className="flex justify-between">
              {[-10, 10].map((d) => (
                <button
                  key={d}
                  type="button"
                  className="px-1 py-2 disabled:opacity-40"
                  disabled={cue === null || cue + d < 0 || cue + d > last}
                  aria-label={name + (d < 0 ? " earlier" : " later")}
                  onClick={() => update((cue ?? 0) + d)}
                >
                  {d > 0 ? "+" : ""}
                  {d} ms
                </button>
              ))}
            </div>
          </div>
        );
      })}
      {ready && shift === null && <p role="status">Choose cues no more than 1,250 ms apart.</p>}
      <button
        type="button"
        disabled={shift === null}
        className="rounded-lg border border-black/20 px-3 py-2 text-obsidian disabled:opacity-40"
        onClick={() => {
          if (shift !== null) onAlign(shift);
        }}
      >
        Align cues{shift === null ? "" : ` · ${shift > 0 ? "+" : ""}${shift} ms`}
      </button>
    </details>
  );
}
