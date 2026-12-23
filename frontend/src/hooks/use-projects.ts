"use client";

import { useState, useEffect, useCallback } from "react";
import { apiFetch } from "@/lib/api";
import { isAnalysisRunning } from "@/lib/analysis-status";
import { useAuth } from "./use-auth";
import { useAnalysisRefresh } from "./use-fragments";
import type { Project, ProjectDetail } from "@/types";

type ProjectList = { projects: Project[]; analysis_pending?: boolean; model_first?: boolean };

function useProjectData<T>(path: string, failure: string) {
  const { user } = useAuth();
  const scope = JSON.stringify([user?.uid, path]);
  const [loaded, setLoaded] = useState<{ scope: string; data: T | null; error: string | null }>();
  const [tick, setTick] = useState(0);
  const refresh = useCallback(() => setTick(t => t + 1), []);
  const current = loaded?.scope === scope ? loaded : undefined;

  useEffect(() => {
    if (!user) return;
    let cancelled = false;
    apiFetch<T>(path).then(data => {
      if (!cancelled) setLoaded({ scope, data, error: null });
    }).catch((cause: unknown) => {
      if (cancelled) return;
      if (path !== "/projects" && cause instanceof Error && cause.message.startsWith("API 404")) {
        setLoaded({ scope, data: null, error: null });
        return;
      }
      setLoaded(previous => ({
        scope, data: previous?.scope === scope ? previous.data : null, error: failure,
      }));
    });
    return () => { cancelled = true; };
  }, [scope, user, tick, path, failure]);

  return { data: current?.data, loading: !current, error: current?.error ?? null, refresh };
}

export function useProjects() {
  const { data, ...state } = useProjectData<ProjectList>("/projects", "Could not load your projects.");
  const pending = !!data?.analysis_pending;
  useAnalysisRefresh(pending, state.refresh);
  return { projects: data?.projects ?? [], modelFirst: !!data?.model_first, pending, ...state };
}

export function useProjectDetail(id: string) {
  const { data, ...state } = useProjectData<ProjectDetail>(
    `/projects/${encodeURIComponent(id)}`, "Could not load this project.",
  );
  useAnalysisRefresh(!!data?.fragments.some(isAnalysisRunning), state.refresh);
  return { project: data ?? null, ...state };
}
