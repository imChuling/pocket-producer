"use client";

import { useState, useRef, useEffect } from "react";
import Link from "next/link";
import {
  Loader2, FileText, Trash2, Lightbulb, RefreshCw, GitMerge,
} from "lucide-react";
import { motion, AnimatePresence } from "motion/react";
import { apiPost } from "@/lib/api";
import type { Fragment } from "@/types";

import { MusicFits } from "./music-fits";
import { AudioPlayer } from "./audio-player";
import { TextContent } from "./text-content";
import { TagEditor } from "./tag-editor";
import { NotesEditor } from "./notes-editor";
import { CommentsEditor } from "./comments-editor";
import { isAnalysisRunning } from "@/lib/analysis-status";
import { AUDIOTOOL_PROVENANCE } from "@/lib/audiotool/import-project";
import { timeAgo } from "@/lib/format";

interface FragmentCardProps {
  fragment: Fragment;
  onDeleted?: () => void;
  onRemoveFromProject?: () => void;
  removing?: boolean;
  onUpdated?: () => void;
}

export function FragmentCard({ fragment, onDeleted, onUpdated, onRemoveFromProject, removing }: FragmentCardProps) {
  const [deleting, setDeleting] = useState(false);
  const [reanalyzing, setReanalyzing] = useState(false);
  const [editing, setEditing] = useState(false);
  const [editTitle, setEditTitle] = useState("");
  const [pipelineStep, setPipelineStep] = useState<string | null>(null);
  const inputRef = useRef<HTMLInputElement | null>(null);
  // Latest onUpdated without retriggering the status-stream effect.
  const onUpdatedRef = useRef(onUpdated);
  useEffect(() => {
    onUpdatedRef.current = onUpdated;
  });

  const isProcessing = reanalyzing || isAnalysisRunning(fragment);
  const isError = !reanalyzing && (fragment.status === "error" || fragment.status === "timeout" ||
    (fragment.status === "processing" && (fragment.pipeline_step === "error" || Boolean(fragment.analysis_stalled))));
  const isAudio = fragment.type === "audio";
  const pitch = fragment.audio_features?.pitch_evidence;
  const rhythm = fragment.audio_features?.rhythm;
  const isAudiotool = Boolean(fragment.text && fragment.text.includes(AUDIOTOOL_PROVENANCE));
  const displayTitle = fragment.title || "Audio fragment";

  // Reset the pipeline indicator when processing stops. The state is adjusted
  // during render (the React-docs pattern), with no setState in an effect.
  const [prevProcessing, setPrevProcessing] = useState(isProcessing);
  if (prevProcessing !== isProcessing) {
    setPrevProcessing(isProcessing);
    if (!isProcessing) setPipelineStep(null);
  }

  useEffect(() => {
    if (!isProcessing) return;
    // Aborting closes the HTTP stream itself. A bare flag would leave the
    // connection open server-side until the next event and then update a
    // card that is no longer mounted.
    const controller = new AbortController();
    const { signal } = controller;
    (async () => {
      try {
        const { getIdToken } = await import("@/lib/firebase");
        const token = await getIdToken();
        if (signal.aborted) return;
        // Calls the backend directly: the stream outlives the /api proxy timeout.
        const url = `${process.env.NEXT_PUBLIC_API_URL || ""}/api/fragments/${fragment._id}/status-stream`;
        const res = await fetch(url, { headers: { Authorization: `Bearer ${token}` }, signal });
        if (!res.body) return;
        const reader = res.body.getReader();
        const decoder = new TextDecoder();
        let buf = "";
        while (!signal.aborted) {
          const { value, done } = await reader.read();
          if (done) break;
          buf += decoder.decode(value, { stream: true });
          const lines = buf.split("\n");
          buf = lines.pop() || "";
          for (const line of lines) {
            if (!line.startsWith("data: ")) continue;
            try {
              const msg = JSON.parse(line.slice(6));
              if (msg.step && msg.step !== "done") setPipelineStep(msg.step);
              if (!msg.grouping_pending && (msg.status === "ready" || msg.status === "error" ||
                  msg.status === "timeout" || msg.step === "done" || msg.step === "error")) {
                setPipelineStep(null);
                onUpdatedRef.current?.();
              }
            } catch {}
          }
        }
      } catch {}
    })();
    return () => controller.abort();
  }, [isProcessing, fragment._id]);

  const [deleteError, setDeleteError] = useState<string | null>(null);

  async function handleDelete() {
    const name = fragment.title || (isAudio ? "this recording" : "this fragment");
    const warning = [
      `Permanently delete “${name}” from your Library and all projects?`,
      isAudio && "The original recording will be deleted.",
      "This cannot be undone.",
    ].filter(Boolean).join("\n");
    if (!window.confirm(warning)) return;

    setDeleting(true);
    setDeleteError(null);
    try {
      await apiPost(`/fragments/${fragment._id}/delete`, {});
      onDeleted?.();
    } catch {
      setDeleting(false);
      setDeleteError("Could not delete this fragment. Check your connection and try again.");
    }
  }

  const [reanalyzeError, setReanalyzeError] = useState<string | null>(null);

  async function handleReanalyze() {
    setReanalyzing(true);
    setReanalyzeError(null);
    try {
      const { getIdToken } = await import("@/lib/firebase");
      const token = await getIdToken();
      // Calls the backend directly: the stream outlives the /api proxy timeout.
      const directUrl = process.env.NEXT_PUBLIC_API_URL || "";
      const res = await fetch(`${directUrl}/api/fragments/${fragment._id}/reanalyze`, {
        method: "POST",
        headers: { Authorization: `Bearer ${token}` },
      });
      if (res.status === 429) {
        setReanalyzeError("Too busy. Try again shortly");
        return;
      }
      if (!res.ok) {
        setReanalyzeError("Reanalyze failed");
        return;
      }
      if (res.body) {
        const reader = res.body.getReader();
        while (true) {
          const { done } = await reader.read();
          if (done) break;
        }
      }
      onUpdated?.();
    } catch (e) {
      console.error("Reanalyze failed:", e);
      setReanalyzeError("Reanalyze failed");
    } finally {
      setReanalyzing(false);
      setTimeout(() => setReanalyzeError(null), 4000);
    }
  }

  function startEditing() {
    setEditTitle(displayTitle);
    setEditing(true);
    setTimeout(() => inputRef.current?.select(), 0);
  }

  async function saveTitle() {
    const trimmed = editTitle.trim();
    if (!trimmed || trimmed === displayTitle) {
      setEditing(false);
      return;
    }
    const form = new FormData();
    form.append("title", trimmed);
    await apiPost(`/fragments/${fragment._id}/title`, form);
    setEditing(false);
    onUpdated?.();
  }

  if (deleting) return null;

  return (
    <motion.div
      whileHover={{ y: -3, boxShadow: "rgba(0,0,0,0.08) 0px 8px 24px 0px, rgba(160,181,235,0.1) 0px 4px 16px 0px" }}
      whileTap={{ scale: 0.99 }}
      transition={{ type: "spring", stiffness: 300, damping: 22 }}
      className="group relative backdrop-blur-sm rounded-[24px] p-5 space-y-3 shadow-hairline"
      style={{
        background: isAudiotool
          ? "linear-gradient(135deg, rgba(255,255,255,0.85), rgba(255,148,115,0.08), rgba(255,200,160,0.04))"
          : isAudio
          ? "linear-gradient(135deg, rgba(255,255,255,0.85), rgba(160,181,235,0.08), rgba(207,218,245,0.04))"
          : "linear-gradient(135deg, rgba(255,255,255,0.85), rgba(226,193,97,0.07), rgba(255,200,160,0.03))",
        ...(isProcessing ? {
          boxShadow: "0 0 0 1px rgba(160,181,235,0.2)",
          animation: "pulse-border 2s ease-in-out infinite",
        } : {}),
      }}
    >
      {/* Action buttons */}
      <div className="absolute top-3 right-3 flex items-center gap-1">
        <button
          onClick={handleReanalyze}
          disabled={reanalyzing}
          className="p-1.5 rounded-full hover:bg-powder transition-colors cursor-pointer btn-press disabled:opacity-40"
          aria-label="Reanalyze fragment"
        >
          <RefreshCw size={13} className={`text-slate ${reanalyzing ? "animate-spin" : ""}`} />
        </button>
        <button
          type="button"
          title="Permanently delete from Library"
          onClick={handleDelete}
          className="p-2 rounded-full hover:bg-powder transition-colors cursor-pointer btn-press"
          aria-label="Delete fragment"
        >
          <Trash2 size={16} className="text-gravel" />
        </button>
      </div>

      {/* Status */}
      {isProcessing && (
        <div className="flex items-center gap-2 text-xs text-gravel min-h-[20px]">
          <Loader2 size={12} className="animate-spin flex-shrink-0" />
          <AnimatePresence mode="wait">
            <motion.span
              key={pipelineStep || "default"}
              initial={{ opacity: 0, y: 6, filter: "blur(4px)" }}
              animate={{ opacity: 1, y: 0, filter: "blur(0px)" }}
              exit={{ opacity: 0, y: -6, filter: "blur(4px)" }}
              transition={{ duration: 0.3 }}
            >
              {pipelineStep || (fragment.grouping_pending ? "Finding project connections…" : null) || (isAudio ? "Analyzing audio (usually ~30–60s)" : "Processing...")}
            </motion.span>
          </AnimatePresence>
        </div>
      )}
      {isError && (
        <div className="text-xs text-red-500">Processing failed</div>
      )}
      {reanalyzeError && (
        <div className="text-xs text-amber-600">{reanalyzeError}</div>
      )}
      {deleteError && (
        <div role="alert" className="text-xs text-amber-600">{deleteError}</div>
      )}

      {/* Content */}
      <div className="pt-5">
      {isAudio ? (
        <>
        <AudioPlayer
          fragmentId={fragment._id}
          displayTitle={displayTitle}
          fragmentKey={fragment.key}
          bpm={fragment.bpm}
          hasAudio={!!fragment.audio_url}
          editing={editing}
          editTitle={editTitle}
          onEditTitleChange={setEditTitle}
          onStartEditing={startEditing}
          onSaveTitle={saveTitle}
          onCancelEditing={() => setEditing(false)}
          inputRef={inputRef}
        />
        {rhythm && (
          <details className="mt-2 text-xs text-gravel leading-relaxed">
            <summary className="cursor-pointer hover:text-obsidian">
              {rhythm.confidence === "ambiguous" || rhythm.confidence === "low"
                ? "Tempo uncertain"
                : "Rhythm analysis"}
            </summary>
            <div className="mt-1 rounded-lg bg-powder/50 px-3 py-2">
              {rhythm.tracker_bpm != null && <p>Beat tracker · {rhythm.tracker_bpm} BPM</p>}
              {rhythm.pulse_bpm != null && <p>Note spacing · {rhythm.pulse_bpm} attacks per minute</p>}
              {rhythm.reason === "timing_varies"
                ? <p>Timing varies across this take. A single BPM may miss the phrasing.</p>
                : rhythm.reason === "partial_grid"
                ? <p>The beat tracker followed only part of this take. Try counting along before setting a tempo.</p>
                : rhythm.reason === "possible_half_time"
                ? <p>Try counting at {rhythm.alternate_bpm} BPM too. The faster pulse may be subdivisions.</p>
                : rhythm.subdivision
                ? <p>Accents repeat about every {rhythm.subdivision} notes. Beat confidence · medium</p>
                : rhythm.reason === "steady_subdivisions"
                ? <p>Subdivisions stay steady across both halves. Beat confidence · medium</p>
                : rhythm.confidence === "ambiguous"
                ? <p>These rates disagree. Several notes may fall within one beat.</p>
                : rhythm.confidence === "low"
                  ? <p>Too little beat evidence to suggest a tempo.</p>
                  : <p>Beat confidence · {rhythm.confidence}</p>}
            </div>
          </details>
        )}
        {pitch && pitch.pitch_classes.length > 0 && (
          <details className="mt-2 text-xs text-gravel leading-relaxed">
            <summary className="cursor-pointer hover:text-obsidian">Pitch analysis</summary>
            <div className="mt-1 rounded-lg bg-powder/50 px-3 py-2">
              <p>Detected notes · {pitch.pitch_classes.join(", ")}</p>
              {pitch.intervals.length > 0 && (
                <p className="break-words">
                  Pitch changes · {pitch.intervals.map(step =>
                    step > 0 ? `+${step}` : step < 0 ? `−${-step}` : "0"
                  ).join(", ")} semitones
                </p>
              )}
              {pitch.repetition && <p>Repeated pitch pattern detected.</p>}
              {!fragment.key && <p>Key undetermined.</p>}
              <p className="mt-1 text-slate">
                Estimates from isolated notes in the first {Number(pitch.preview_sec.toFixed(2))} s.
              </p>
            </div>
          </details>
        )}
        {fragment.text && (
          <p className="text-sm text-gravel/80 leading-relaxed mt-2 whitespace-pre-line italic">
            {fragment.text}
          </p>
        )}
        </>
      ) : fragment.text ? (
        <TextContent
          fragment={fragment}
          onUpdated={onUpdated}
        />
      ) : (
        <div className="flex items-center gap-2">
          <FileText size={14} className="text-slate" />
          <span className="text-sm text-gravel">Text fragment</span>
        </div>
      )}
      </div>

      {/* Tags, notes and comments */}
      <div className="space-y-3">
        <TagEditor fragment={fragment} onUpdated={onUpdated} />
        <NotesEditor fragmentId={fragment._id} notes={fragment.notes} onUpdated={onUpdated} />
        <CommentsEditor fragmentId={fragment._id} comments={fragment.comments} onUpdated={onUpdated} />
      </div>

      {/* AI suggestion */}
      {fragment.suggestion && (
        <div
          className="flex items-start gap-2.5 rounded-xl px-3.5 py-3"
          style={{
            background: "linear-gradient(135deg, rgba(160,181,235,0.08), rgba(226,193,97,0.05))",
          }}
        >
          <div className="w-5 h-5 rounded-full flex items-center justify-center flex-shrink-0 mt-0.5"
            style={{ background: "linear-gradient(135deg, rgba(160,181,235,0.3), rgba(226,193,97,0.2))" }}
          >
            <Lightbulb size={10} className="text-gravel" />
          </div>
          <p className="text-xs text-gravel leading-relaxed">{fragment.suggestion}</p>
        </div>
      )}

      {/* Agent narrative shows for ungrouped fragments too (refusals,
          stands-on-its-own notes). connection_reason needs a project. */}
      {(fragment.agent_narrative || (fragment.project_id && fragment.connection_reason)) && (
        <div
          className="flex items-start gap-2.5 rounded-xl px-3.5 py-3"
          style={{
            background: "linear-gradient(135deg, rgba(160,181,235,0.08), rgba(226,193,97,0.05))",
          }}
        >
          <div className="w-5 h-5 rounded-full flex items-center justify-center flex-shrink-0 mt-0.5"
            style={{ background: "linear-gradient(135deg, rgba(160,181,235,0.3), rgba(226,193,97,0.2))" }}
          >
            <GitMerge size={10} className="text-gravel" />
          </div>
          <div className="space-y-1.5 min-w-0">
            <p className="text-xs text-gravel leading-relaxed">
              {fragment.agent_narrative || fragment.connection_reason}
            </p>
            {fragment.connection_types && fragment.connection_types.length > 0 && (
              <div className="flex flex-wrap gap-1">
                {fragment.connection_types.map((ct) => (
                  <span
                    key={ct}
                    className="text-[10px] text-slate"
                  >
                    {ct.replace(/_/g, " ")}
                  </span>
                ))}
              </div>
            )}
          </div>
        </div>
      )}

      {(fragment.model_first || fragment.sketch_enabled) && !fragment.project_id && !fragment.grouping_pending && isAudio && fragment.audio_url && fragment.status === "ready" && (
        <MusicFits key={JSON.stringify([fragment._id, fragment.tags, fragment.project_id])}
          fragment={fragment} onUpdated={onUpdated} />
      )}

      {/* Footer */}
      <div className="text-xs text-slate flex flex-wrap items-center gap-1.5">
        {fragment.project_id && (
          <Link
            href={`/projects/${fragment.project_id}`}
            className="text-obsidian hover:text-gravel transition-colors"
          >
            &rarr; {fragment.project_title || "View project"}
          </Link>
        )}
        {fragment.project_title && <span className="text-chalk">&middot;</span>}
        <span>{timeAgo(fragment.created_at)}</span>
        {isAudio && fragment.audio_url && (
          <Link
            href={`/audiotool?fragment_id=${encodeURIComponent(fragment._id)}`}
            prefetch={false}
            className="ml-auto text-obsidian underline underline-offset-4 hover:text-gravel"
          >
            Try in Audiotool
          </Link>
        )}
      </div>
      {onRemoveFromProject && (
        <button
          type="button"
          disabled={removing}
          onClick={onRemoveFromProject}
          className="text-xs text-gravel underline underline-offset-4 hover:text-obsidian disabled:opacity-40 cursor-pointer"
        >
          Remove from project
        </button>
      )}
    </motion.div>
  );
}
