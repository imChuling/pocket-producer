"use client";

import { useState, useEffect, useCallback, useRef } from "react";
import { apiFetch } from "@/lib/api";
import { onActive, shouldPoll } from "@/lib/idle";
import { useAuth } from "./use-auth";
import type { Fragment } from "@/types";
import { isAnalysisRunning } from "@/lib/analysis-status";

const POLL_INTERVAL = 10_000;
// The largest page the fragment list endpoint serves.
const PAGE_SIZE = 200;
const EMPTY_FRAGMENTS: Fragment[] = [];

export type LibrarySource = { key: "project_id" | "fragment_id"; id: string };
type FragmentPage = {
  fragments: Fragment[];
  next_cursor?: string | null;
  project_id?: string;
  fragment_id?: string;
  source_title?: string;
};

export function useFragments(before: string | null = null, source?: LibrarySource) {
  const sourceKey = source?.key;
  const sourceId = source?.id;
  const { user } = useAuth();
  const [loaded, setLoaded] = useState<{
    scope: string;
    page: FragmentPage;
    error?: string;
  } | null>(null);
  const activeScope = useRef<string | null>(null);
  const latestRequest = useRef<symbol | null>(null);
  const scope = JSON.stringify([user?.uid, before, sourceKey, sourceId]);
  const current = loaded?.scope === scope ? loaded : null;
  const fragments = current?.page.fragments ?? EMPTY_FRAGMENTS;
  const refresh = useCallback(async () => {
    if (!user || activeScope.current !== scope) return;
    const request = Symbol();
    latestRequest.current = request;
    const query = new URLSearchParams({ limit: String(PAGE_SIZE) });
    if (sourceKey) query.set(sourceKey, sourceId ?? "");
    if (before) query.set("before", before);
    try {
      const page = await apiFetch<FragmentPage>(`/fragments?${query}`);
      if (sourceKey && page[sourceKey] !== sourceId) throw new Error("Source mismatch");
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
  }, [user, before, scope, sourceKey, sourceId]);

  useEffect(() => {
    activeScope.current = scope;
    const id = window.setTimeout(() => {
      void refresh();
    }, 0);
    return () => {
      window.clearTimeout(id);
      activeScope.current = null;
      latestRequest.current = null;
    };
  }, [refresh, scope]);

  useAnalysisRefresh(fragments.some(isAnalysisRunning), refresh);

  return {
    fragments, loading: !current, refresh, nextCursor: current?.page.next_cursor,
    error: current?.error, sourceTitle: current?.page.source_title,
  };
}

// A dormant tab should neither hold the API awake nor take another full
// polling interval to catch up when the musician returns.
export function useAnalysisRefresh(active: boolean, refresh: () => void) {
  useEffect(() => {
    if (!active) return;
    // Returning after a long absence can fire both visibility and activity.
    let lastRefresh = -Infinity;
    const tick = () => {
      if (!shouldPoll() || Date.now() - lastRefresh < 500) return;
      lastRefresh = Date.now();
      refresh();
    };
    const timer = window.setInterval(tick, POLL_INTERVAL);
    const unsubscribe = onActive(tick);
    document.addEventListener("visibilitychange", tick);
    return () => {
      window.clearInterval(timer);
      unsubscribe();
      document.removeEventListener("visibilitychange", tick);
    };
  }, [active, refresh]);
}
