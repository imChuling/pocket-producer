"use client";

import { useEffect, useState } from "react";
import { noteAudioWarmup } from "@/lib/model-warmup";
import { usePathname } from "next/navigation";

// The backend scales to zero between visitors (a deployment-cost choice), so
// the first visit after a quiet period waits while the container starts and
// loads the audio model. This banner says so and polls /ready until the
// backend answers that it is up, then disappears.

type Phase = "checking" | "starting" | "loading" | "ready" | "failed" | "slow";

const POLL_MS = 5_000;
const PROBE_TIMEOUT_MS = 18_000;
const GIVE_UP_MS = 4 * 60_000;
const SHOW_AFTER_MS = 2_500;

const COPY: Record<Exclude<Phase, "ready" | "checking">, string> = {
  starting:
    "Pocket Producer is starting after a quiet period. This can take a minute.",
  loading:
    "Still loading the audio model. You can record, browse your library or use Rules now.",
  failed:
    "The audio model couldn’t start. Rules is available. You can retry audio analysis.",
  slow:
    "The backend is taking longer than usual to start. Please reload the page in a minute.",
};

async function probe(signal: AbortSignal): Promise<Phase> {
  try {
    const response = await fetch("/ready", { cache: "no-store", signal });
    if (response.status >= 500 && response.status !== 503) return "starting";
    const data = (await response.json()) as { mongo?: string; clap?: string };
    if (data.mongo !== "ok") return "starting";
    if (data.clap === "failed") return "failed";
    if (data.clap === "loading") return "loading";
    return "ready";
  } catch {
    return "starting";
  }
}

// Pages that never call the backend on load. Probing /ready from them would
// start an instance (billed for at least 15 minutes) for every visitor and
// crawler.
export function isPublicPath(pathname: string | null): boolean {
  return pathname === "/" || pathname === "/privacy";
}

export function BackendStatus() {
  const [phase, setPhase] = useState<Phase>("checking");
  const quiet = isPublicPath(usePathname());

  useEffect(() => {
    if (quiet) return;
    let cancelled = false;
    let active: AbortController | null = null;
    const started = Date.now();
    let timer: ReturnType<typeof setTimeout> | null = null;

    // Show the banner only after SHOW_AFTER_MS without an answer. A warm
    // backend replies in well under a second and needs no notice.
    const reveal = setTimeout(() => {
      setPhase((current) => (current === "checking" ? "starting" : current));
    }, SHOW_AFTER_MS);

    const tick = async () => {
      if (cancelled) return;
      if (typeof document !== "undefined" && document.visibilityState === "hidden") {
        timer = setTimeout(tick, POLL_MS);
        return;
      }
      const controller = new AbortController();
      active = controller;
      const deadline = setTimeout(() => controller.abort(), PROBE_TIMEOUT_MS);
      const next = await probe(controller.signal);
      clearTimeout(deadline);
      if (cancelled) return;
      if (next !== "starting") noteAudioWarmup(next === "loading");
      if (next === "ready") {
        setPhase("ready");
        return;
      }
      setPhase(Date.now() - started > GIVE_UP_MS && next !== "failed" ? "slow" : next);
      if (Date.now() - started <= GIVE_UP_MS) timer = setTimeout(tick, POLL_MS);
    };
    void tick();

    return () => {
      cancelled = true;
      active?.abort();
      noteAudioWarmup(false);
      clearTimeout(reveal);
      if (timer) clearTimeout(timer);
    };
  }, [quiet]);

  if (quiet || phase === "ready" || phase === "checking") return null;

  return (
    <div
      role="status"
      className="mx-auto mt-3 w-full max-w-3xl rounded-xl border border-amber-200 bg-amber-50 px-4 py-2.5 text-center text-xs text-amber-900"
    >
      {COPY[phase]}
    </div>
  );
}
