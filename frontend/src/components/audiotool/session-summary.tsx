"use client";

import { useEffect, useRef, useState } from "react";
import { X } from "lucide-react";

import { parseIntent } from "@/lib/ranking-api";
import type { ParsedIntent, SessionFingerprint } from "@/types/audiotool";

// Shows exactly what was read from the Audiotool document. Fields the
// document did not provide render as "not available"; the UI never claims
// to know more than Nexus reported.
//
// The intent input carries an LLM reading underneath:
// - Once the user pauses typing, the server proposes structured chips (tags,
//   roles, tempo, key).
// - Every chip is removable.
// - Only the chips the user leaves standing go back into the fingerprint and
//   influence ranking.
export function SessionSummary({
  fingerprint,
  intentText = fingerprint.text_intent,
  onIntentChange,
  parsedIntent,
  onParsedIntentChange,
  onEditInterpretation,
}: {
  fingerprint: SessionFingerprint;
  intentText?: string;
  onIntentChange: (intent: string) => void;
  parsedIntent?: ParsedIntent | null;
  onParsedIntentChange?: (parsed: ParsedIntent | null) => void;
  onEditInterpretation?: () => void;
}) {
  const [interpreting, setInterpreting] = useState(false);
  // Only the newest request may report:
  // - A slow reading of an older text must not overwrite the chips for what
  //   the user has typed since.
  // - Nothing may report after unmount.
  const requestSeq = useRef(0);
  const trimmed = intentText.trim();

  useEffect(() => {
    if (!onParsedIntentChange || trimmed.length < 4) return;
    const seq = ++requestSeq.current;
    const controller = new AbortController();
    let deadline: ReturnType<typeof setTimeout> | undefined;
    const timer = setTimeout(() => {
      setInterpreting(true);
      deadline = setTimeout(() => controller.abort(), 6000);
      parseIntent(trimmed, controller.signal)
        .then((parsed) => {
          if (seq === requestSeq.current) onParsedIntentChange(parsed);
        })
        .catch(() => {
          // Interpretation is an enhancement; raw text still ranks.
          if (seq === requestSeq.current) onParsedIntentChange(null);
        })
        .finally(() => {
          clearTimeout(deadline);
          if (seq === requestSeq.current) setInterpreting(false);
        });
    }, 800);
    return () => {
      clearTimeout(timer);
      clearTimeout(deadline);
      requestSeq.current += 1;
      controller.abort();
    };
  }, [trimmed, onParsedIntentChange]);

  function changeText(value: string) {
    if (value.trim() !== trimmed) {
      requestSeq.current += 1;
      setInterpreting(false);
      onParsedIntentChange?.(null);
    }
    onIntentChange(value);
  }

  function update(partial: Partial<ParsedIntent>) {
    if (!onParsedIntentChange || !parsedIntent) return;
    const next = { ...parsedIntent, ...partial };
    const empty =
      next.tags.length === 0 &&
      next.roles.length === 0 &&
      next.bpm === null &&
      next.key === null;
    onParsedIntentChange(empty ? null : next);
    onEditInterpretation?.();
  }

  return (
    <section
      aria-label="Session summary"
      className="rounded-xl border border-chalk bg-powder p-4 space-y-3"
    >
      <h2 className="text-sm font-medium text-gravel">
        What we read from your session
      </h2>
      <dl className="grid grid-cols-2 gap-x-4 gap-y-2 text-sm sm:grid-cols-3">
        <SummaryItem
          label="Tempo"
          value={
            fingerprint.bpm !== null
              ? `${Math.round(fingerprint.bpm * 10) / 10} BPM`
              : "not available"
          }
        />
        <SummaryItem
          label="Key"
          value={fingerprint.key ?? "not available"}
        />
        <SummaryItem
          label="Tracks"
          value={String(fingerprint.track_count)}
        />
        <SummaryItem
          label="Track types"
          value={
            fingerprint.active_track_types.length > 0
              ? fingerprint.active_track_types.join(", ")
              : "none yet"
          }
        />
      </dl>
      <label className="block text-sm text-gravel">
        <span className="mb-1 block">What are you going for? (optional)</span>
        <input
          type="text"
          maxLength={240}
          value={intentText}
          onChange={(event) => changeText(event.target.value)}
          placeholder="e.g. darker, more cinematic, but not too heavy…"
          className="w-full rounded-lg border border-chalk bg-surface px-3 py-2 text-obsidian placeholder:text-slate focus:border-gravel focus:outline-none"
        />
      </label>
      {onParsedIntentChange && interpreting && (
        <p className="text-xs text-slate" aria-live="polite">
          Reading your intent…
        </p>
      )}
      {onParsedIntentChange && !interpreting && parsedIntent && (
        <div
          className="flex flex-wrap items-center gap-1.5"
          aria-label="How your intent was read"
        >
          <span className="text-xs text-slate">How I read that:</span>
          {parsedIntent.tags.map((tag) => (
            <IntentChip
              key={`tag-${tag}`}
              label={tag}
              onRemove={() =>
                update({ tags: parsedIntent.tags.filter((t) => t !== tag) })
              }
            />
          ))}
          {parsedIntent.roles.map((role) => (
            <IntentChip
              key={`role-${role}`}
              label={`needs ${role}`}
              onRemove={() =>
                update({ roles: parsedIntent.roles.filter((r) => r !== role) })
              }
            />
          ))}
          {parsedIntent.bpm !== null && (
            <IntentChip
              label={`~${Math.round(parsedIntent.bpm)} BPM`}
              onRemove={() => update({ bpm: null })}
            />
          )}
          {parsedIntent.key !== null && (
            <IntentChip
              label={parsedIntent.key}
              onRemove={() => update({ key: null })}
            />
          )}
        </div>
      )}
    </section>
  );
}

function IntentChip({
  label,
  onRemove,
}: {
  label: string;
  onRemove: () => void;
}) {
  return (
    <span className="inline-flex items-center gap-1 rounded-full border border-chalk bg-surface px-2.5 py-0.5 text-xs text-gravel">
      {label}
      <button
        type="button"
        aria-label={`Remove ${label}`}
        onClick={onRemove}
        className="text-slate hover:text-obsidian"
      >
        <X className="h-3 w-3" />
      </button>
    </span>
  );
}

function SummaryItem({ label, value }: { label: string; value: string }) {
  return (
    <div>
      <dt className="text-slate">{label}</dt>
      <dd className="text-obsidian">{value}</dd>
    </div>
  );
}
