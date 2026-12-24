"use client";

import { use, useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { ArrowLeft, Check, SkipForward } from "lucide-react";
import { useAuth } from "@/hooks/use-auth";
import { useProjectDetail } from "@/hooks/use-projects";
import { apiFetch, apiPost } from "@/lib/api";
import { RescueScore } from "@/components/rescue-score";
import { ProjectIntelligence } from "@/components/project-intelligence";
import { GuidedTour } from "@/components/guided-tour";
import { ProjectMix } from "@/components/project-mix";
import { FragmentCard } from "@/components/fragment-card";
import type { NextAction, ProjectDetail } from "@/types";

function NextActionCard({
  projectId,
  action,
  onUpdate,
}: {
  projectId: string;
  action: NextAction;
  onUpdate: () => void;
}) {
  const [busy, setBusy] = useState<"done" | "skip" | null>(null);
  const [current, setCurrent] = useState(action);

  async function handleDone() {
    setBusy("done");
    try {
      const res = await apiPost<{ new_action: NextAction | null }>(
        `/projects/${projectId}/complete-action`,
        { note: "" },
      );
      const next = res.new_action ?? null;
      setCurrent(next ?? { action: "All caught up!", estimated_time: "" });
      onUpdate();
    } catch {
      // No error is shown; the current action stays in place.
    } finally {
      setBusy(null);
    }
  }

  async function handleSkip() {
    setBusy("skip");
    try {
      const res = await apiPost<{ new_action: NextAction | null }>(
        `/projects/${projectId}/skip-action`,
        {},
      );
      const next = res.new_action ?? { action: "All caught up!", estimated_time: "" };
      setCurrent(next);
      onUpdate();
    } catch {
      // No error is shown; the current action stays in place.
    } finally {
      setBusy(null);
    }
  }

  return (
    <div
      className="backdrop-blur-sm rounded-[24px] p-5 space-y-3 shadow-hairline gradient-border animate-card-enter"
      style={{
        animationDelay: "160ms",
        background: "linear-gradient(135deg, rgba(255,255,255,0.7), rgba(226,193,97,0.04))",
      }}
    >
      <span className="font-mono text-[11px] font-medium uppercase tracking-[0.2em] text-slate">
        Next Action
      </span>
      <p className="text-xs text-gravel/80 italic">{current.action}</p>
      {current.estimated_time && <p className="text-xs text-gravel">~{current.estimated_time}</p>}
      <div className="flex gap-2 pt-1">
        <button
          onClick={handleDone}
          disabled={!!busy}
          className="flex items-center gap-1.5 px-3.5 py-1.5 rounded-full bg-obsidian text-white text-[11px] font-medium tracking-wide hover:bg-obsidian/85 transition-colors disabled:opacity-40"
        >
          <Check size={12} />
          {busy === "done" ? "Saving..." : "Done"}
        </button>
        <button
          onClick={handleSkip}
          disabled={!!busy}
          className="flex items-center gap-1.5 px-3.5 py-1.5 rounded-full border border-chalk text-gravel text-[11px] font-medium tracking-wide hover:border-slate/40 transition-colors disabled:opacity-40"
        >
          <SkipForward size={12} />
          {busy === "skip" ? "Generating..." : "Skip"}
        </button>
      </div>
    </div>
  );
}

export default function ProjectDetailPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const { user, loading: authLoading } = useAuth();
  const router = useRouter();
  const { project, loading, error, refresh } = useProjectDetail(id);
  const [removing, setRemoving] = useState(false);
  const [removalError, setRemovalError] = useState<string | null>(null);

  async function removeFragment(fid: string) {
    setRemoving(true);
    setRemovalError(null);
    try {
      // The player may have saved a different mix since the page loaded.
      const latest = await apiFetch<ProjectDetail & { removal_token: string }>(`/projects/${id}`);
      const item = latest.fragments.find((f) => f._id === fid);
      if (!item || !latest.removal_token) throw new Error("Project changed");
      const dissolves = latest.fragment_ids.length <= 2;
      const usesMix = latest.mix && (dissolves || [latest.mix.left, latest.mix.right].includes(fid));
      const message = [
        `Remove “${item.title || "this fragment"}” from “${latest.title}”?`,
        dissolves && "This will dissolve the project and remove its action history.",
        usesMix && "The saved mix will be lost.",
        "All fragments and their notes will stay in your Library.",
        !dissolves && "You cannot add this fragment back to this project in the app.",
      ].filter(Boolean).join("\n");
      if (!window.confirm(message)) return;
      const result = await apiPost<{ dissolved: boolean }>(`/projects/${id}/remove-fragment`, {
        fragment_id: fid, removal_token: latest.removal_token,
      });
      if (result.dissolved) router.replace("/projects");
      else refresh();
    } catch {
      setRemovalError("Could not confirm removal. Check the latest project before trying again.");
      refresh();
    } finally {
      setRemoving(false);
    }
  }

  useEffect(() => {
    if (!authLoading && !user) router.replace("/login");
  }, [authLoading, user, router]);

  if (authLoading || !user) return null;

  if (loading) {
    return <div className="py-8 text-sm text-slate">Loading...</div>;
  }

  if (!project) {
    return (
      <div role={error ? "alert" : undefined} className="py-8 text-sm text-gravel">
        {error ?? "Project not found."}{" "}
        {error && (
          <button className="underline" onClick={refresh}>
            Retry
          </button>
        )}{" "}
        <Link className="underline" href="/projects">
          All projects
        </Link>
      </div>
    );
  }

  const pair = project.connection_types?.includes("audiotool_session")
    ? []
    : project.fragments.filter(
        (f) => f.type === "audio" && f.audio_url && (!f.status || f.status === "ready"),
      );
  return (
    <div className="relative min-h-[calc(100vh-56px)]">
      {/* Ambient background */}
      <div className="ambient-mesh" />

      <div className="relative z-10 max-w-[1100px] mx-auto px-6 py-10 space-y-6 animate-page-enter">
        {/* Back + Title */}
        <div className="relative">
          <div className="flex items-center gap-3">
            <button
              onClick={() => router.back()}
              className="p-2 -ml-2 rounded-full hover:bg-powder cursor-pointer transition-colors btn-press"
              aria-label="Back"
            >
              <ArrowLeft size={18} className="text-gravel" />
            </button>
            <h1 className="font-heading text-2xl font-light text-obsidian flex-1 tracking-tight">
              {project.title}
            </h1>
          </div>
        </div>

        <nav
          aria-label="Project actions"
          className="flex flex-wrap items-center gap-4 text-sm text-gravel"
        >
          <Link href="/capture#library" className="hover:underline">
            Library
          </Link>
          <Link href="/projects" className="hover:underline">
            All projects
          </Link>
          {project.audiotool_project_id && (
            <Link
              href={`/audiotool?session=${encodeURIComponent(project.audiotool_project_id)}`}
              className="underline underline-offset-4"
            >
              Resume linked session
            </Link>
          )}
          {project.fragments.some((f) => f.type === "audio" && f.audio_url) && (
            <Link
              href={`/audiotool?project_id=${project._id}`}
              className={
                pair.length >= 2
                  ? "ml-auto underline underline-offset-4"
                  : "ml-auto rounded-xl bg-obsidian px-4 py-2 text-white hover:bg-gravel"
              }
            >
              Try project audio in Audiotool
            </Link>
          )}
        </nav>
        {error && (
          <p role="alert">
            {error}{" "}
            <button className="underline" onClick={refresh}>
              Retry
            </button>
          </p>
        )}

        {/* Two-column layout */}
        <div className="flex flex-col lg:flex-row gap-6">
          {/* Left: Score + Next Action (sticky) */}
          <div className="lg:w-[340px] flex-shrink-0">
            <div className="space-y-5">
              {pair.length >= 2 && (
                <ProjectMix
                  key={project._id + ":" + pair.map((take) => take._id).join(",")}
                  id={project._id}
                  recordings={pair}
                  saved={project.mix}
                />
              )}
              {(project.connection_reasons ?? []).length > 0 && (
                <div
                  data-tour="connections"
                  className="backdrop-blur-sm rounded-[24px] p-5 space-y-3 shadow-hairline animate-card-enter"
                  style={{
                    animationDelay: "120ms",
                    background:
                      "linear-gradient(135deg, rgba(255,255,255,0.7), rgba(160,181,235,0.06))",
                  }}
                >
                  <span className="font-mono text-[11px] font-medium uppercase tracking-[0.2em] text-slate">
                    Why these connect
                  </span>
                  <div className="space-y-2">
                    {project.connection_reasons!.map((r: string, i: number) => (
                      <p key={i} className="text-xs text-gravel/80 italic">
                        {r}
                      </p>
                    ))}
                  </div>
                </div>
              )}

              {project.next_action && (
                <div data-tour="next-action">
                  <NextActionCard
                    projectId={project._id}
                    action={project.next_action}
                    onUpdate={refresh}
                  />
                </div>
              )}

              <details className="text-sm text-gravel">
                <summary className="cursor-pointer py-2">Project details</summary>
                <div data-tour="intelligence">
                  <ProjectIntelligence fragments={project.fragments} />
                </div>
                {project.score_breakdown && (
                  <div data-tour="rescue-score">
                    <p className="mt-3 mb-1">Rescue Score · a guide to what to revisit</p>
                    <RescueScore breakdown={project.score_breakdown} />
                  </div>
                )}
              </details>
              {/* Sections summary */}
              {(project.sections ?? []).length > 0 && (
                <div
                  className="flex flex-wrap gap-1.5 animate-card-enter"
                  style={{ animationDelay: "240ms" }}
                >
                  {project.sections.map((s) => (
                    <span
                      key={s}
                      className="text-[11px] font-medium px-3 py-1.5 rounded-full bg-powder text-gravel"
                    >
                      {s}
                    </span>
                  ))}
                </div>
              )}
            </div>
          </div>

          {/* Right: Fragments list */}
          <div className="flex-1 min-w-0">
            <div className="space-y-4">
              <div className="flex items-center gap-3">
                <span className="font-mono text-[11px] font-medium uppercase tracking-[0.2em] text-slate">
                  {project.fragments.length} Fragments
                </span>
                <div className="flex-1 h-px bg-gradient-to-r from-chalk to-transparent" />
              </div>
              {removalError && <p role="alert" className="text-sm text-amber-700">{removalError}</p>}
              <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                {project.fragments.map((f) => (
                  <FragmentCard
                    key={f._id}
                    fragment={f}
                    onDeleted={refresh}
                    onUpdated={refresh}
                    removing={removing}
                    onRemoveFromProject={
                      project.audiotool_project_id || project.connection_types?.includes("audiotool_session")
                        ? undefined : () => removeFragment(f._id)
                    }
                  />
                ))}
              </div>
            </div>
          </div>
        </div>
      </div>
      <GuidedTour context="project" />
    </div>
  );
}
