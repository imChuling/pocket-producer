"use client";

import { useState, useEffect, useCallback } from "react";
import { apiFetch } from "@/lib/api";
import { useAuth } from "./use-auth";
import type { Project, ProjectDetail } from "@/types";

export function useProjects() {
  const { user } = useAuth();
  const [projects, setProjects] = useState<Project[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [tick, setTick] = useState(0);

  const refresh = useCallback(() => setTick((t) => t + 1), []);

  useEffect(() => {
    if (!user) return;
    apiFetch<{ projects: Project[] }>("/projects")
      .then((data) => {
        setProjects(data.projects);
        setError(null);
      })
      .catch(() => setError("Could not load your projects."))
      .finally(() => setLoading(false));
  }, [user, tick]);

  return { projects, loading, error, refresh };
}

export function useProjectDetail(id: string) {
  const { user } = useAuth();
  const [project, setProject] = useState<ProjectDetail | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [tick, setTick] = useState(0);

  const refresh = useCallback(() => setTick((t) => t + 1), []);

  useEffect(() => {
    if (!user) return;
    apiFetch<ProjectDetail>(`/projects/${id}`)
      .then((data) => {
        setProject(data);
        setError(null);
      })
      .catch((cause: unknown) => {
        // A missing project is reported as such by the page, not as a failed load.
        const message = cause instanceof Error ? cause.message : "";
        if (!message.startsWith("API 404")) setError("Could not load this project.");
      })
      .finally(() => setLoading(false));
  }, [user, id, tick]);

  return { project, loading, error, refresh };
}
