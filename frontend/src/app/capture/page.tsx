"use client";

import { useState, useCallback, useEffect, useRef } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { Send, Loader2 } from "lucide-react";
import { motion, AnimatePresence } from "motion/react";
import { useTakeRecovery } from "@/hooks/use-take-recovery";
import { useAuth } from "@/hooks/use-auth";
import { useFragments } from "@/hooks/use-fragments";
import { apiPost } from "@/lib/api";
import { AudioRecorder } from "@/components/audio-recorder";
import { FileDropzone } from "@/components/file-dropzone";
import { AudiotoolImporter } from "@/components/audiotool-importer";
import { FragmentCard } from "@/components/fragment-card";
import { MatchModeSelector } from "@/components/match-mode-selector";
import { GuidedTour } from "@/components/guided-tour";
import { isAnalysisRunning } from "@/lib/analysis-status";

// Capture is the library-building flow: record, type, drop audio, or import
// from Audiotool. The session flow at /audiotool ranks what is captured here.
export default function CapturePage() {
  const { user, loading: authLoading } = useAuth();
  const router = useRouter();
  useEffect(() => {
    if (!authLoading && !user) router.replace("/login");
  }, [authLoading, user, router]);
  if (authLoading || !user) return null;
  return <CaptureDashboard key={user.uid} owner={user.uid} />;
}

