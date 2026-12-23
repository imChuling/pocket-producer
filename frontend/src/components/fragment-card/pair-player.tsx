"use client";

import { useEffect, useRef, useState } from "react";
import { getIdToken } from "@/lib/firebase";

import { apiPost } from "@/lib/api";
import { CueAlignment } from "./cue-alignment";
import { align, inTurns, levels, overview, transpose, wav, type Stereo } from "@/lib/pair-mix";
import type { PairEdit, PairMix } from "@/types";

export function PairPlayer({
  left,
  right,
  labels,
  projectId,
  saved,
  onLocked,
  onSaved,
  edit,
  versioned,
  onHeard,
}: {
  versioned?: boolean;
  onHeard?: () => void;
  edit?: PairEdit;
  projectId?: string;
  saved?: PairMix;
  onSaved?: (mix: PairMix) => void;
  onLocked?: (locked: boolean) => void;
  left: string;
  right: string;
  labels?: [string, string];
}) {
  const [preview, setPreview] = useState<"loading" | "playing" | null>(null);
  const [error, setError] = useState("");
  const active = useRef<AbortController | null>(null);
  const mix = useRef<GainNode[] | null>(null);
  const initial = saved?.left === left && saved.right === right ? saved : undefined;
  const balanceRef = useRef(initial?.balance ?? 50);
  const [balance, setBalance] = useState(initial?.balance ?? 50);
  const [offset, setOffset] = useState(initial?.offset_ms ?? edit?.offset_ms ?? 0);
  const [steps, setSteps] = useState(initial?.semitones ?? edit?.semitones ?? 0);
  const drift = initial?.drift_ms ?? edit?.drift_ms;
  const [follow, setFollow] = useState(initial?.follow_drift ?? true);
  const [loop, setLoop] = useState(initial?.loop ?? false);
  const [answer, setAnswer] = useState(initial?.arrangement === "answer");
  const [baseline, setBaseline] = useState({
    answer,
    balance,
    offset,
    steps,
    follow,
    loop,
    revision: saved?.revision ?? 0,
  });
  const changed =
    answer !== baseline.answer ||
    balance !== baseline.balance ||
    offset !== baseline.offset ||
    steps !== baseline.steps ||
    loop !== baseline.loop ||
    (drift?.some(Boolean) && follow !== baseline.follow);
  const [saveFailed, setSaveFailed] = useState(false);
  const [saving, setSaving] = useState(false);
  useEffect(() => {
    onLocked?.(!!changed || saving);
  }, [changed, saving, onLocked]);
  const [tracks, setTracks] = useState<{
    left: string;
    right: string;
    views: ReturnType<typeof overview>;
  }>();
  const [notice, setNotice] = useState("");
  const cache = useRef<{ parts: Stereo[]; rate: number } | null>(null);

  useEffect(
    () => () => {
      active.current?.abort();
      cache.current = null;
    },
    [left, right],
  );

  async function save() {
    if (!projectId || saving) return;
    setSaving(true);
    setSaveFailed(false);
    setNotice("");
    try {
      const result = await apiPost<PairMix>("/projects/" + projectId + "/mix", {
        left,
        right,
        loop,
        balance,
        ...(answer ? { arrangement: "answer" } : {}),
        offset_ms: offset,
        semitones: steps,
        revision: baseline.revision,
        ...(drift ? { drift_ms: drift, follow_drift: follow } : {}),
      });
      setBaseline({ answer, balance, offset, steps, follow, loop, revision: result.revision });
      onSaved?.(result);
      setNotice("Mix saved");
    } catch {
      setSaveFailed(true);
    } finally {
      setSaving(false);
    }
  }

  function revert() {
    active.current?.abort();
    applyBalance(baseline.balance);
    setOffset(baseline.offset);
    setSteps(baseline.steps);
    setFollow(baseline.follow);
    setLoop(baseline.loop);
    setAnswer(baseline.answer);
    setSaveFailed(false);
    setNotice("Restored the last saved mix.");
  }

  function applyBalance(value: number) {
    setNotice("");
    balanceRef.current = value;
    setBalance(value);
    mix.current?.forEach((node, index) => {
      node.gain.setTargetAtTime(levels(value)[index], node.context.currentTime, 0.012);
    });
  }

  async function audition(download = false) {
    window.dispatchEvent(new Event("pp:stop-auditions"));
    if (preview && !download) return;
    setError("");
    const controller = new AbortController();
    active.current = controller;
    const { signal } = controller;
    const stop = () => controller.abort();
    window.addEventListener("pp:stop-auditions", stop, { signal });
    signal.addEventListener(
      "abort",
      () => {
        active.current = null;
        mix.current = null;
        setPreview(null);
      },
      { once: true },
    );
    setPreview("loading");
    try {
      const context = new AudioContext();
      signal.addEventListener(
        "abort",
        () => {
          void context.close();
        },
        { once: true },
      );
      await context.resume();
      const rate = context.sampleRate;
      let original = cache.current?.rate === rate ? cache.current.parts : undefined;
      if (!original) {
        const token = await getIdToken();
        if (!token || signal.aborted) throw new Error();
        original = await Promise.all(
          [left, right].map(async (part) => {
            const response = await fetch(`/api/fragments/${part}/audio`, {
              headers: { Authorization: `Bearer ${token}` },
              signal,
            });
            if (!response.ok) throw new Error();
            const data = await context.decodeAudioData(await response.arrayBuffer());
            const a = data.getChannelData(0).slice(0, rate * 10);
            const b = data.numberOfChannels > 1 ? data.getChannelData(1).slice(0, rate * 10) : a;
            return [a, b] as Stereo;
          }),
        );
        if (signal.aborted) return;
        if (projectId) {
          cache.current = { rate, parts: original };
          setTracks({ left, right, views: overview(original, rate) });
        }
      }
      const clips = answer
        ? inTurns(original, rate)
        : align(
            [original[0], transpose(original[1], rate, steps, follow ? drift : undefined)],
            rate,
            offset,
          );
      if (download) {
        const file = new Blob([wav(clips, rate, balanceRef.current)], { type: "audio/wav" });
        const link = document.createElement("a");
        link.href = URL.createObjectURL(file);
        link.download = "Pocket-Producer-sketch.wav";
        link.click();
        setTimeout(() => URL.revokeObjectURL(link.href), 30000);
        stop();
        return;
      }
      const gains = clips.map((_, i) => {
        const gain = context.createGain();
        gain.gain.value = levels(balanceRef.current)[i];
        gain.connect(context.destination);
        return gain;
      });
      mix.current = gains;
      const start = context.currentTime + 0.05;
      clips.forEach((clip, index) => {
        const source = context.createBufferSource();
        const buffer = context.createBuffer(2, clip[0].length, rate);
        buffer.getChannelData(0).set(clip[0]);
        buffer.getChannelData(1).set(clip[1]);
        source.buffer = buffer;
        source.loop = loop;
        source.connect(gains[index]);
        if (!index) source.onended = stop;
        source.start(start);
      });
      if (onHeard && !projectId) {
        // Count time on the audio clock. Failed loads and early stops do not unlock voting.
        const timer = window.setInterval(() => {
          if (
            context.state === "running" &&
            context.currentTime - start >= 1.5 + Math.abs(offset) / 1000
          ) {
            window.clearInterval(timer);
            if (!signal.aborted) onHeard();
          }
        }, 100);
        signal.addEventListener("abort", () => window.clearInterval(timer), { once: true });
      }
      setPreview("playing");
    } catch {
      if (!signal.aborted) setError("Couldn't play both parts. Try them individually.");
      stop();
    }
  }

  return (
    <div className={labels ? "min-w-0 space-y-2" : ""}>
      {projectId && (
        <div role="group" aria-label="Arrangement" className="flex gap-1 rounded-xl bg-black/5 p-1">
          {["Together", "In turns"].map((mode, i) => (
            <button
              key={mode}
              type="button"
              aria-pressed={answer === (i === 1)}
              disabled={saving}
              className="min-h-10 flex-1 rounded-lg text-sm text-gravel aria-pressed:bg-white aria-pressed:font-medium aria-pressed:text-obsidian aria-pressed:shadow-sm"
              onClick={() => {
                if (answer === (i === 1)) return;
                active.current?.abort();
                setAnswer(i === 1);
                setNotice("");
                setError("");
              }}
            >
              {mode}
            </button>
          ))}
        </div>
      )}
      <button
        className={
          labels
            ? "min-h-10 rounded-xl bg-obsidian px-4 py-2 text-sm text-white"
            : "min-h-10 py-2 text-obsidian underline underline-offset-4"
        }
        onClick={() => audition()}
      >
        {!preview
          ? answer
            ? "Play in turns"
            : versioned
              ? "Play version"
              : edit
                ? "Play edit"
                : "Play together"
          : preview === "playing"
            ? "Stop pair"
            : "Cancel preview"}
      </button>
      {labels && (
        <fieldset disabled={saving} className="min-w-0 space-y-1 text-sm text-gravel">
          <div className="flex justify-between gap-3">
            <span className="truncate">{labels[0]}</span>
            <span className="truncate">{labels[1]}</span>
          </div>
          <input
            type="range"
            min="0"
            max="100"
            value={balance}
            aria-label="Part balance"
            aria-valuetext={
              labels[0] + " " + (100 - balance) + "%, " + labels[1] + " " + balance + "%"
            }
            onChange={(e) => applyBalance(Number(e.currentTarget.value))}
            className="w-full accent-obsidian"
          />
          <div className="flex justify-between">
            <button onClick={() => applyBalance(0)} className="py-2">
              Solo left
            </button>
            <button onClick={() => applyBalance(50)} className="py-2">
              Center
            </button>
            <button onClick={() => applyBalance(100)} className="py-2">
              Solo right
            </button>
          </div>
          {!answer && (
            <>
              <label className="block border-t border-black/10 pt-3">
                Right part · {steps > 0 ? "+" : ""}
                {steps} semitones
                <input
                  type="range"
                  min="-6"
                  max="6"
                  step="1"
                  value={steps}
                  aria-label="Right part pitch"
                  className="my-2 w-full accent-obsidian"
                  onChange={(e) => {
                    active.current?.abort();
                    setSteps(Number(e.currentTarget.value));
                    setNotice("");
                  }}
                />
              </label>
              <button
                className="min-h-10 py-2"
                onClick={() => {
                  active.current?.abort();
                  setSteps(0);
                  setNotice("");
                }}
              >
                Reset pitch
              </button>
              <label className="block pt-2">
                Timing ·{" "}
                {offset === 0
                  ? "Together"
                  : (offset > 0 ? "Right" : "Left") + " starts " + Math.abs(offset) + " ms later"}
                <input
                  type="range"
                  min="-1250"
                  max="1250"
                  step={offset % 10 ? 1 : 10}
                  value={offset}
                  aria-label="Timing offset"
                  className="my-2 w-full accent-obsidian"
                  onChange={(e) => {
                    active.current?.abort();
                    setOffset(Number(e.currentTarget.value));
                    setNotice("");
                  }}
                />
              </label>
              {tracks && tracks.left === left && tracks.right === right && (
                <CueAlignment
                  key={left + ":" + right}
                  tracks={tracks.views}
                  labels={labels}
                  onAlign={(ms) => {
                    active.current?.abort();
                    setOffset(ms);
                    setFollow(false);
                    setNotice("Cues aligned. Listen again, then save the mix to keep this timing.");
                  }}
                />
              )}
              {drift?.some(Boolean) && (
                <label className="flex items-center gap-2 py-2">
                  <input
                    type="checkbox"
                    checked={follow}
                    onChange={(e) => {
                      active.current?.abort();
                      setFollow(e.currentTarget.checked);
                      setNotice("");
                    }}
                  />{" "}
                  Follow phrase timing
                </label>
              )}
            </>
          )}
          <div className="flex items-center justify-between">
            {!answer && <button
              className="py-2"
              onClick={() => {
                active.current?.abort();
                setOffset(0);
                setFollow(false);
                setNotice("");
              }}
            >
              Reset timing
            </button>}
            <label className="flex items-center gap-2 py-2">
              <input
                type="checkbox"
                checked={loop}
                onChange={(e) => {
                  active.current?.abort();
                  setLoop(e.currentTarget.checked);
                  setNotice("");
                }}
              />{" "}
              Loop
            </label>
          </div>
          <p className="text-xs leading-relaxed">
            {answer
              ? "Hear up to 10 seconds of each take with a short pause between them. Pitch and timing edits only apply when played together."
              : "Preview and export up to 10 seconds. Replay after changing pitch, timing or loop. Original recordings stay unchanged."}
          </p>
          {changed && !saving && (
            <div className="flex flex-wrap items-center justify-between gap-x-2 border-t border-black/10">
              <span role="status" className="font-medium">
                Unsaved changes
              </span>
              <button
                type="button"
                onClick={revert}
                className="min-h-10 underline underline-offset-4"
              >
                Revert changes
              </button>
            </div>
          )}
          <div className="flex flex-wrap justify-between gap-2 pt-2 text-obsidian">
            <button
              className="min-h-10 rounded-xl bg-obsidian px-4 py-2 text-white disabled:opacity-60"
              disabled={saving}
              onClick={save}
            >
              {saving ? "Saving…" : "Save mix"}
            </button>
            <button
              className="py-2 underline underline-offset-4"
              disabled={preview === "loading"}
              onClick={() => audition(true)}
            >
              Export WAV
            </button>
          </div>
          {saveFailed && (
            <p role="alert">
              Mix not saved. Check the connection or reopen the project to load the latest mix.
            </p>
          )}
          {notice && <p role="status">{notice}</p>}
        </fieldset>
      )}
      {error && (
        <p role="alert" className="py-2">
          {error}
        </p>
      )}
    </div>
  );
}
