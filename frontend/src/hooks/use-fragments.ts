"use client";

import { useState, useEffect, useCallback, useRef } from "react";
import { apiFetch } from "@/lib/api";
import { shouldPoll } from "@/lib/idle";
import { useAuth } from "./use-auth";
import type { Fragment } from "@/types";
import { isAnalysisRunning } from "@/lib/analysis-status";

const POLL_INTERVAL = 10_000;
// The largest page the fragment list endpoint serves.
const PAGE_SIZE = 200;
const EMPTY_FRAGMENTS: Fragment[] = [];

type FragmentPage = { fragments: Fragment[]; next_cursor?: string | null };

export function useFragments(before: string | null = null) {
  const { user } = useAuth();
  const [loaded, setLoaded] = useState<{
    scope: string;
    page: FragmentPage;
    error?: string;
  } | null>(null);
  const latestRequest = useRef<symbol | null>(null);
  const scope = JSON.stringify([user?.uid, before]);
  const current = loaded?.scope === scope ? loaded : null;
  const fragments = current?.page.fragments ?? EMPTY_FRAGMENTS;
  const timerRef = useRef<ReturnType<typeof setInterval> | null>(null);

  const refresh = useCallback(async () => {
    if (!user) return;
    const request = Symbol();
    latestRequest.current = request;
    const query = new URLSearchParams({ limit: String(PAGE_SIZE) });
    if (before) query.set("before", before);
    try {
      const page = await apiFetch<FragmentPage>(`/fragments?${query}`);
      if (request === latestRequest.current) setLoaded({ scope, page });
    } catch {
      if (request === latestRequest.current) {
        setLoaded((previous) => ({
          scope,
          page: previous?.scope === scope ? previous.page : { fragments: [] },
          error: "Could not load your fragments.",
        }));
      }
    }
  }, [user, before, scope]);

  useEffect(() => {
    const id = window.setTimeout(() => {
      void refresh();
    }, 0);
    return () => {
      window.clearTimeout(id);
      latestRequest.current = null;
    };
  }, [refresh]);

  // Poll while any fragment is still being analyzed.
  useEffect(() => {
    const hasProcessing = fragments.some(isAnalysisRunning);

    if (hasProcessing) {
      if (!timerRef.current) {
        timerRef.current = setInterval(() => {
          // A hidden or idle tab skips the request. The first tick after the
          // user is back fetches the fresh list.
          if (!shouldPoll()) return;
          void refresh();
        }, POLL_INTERVAL);
      }
    } else if (timerRef.current) {
      clearInterval(timerRef.current);
      timerRef.current = null;
    }

    return () => {
      if (timerRef.current) {
        clearInterval(timerRef.current);
        timerRef.current = null;
      }
    };
  }, [fragments, refresh]);

  return { fragments, loading: !current, refresh, nextCursor: current?.page.next_cursor, error: current?.error };
}