function CaptureDashboard({ owner }: { owner: string }) {
  const { user } = useAuth();
  const [cursors, setCursors] = useState<string[]>([]);
  const before = cursors.at(-1) ?? null;
  const { fragments, loading, refresh, nextCursor, error: libraryError } = useFragments(before);
  // A hash jump can run before authentication or before the list has height.
  const entered = useRef(false);
  useEffect(() => {
    if (loading || entered.current) return;
    entered.current = true;
    if (window.location.hash === "#library") {
      document.getElementById("library")?.scrollIntoView({ block: "start" });
    }
  }, [loading]);

  const [savedId, setSavedId] = useState<string | null>(null);
  const saved = fragments.find(f => f._id === savedId);
  const onSaved = useCallback((id: string) => {
    setSavedId(id);
    if (before) setCursors([]);
    else void refresh();
  }, [before, refresh]);
  const [text, setText] = useState("");
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const [uploading, setSubmitting] = useState(false);
  const [status, setStatus] = useState<string | null>(null);

  const recovery = useTakeRecovery(owner, onSaved, setStatus);
  const unsaved = recovery.draft?.file;
  const submitting = uploading || recovery.saving;

  useEffect(() => {
    if (!status || submitting) return;
    const timer = window.setTimeout(() => setStatus(null), 5000);
    return () => window.clearTimeout(timer);
  }, [status, submitting]);

  // Finished or stopped on the server, but the stored status still says processing.
  const settledCount = fragments.filter(
    (fragment) => fragment.status === "processing" && !isAnalysisRunning(fragment),
  ).length;

  const reconcileStatus = useCallback(async () => {
    try {
      await apiPost("/fix-stuck", {});
      await refresh();
    } catch {
      setStatus("Could not refresh analysis status. Try again.");
    }
  }, [refresh]);

  const greeting = (() => {
    const h = new Date().getHours();
    if (h < 6) return "Late night session";
    if (h < 12) return "Good morning";
    if (h < 17) return "Good afternoon";
    return "Good evening";
  })();

  const firstName = user?.displayName?.split(" ")[0] ?? "";

  const handleFile = useCallback(async (file: File) => {
    setSubmitting(true);
    setStatus("Uploading…");
    try {
      const form = new FormData();
      form.append("file", file);
      const result = await apiPost<{ fragment_id: string }>("/ingest", form);
      onSaved(result.fragment_id);
      setStatus("Saved to your library. You can listen while analysis runs.");
    } catch (e) {
      setStatus(e instanceof Error ? e.message : "Upload failed");
    } finally {
      setSubmitting(false);
    }
  }, [onSaved]);

  async function submitText() {
    if (!text.trim() || submitting) return;
    setSubmitting(true);
    setStatus("Processing...");
    try {
      const form = new FormData();
      form.append("text", text.trim());
      const result = await apiPost<{ fragment_id: string }>("/ingest", form);
      setText("");
      if (textareaRef.current) {
        textareaRef.current.style.height = "20px";
        textareaRef.current.style.overflowY = "hidden";
      }
      setStatus("Saved to your library.");
      onSaved(result.fragment_id);
    } catch (e) {
      setStatus(e instanceof Error ? e.message : "Failed");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="relative min-h-[calc(100vh-56px)]">
      <div className="ambient-mesh" />
      <div className="relative z-10 max-w-[1100px] mx-auto px-6 py-10 animate-page-enter">
        <div className="flex flex-col lg:flex-row gap-8 lg:gap-10">
          <div className="lg:w-[340px] flex-shrink-0">
            <div className="lg:sticky lg:top-20 space-y-6" data-tour="capture">
              <div className="space-y-1">
                <p className="font-mono text-[10px] font-medium uppercase tracking-[0.3em] text-slate">
                  {greeting}{firstName ? `, ${firstName}` : ""}
                </p>
                <h1 className="font-heading text-3xl font-light text-obsidian tracking-tight leading-[1.08]">
                  Capture a moment
                </h1>
              </div>
              <div className="flex flex-col items-center py-4">
                <div className="relative">
                  <div
                    className="absolute inset-0 -m-10 rounded-full opacity-40 pointer-events-none"
                    style={{
                      background: "radial-gradient(circle, rgba(160,181,235,0.18) 0%, rgba(226,193,97,0.06) 50%, transparent 70%)",
                      filter: "blur(24px)",
                    }}
                  />
                  <AudioRecorder
                    onRecorded={recovery.record}
                    onInterrupted={recovery.interrupt}
                    disabled={submitting || recovery.restoring || !!unsaved}
                  />
                </div>
              </div>
              {unsaved && (
                <div className="space-y-2 rounded-xl bg-amber-50 p-3 text-sm text-amber-900">
                  <p role="alert">Save unconfirmed. {recovery.draft?.local
                    ? "Your take is stored in this browser until saved or discarded."
                    : "Keep this tab open or download the take before leaving."}</p>
                  <div className="flex flex-wrap gap-4">
                    <button disabled={submitting} className="underline" onClick={() => void recovery.retry()}>Retry save</button>
                    <button className="underline" onClick={() => {
                      const link = document.createElement("a");
                      link.href = URL.createObjectURL(unsaved);
                      link.download = unsaved.name;
                      link.click();
                      setTimeout(() => URL.revokeObjectURL(link.href), 10000);
                    }}>Download take</button>
                    <button disabled={submitting} onClick={() => {
                      if (window.confirm("Discard the local copy of this recording?")) void recovery.discard();
                    }}>Discard</button>
                  </div>
                </div>
              )}
              <AnimatePresence>
                {status && (
                  <motion.div
                    initial={{ opacity: 0, y: -8, filter: "blur(4px)" }}
                    animate={{ opacity: 1, y: 0, filter: "blur(0px)" }}
                    exit={{ opacity: 0, y: -8, filter: "blur(4px)" }}
                    transition={{ type: "spring", stiffness: 200, damping: 20 }}
                    role="status"
                    className="flex items-center justify-center gap-2 text-sm text-gravel"
                  >
                    {submitting && <Loader2 size={14} className="animate-spin" />}
                    {status}
                  </motion.div>
                )}
              </AnimatePresence>
              <div className="flex items-center gap-2 bg-white rounded-2xl px-5 py-3 shadow-hairline gradient-border">
                <textarea
                  ref={textareaRef}
                  value={text}
                  onChange={(e) => {
                    setText(e.target.value);
                    const el = e.target;
                    el.style.height = "0";
                    el.style.height = `${el.scrollHeight}px`;
                    el.style.overflowY = el.scrollHeight > 200 ? "auto" : "hidden";
                  }}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" && !e.shiftKey) {
                      e.preventDefault();
                      submitText();
                    }
                  }}
                  placeholder="Type a lyric, idea, or note..."
                  rows={1}
                  className="flex-1 bg-transparent text-sm text-obsidian placeholder:text-slate outline-none resize-none leading-5 max-h-[200px]"
                  style={{ height: "20px", overflowY: "hidden" }}
                  disabled={submitting}
                />
                <button
                  onClick={submitText}
                  disabled={!text.trim() || submitting}
                  className="p-2 rounded-full hover:bg-powder cursor-pointer transition-colors disabled:opacity-30 btn-press flex-shrink-0"
                  aria-label="Send"
                >
                  <Send size={16} className="text-gravel" />
                </button>
              </div>
              <FileDropzone onFile={handleFile} />
              <AudiotoolImporter onImported={onSaved} />
              {saved && (
                <a href={`#fragment-${saved._id}`} className="block text-center text-sm text-gravel underline underline-offset-4">
                  Show latest capture
                </a>
              )}
            </div>
          </div>
          <div id="library" className="flex-1 min-w-0 scroll-mt-20" data-tour="fragments">
            <div className="mb-4 flex flex-wrap items-center gap-4 text-sm text-gravel">
              <h2 className="mr-auto font-heading text-xl text-obsidian">Library</h2>
              <Link className="text-xs hover:underline" href="/dna">Library stats</Link>
              <Link className="hover:underline" href="/projects">Projects →</Link>
            </div>
            {fragments.length > 0 && !fragments[0].model_first && (
              <p className="mb-4 text-sm leading-relaxed text-gravel">
                Each recording or lyric is analyzed here. Related fragments are grouped into projects. Unmatched ideas stay in your library.
              </p>
            )}
            {(before || nextCursor) && (
              <nav aria-label="Library pages" className="mb-4 flex flex-wrap gap-4 text-xs text-gravel">
                <span>Page {cursors.length + 1}</span>
                {before && (
                  <button className="underline" onClick={() => setCursors(cursors.slice(0, -1))}>Newer fragments</button>
                )}
                {nextCursor && (
                  <button className="underline" onClick={() => setCursors([...cursors, nextCursor])}>Older fragments</button>
                )}
              </nav>
            )}
            {loading && <p role="status" className="text-sm text-slate">Loading fragments…</p>}
            {!loading && fragments.length > 0 && (
              <div className="space-y-5 pb-12">
                <div className="flex items-center gap-3">
                  <span className="font-mono text-[11px] font-medium uppercase tracking-[0.2em] text-slate">
                    Your fragments
                  </span>
                  <div className="flex-1 h-px bg-gradient-to-r from-chalk to-transparent" />
                  <MatchModeSelector />
                  <span
                    className="font-mono text-[11px] text-gravel px-2.5 py-0.5 rounded-full"
                    style={{ background: "linear-gradient(135deg, rgba(160,181,235,0.15), rgba(226,193,97,0.1))" }}
                  >
                    {fragments.length}
                  </span>
                </div>
                {settledCount > 0 && (
                  <button
                    onClick={reconcileStatus}
                    className="text-xs text-gravel hover:text-obsidian transition-colors"
                  >
                    Refresh analysis status for {settledCount} fragment{settledCount > 1 ? "s" : ""}
                  </button>
                )}
                <div className="grid grid-cols-1 md:grid-cols-2 gap-4 items-start">
                  <AnimatePresence mode="popLayout">
                    {fragments.map((f, i) => (
                      <motion.div
                        key={f._id}
                        id={`fragment-${f._id}`}
                        className="scroll-mt-20"
                        layout
                        initial={{ opacity: 0, y: 24, scale: 0.96, filter: "blur(4px)" }}
                        animate={{ opacity: 1, y: 0, scale: 1, filter: "blur(0px)" }}
                        exit={{ opacity: 0, scale: 0.94, filter: "blur(4px)" }}
                        transition={{ type: "spring", stiffness: 200, damping: 22, delay: Math.min(i, 4) * 0.04 }}
                      >
                        <FragmentCard fragment={f} onDeleted={refresh} onUpdated={refresh} />
                      </motion.div>
                    ))}
                  </AnimatePresence>
                </div>
              </div>
            )}
            {!loading && libraryError && (
              <p role="alert" className="py-16 text-center text-sm text-red-600">
                {libraryError}{" "}
                <button
                  type="button"
                  onClick={() => void refresh()}
                  className="underline underline-offset-2 hover:text-red-800"
                >
                  Retry
                </button>
              </p>
            )}
            {!before && !loading && !libraryError && fragments.length === 0 && (
              <div className="flex flex-col items-center justify-center py-16 space-y-8 animate-fade-in">
                <div
                  className="w-20 h-20 rounded-full opacity-50 morph-blob"
                  style={{ background: "linear-gradient(135deg, rgba(160,181,235,0.4), rgba(226,193,97,0.2))" }}
                />
                <div className="space-y-2 text-center">
                  <p className="text-sm text-gravel">Record, type, upload, or import your first musical idea</p>
                  <p className="text-xs text-slate max-w-[300px] mx-auto leading-relaxed">
                    Each idea is analyzed in the background. Related fragments form projects automatically.
                  </p>
                </div>
              </div>
            )}
          </div>
        </div>
      </div>
      <GuidedTour context="dashboard" autoStart />
    </div>
  );
}
