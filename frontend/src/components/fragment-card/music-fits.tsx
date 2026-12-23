"use client";

import Link from "next/link";
import { useState } from "react";
import { apiFetch, apiPost } from "@/lib/api";
import {
  personalize,
  resetChoices,
  saveChoice,
  setLearning,
  useProfile,
} from "@/lib/fit-preferences";
import { PairPlayer } from "./pair-player";
import type { Fragment, PairEdit } from "@/types";

type Arrangement = "suggested" | "original";
type Fit = {
  instrument?: "piano" | "guitar";
  original?: { edit: PairEdit; taste?: number[] };
  id: string;
  title: string;
  role: "voice" | "backing" | null;
  complement: boolean;
  can_pair: boolean;
  edit?: PairEdit;
  rhythm?: number;
  harmony?: number;
  fusion?: number;
  part_match?: number;
  taste?: number[];
  sketch_basis?: "pulse" | "pulse_pitch";
};
type Results = {
  fits: Fit[];
  reason?: string;
  search?: "across" | "compare" | "harmony";
  can_harmonize?: boolean;
  can_compare?: boolean;
};

export function MusicFits({ fragment, onUpdated }: { fragment: Fragment; onUpdated?: () => void }) {
  const [results, setResults] = useState<Results>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [project, setProject] = useState("");
  const [target, setTarget] = useState("any");
  const path = `/fragments/${fragment._id}/fits`;

  const [heard, setHeard] = useState<string[]>([]);
  const [clear, setClear] = useState(false);
  const owner = results && fragment.sketch_enabled ? fragment.user_id : "";
  const profile = useProfile(owner);
  const [count, setCount] = useState(3);
  const harmony = results?.search === "harmony";
  const comparing = results?.search === "compare";
  const [mode, setMode] = useState<Arrangement>("original");
  const versions = harmony && results?.fits.every((f) => f.original);
  const selected = (results?.fits ?? []).map((fit) =>
    versions && mode === "original" ? { ...fit, ...fit.original } : fit,
  );
  // Only an overall offset is auditioned. The server rechecks the unmodified proposal.
  const listening = selected.map((fit) =>
    !fit.edit?.drift_ms?.some(Boolean)
      ? fit
      : {
          ...fit,
          edit: { ...fit.edit, drift_ms: [0, 0, 0, 0, 0] },
          taste: fit.taste?.map((x, i) => (i === 28 ? 0 : x)),
        },
  );
  const { shown, hidden, choice } = personalize(profile, fragment._id, listening);
  function local(action: () => void) {
    setClear(false);
    try {
      action();
      setError("");
    } catch {
      setError(
        "This browser couldn't save your choices. You can still listen and create a project.",
      );
    }
  }

  async function find(wide: boolean | "compare" | "harmony" = false) {
    window.dispatchEvent(new Event("pp:stop-auditions"));
    setClear(false);
    setError("");
    if (results && !wide) {
      setResults(undefined);
      return;
    }
    setBusy(true);
    try {
      const params = new URLSearchParams();
      if (target !== "any") params.set("target", target);
      if (typeof wide === "string") params.set("search", wide);
      if (fragment.sketch_enabled && !wide) params.set("search", "across");
      const next = await apiFetch<Results>(params.size ? path + "?" + params : path);
      // Change the audition only after the replacement list arrives.
      setCount(3);
      setHeard([]);
      setMode("original");
      setResults(next);
    } catch {
      setError("Couldn't check these recordings. Try again.");
    } finally {
      setBusy(false);
    }
  }

  async function pair(id: string, edit?: Fit["edit"]) {
    window.dispatchEvent(new Event("pp:stop-auditions"));
    setBusy(true);
    setError("");
    try {
      const result = await apiPost<{ project_id: string }>(path + "/project", {
        partner_id: id,
        ...(edit ? { edit } : {}),
        ...(edit?.drift_ms?.some(Boolean) ? { follow_drift: false } : {}),
        ...(results?.search ? { search: results.search } : {}),
        ...(target === "any" ? {} : { target }),
      });
      setProject(result.project_id);
      onUpdated?.();
    } catch {
      setResults(undefined);
      setError("Check Projects, then refresh the matches before trying again.");
    } finally {
      setBusy(false);
    }
  }

  const action =
    "inline-flex min-h-10 items-center py-2 text-obsidian underline underline-offset-4 disabled:opacity-60";
  return (
    <section
      aria-busy={busy}
      className="rounded-xl bg-black/[0.035] px-3 py-1 text-sm leading-relaxed text-gravel"
    >
      <div className="flex flex-wrap items-center justify-between gap-x-3">
        <button className={action} aria-expanded={!!results} disabled={busy} onClick={() => find()}>
          {busy ? "Working…" : results ? "Hide suggestions" : "Find what fits"}
        </button>
        <select
          className="min-h-10 max-w-full rounded-lg border border-black/15 px-2 text-sm text-obsidian"
          aria-label="Find a part"
          value={target}
          disabled={busy}
          onChange={(event) => {
            setTarget(event.target.value);
            setResults(undefined);
            setError("");
          }}
        >
          <option value="any">All parts</option>
          <option value="voice">Vocals only</option>
          <option value="backing">Backing only</option>
        </select>
      </div>
      {error && (
        <p role="alert" className="py-2">
          {error}
        </p>
      )}
      {project && (
        <Link className={action} href={`/projects/${project}`}>
          Open project
        </Link>
      )}
      {owner && (
        <div className="border-t border-black/10 py-2">
          <label className="flex items-center gap-2">
            <input
              type="checkbox"
              className="accent-obsidian"
              checked={profile.enabled}
              onChange={(e) => local(() => setLearning(owner, e.target.checked))}
            />
            Remember my choices on this device
          </label>
          {profile.enabled && (
            <p className="text-xs">
              Only votes affect order. This browser keeps up to 128 choices.
            </p>
          )}
          {(profile.enabled || profile.votes.length > 0) && (
            <div className="flex flex-wrap items-center gap-x-3">
              <span>
                {profile.votes.length} {profile.votes.length === 1 ? "choice" : "choices"} ·{" "}
                {profile.enabled ? "On" : "Paused"}
              </span>
              {profile.votes.length > 0 &&
                (clear ? (
                  <>
                    <button className={action} onClick={() => local(() => resetChoices(owner))}>
                      Erase all and turn off
                    </button>
                    <button className={action} onClick={() => setClear(false)}>
                      Cancel
                    </button>
                  </>
                ) : (
                  <button className={action} onClick={() => setClear(true)}>
                    Clear choices
                  </button>
                ))}
            </div>
          )}
        </div>
      )}
      {results &&
        (results.fits.length ? (
          <>
            <p className="border-t border-black/10 py-2 text-xs leading-relaxed">
              {comparing
                ? "Listening only. These parts fall outside the shortlist."
                : harmony
                  ? "Compare by ear. An entrance can move without stretching the phrase. Listen for 1.5 seconds before saving a version."
                  : "Preview up to 10 seconds together. The recordings stay unchanged."}
            </p>
            {versions && (
              <label className="flex items-center justify-between gap-2 pb-3">
                Arrangement
                <select
                  aria-label="Arrangement"
                  disabled={busy}
                  className="min-h-10 rounded-lg border border-black/15 px-2"
                  value={mode}
                  onChange={(event) => {
                    window.dispatchEvent(new Event("pp:stop-auditions"));
                    setHeard([]);
                    setMode(event.currentTarget.value as Arrangement);
                  }}
                >
                  <option value="original">Original</option>
                  <option value="suggested">Suggested</option>
                </select>
              </label>
            )}
            {!shown.length && <p role="status">You skipped these pairings.</p>}
            {shown.slice(0, count).map((fit) => {
              const played = heard.includes(fit.id);
              const edit = fit.edit;
              return (
                <div
                  key={[results.search, fit.id, mode].join(":")}
                  className="border-t border-black/10 py-3"
                >
                  <p className="break-words font-medium text-obsidian">{fit.title}</p>
                  {edit && (
                    <p className="text-xs">
                      {edit.semitones
                        ? (edit.semitones > 0 ? "+" : "") + edit.semitones + " st"
                        : "Original pitch"}
                      {" · "}
                      {edit.offset_ms
                        ? Math.abs(edit.offset_ms) +
                          " ms " +
                          (edit.offset_ms > 0 ? "later" : "earlier")
                        : "Start together"}
                    </p>
                  )}
                  <div className="flex flex-wrap items-center gap-x-4">
                    <PairPlayer
                      left={fragment._id}
                      right={fit.id}
                      edit={edit}
                      versioned={!!versions}
                      onHeard={() =>
                        setHeard((prev) => (prev.includes(fit.id) ? prev : [...prev, fit.id]))
                      }
                    />
                    {!comparing &&
                      (!edit || played) &&
                      !project &&
                      !fragment.project_id &&
                      fit.can_pair && (
                        <button
                          className="rounded-lg bg-obsidian px-3 py-2 text-white"
                          disabled={busy}
                          onClick={() => pair(fit.id, selected.find((f) => f.id === fit.id)?.edit)}
                        >
                          Create project
                        </button>
                      )}
                  </div>
                  {profile.enabled && fit.taste && (
                    <div className="flex flex-wrap items-center gap-x-4">
                      {choice(fit) === "yes" ? (
                        <button
                          className={action}
                          onClick={() => local(() => saveChoice(owner, fragment._id, fit, "undo"))}
                        >
                          Undo choice
                        </button>
                      ) : (
                        played && (
                          <>
                            <button
                              className={action}
                              onClick={() =>
                                local(() => saveChoice(owner, fragment._id, fit, "yes"))
                              }
                            >
                              Works for me
                            </button>
                            <button
                              className={action}
                              onClick={() =>
                                local(() => saveChoice(owner, fragment._id, fit, "no"))
                              }
                            >
                              Not a fit
                            </button>
                          </>
                        )
                      )}
                    </div>
                  )}
                  <details className="text-xs leading-relaxed">
                    <summary className="cursor-pointer py-2">Why this part?</summary>
                    {edit
                      ? "The comparison uses held notes and changes in harmony. Listen for clashes and check where the phrase begins."
                      : fit.sketch_basis === "pulse"
                        ? "The recordings were compared by recurring accents. Pitch was left out."
                        : "The comparison uses note attacks and pitch patterns. Listen to how the parts enter and leave space for one another."}
                  </details>
                </div>
              );
            })}
            {shown.length > count && (
              <button className={action} onClick={() => setCount(count + 3)}>
                Show more
              </button>
            )}
            {hidden.map((fit) => (
              <div key={fit.id} className="flex flex-wrap gap-2 items-center">
                <span className="break-all">Skipped · {fit.title}</span>
                <button
                  className={action}
                  onClick={() => local(() => saveChoice(owner, fragment._id, fit, "undo"))}
                >
                  Undo rejection
                </button>
              </div>
            ))}
          </>
        ) : (
          <p role="status" className="pb-2">
            {results.reason === "missing_audio"
              ? "Check again after audio analysis finishes."
              : results.reason === "missing_model" || results.reason === "sketch_unavailable"
                ? "Matching is unavailable. Your library is still here."
                : "No clear fit yet. Keep recording or try another part."}
          </p>
        ))}
      <div className="flex flex-wrap gap-x-4">
        {results?.can_harmonize && (
          <button className={action} disabled={busy} onClick={() => find("harmony")}>
            Try harmony and timing
          </button>
        )}
        {results?.can_compare && (
          <button className={action} disabled={busy} onClick={() => find("compare")}>
            Compare more recordings
          </button>
        )}
        {results?.search === "across" && !results.fits.length && !results.can_compare && (
          <button className={action} disabled={busy} onClick={() => find(true)}>
            Explore other parts
          </button>
        )}
      </div>
    </section>
  );
}
