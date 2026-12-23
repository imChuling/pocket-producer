"use client";

import { useState } from "react";
import type { Fragment, PairMix } from "@/types";
import { PairPlayer } from "./fragment-card/pair-player";

// A project may contain lyrics and many takes. Listening never changes membership.
export function ProjectMix({
  id,
  recordings,
  saved,
}: {
  id: string;
  recordings: Fragment[];
  saved?: PairMix;
}) {
  const [mix, setMix] = useState(saved);
  const [locked, setLocked] = useState(false);
  const [selected, setSelected] = useState([saved?.left, saved?.right]);
  const a = recordings.find((r) => r._id === selected[0]) ?? recordings[0];
  const b =
    recordings.find((r) => r._id === selected[1] && r !== a) ?? recordings.find((r) => r !== a);
  if (!a || !b) return null;
  const name = (r: Fragment) => r.title || "Recording " + (recordings.indexOf(r) + 1);
  const active = [a, b];
  return (
    <section aria-label="Saved pair" className="min-w-0 rounded-2xl bg-black/[0.035] p-5 space-y-3">
      <h2 className="text-base font-medium">Listen together</h2>
      <p className="text-sm text-gravel">
        Try both parts at once or let the second phrase answer the first.
      </p>
      {recordings.length > 2 && (
        <>
          {active.map((rec, i) => (
            <label key={i} className="block text-xs text-gravel">
              {i === 0 ? "First recording" : "Second recording"}
              <select
                value={rec._id}
                disabled={locked}
                className="mt-1 min-h-10 block w-full rounded-lg border border-black/15 bg-white px-2 text-sm text-obsidian"
                onChange={(event) =>
                  setSelected(i === 0 ? [event.target.value, b._id] : [a._id, event.target.value])
                }
              >
                {recordings
                  .filter((r) => r !== active[1 - i])
                  .map((r) => (
                    <option key={r._id} value={r._id}>
                      {name(r)}
                    </option>
                  ))}
              </select>
            </label>
          ))}
          <p className="text-xs text-gravel">
            Save one mix per project. All fragments stay in the project.
          </p>
        </>
      )}
      <PairPlayer
        key={a._id + ":" + b._id}
        left={a._id}
        right={b._id}
        labels={[name(a), name(b)]}
        projectId={id}
        saved={mix}
        onSaved={setMix}
        onLocked={setLocked}
      />
    </section>
  );
}
