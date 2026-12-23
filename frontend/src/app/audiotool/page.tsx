"use client";

import { Suspense, useCallback, useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { FolderOpen, Loader2, Unplug } from "lucide-react";

import { ConnectionPanel } from "@/components/audiotool/connection-panel";
import { ContinuationPanel } from "@/components/audiotool/continuation-panel";
import { useAudiotool } from "@/hooks/use-audiotool";
import { useAuth } from "@/hooks/use-auth";
import { useFragments, type LibrarySource } from "@/hooks/use-fragments";
import {
  insertFragment as nexusInsertFragment,
  undoInsert,
  type InsertReceipt,
} from "@/lib/audiotool/insert-fragment";
import { importProjectAsFragments, listImportableSampleNames } from "@/lib/audiotool/import-project";
import {
  describeSessionAudio,
  extractSessionAudio,
  needsSessionAudio,
  type SessionAudioCache,
} from "@/lib/audiotool/session-audio";
import { fingerprintFromDocument } from "@/lib/audiotool/session-fingerprint";
import { linkAudiotoolInsert, unlinkAudiotoolInsert } from "@/lib/api";
import { getIdToken } from "@/lib/firebase";
import {
  fetchModelCards,
  requestRecommendations,
  sendFeedbackQueued,
  toCandidates,
  type FeedbackPayload,
} from "@/lib/ranking-api";
import type { Fragment } from "@/types";
import type { NexusDocumentPort, ParsedIntent } from "@/types/audiotool";

// The registered OAuth callback has no library query. Carry only the selection
// across that redirect, for this tab and Pocket Producer account.
const RETURN_SOURCE = "pp:audiotool-source";

function readSource(params: Pick<URLSearchParams, "get">): LibrarySource | undefined {
  for (const key of ["project_id", "fragment_id"] as const) {
    const id = params.get(key);
    if (id !== null) return { key, id };
  }
}

export default function AudiotoolPage() {
  return <Suspense fallback={<p role="status">Loading Audiotool…</p>}><Workspace /></Suspense>;
}

function Workspace() {
  const params = useSearchParams();
  const [returned, setReturned] = useState(() => {
    if (!params.has("code")) return null;
    try {
      const saved = new URLSearchParams(sessionStorage.getItem(RETURN_SOURCE) ?? "");
      return Number(saved.get("until")) > Date.now() ? saved : null;
    } catch {
      return null;
    }
  });
  useEffect(() => {
    if (returned) {
      try { sessionStorage.removeItem(RETURN_SOURCE); } catch { /* storage unavailable */ }
    }
  }, [returned]);
  const { user, loading: authLoading } = useAuth();
  const audiotool = useAudiotool();
  const [importHistory] = useState(() => new Map<string, Set<string>>());
  const scope = JSON.stringify([user?.uid, audiotool.openProjectName]);
  const router = useRouter();
  const saved = returned?.get("user") === user?.uid ? returned : null;
  const source = readSource(params) ?? (saved ? readSource(saved) : undefined);
  const session = params.get("session") ?? saved?.get("session");
  // Only offer a destination from the authenticated Nexus project list.
  const linked = audiotool.projects.find(project => project.name === session);
  const destinations = linked
    ? [linked, ...audiotool.projects.filter(project => project !== linked)]
    : audiotool.projects;

  function connect() {
    try {
      if ((source || session) && user) {
        sessionStorage.setItem(RETURN_SOURCE, new URLSearchParams({
          ...(source ? { [source.key]: source.id } : {}),
          ...(session ? { session } : {}),
          user: user.uid, until: String(Date.now() + 15 * 60_000),
        }).toString());
      } else {
        sessionStorage.removeItem(RETURN_SOURCE);
      }
    } catch { /* OAuth can still proceed with storage disabled. */ }
    void audiotool.connect();
  }

  function clearSource() {
    setReturned(null);
    router.replace("/audiotool", { scroll: false });
  }

  const [openingProject, setOpeningProject] = useState<string | null>(null);
  const [availableModels, setAvailableModels] = useState<string[]>();

  useEffect(() => {
    if (!authLoading && !user) router.replace("/login");
  }, [authLoading, user, router]);

  useEffect(() => {
    if (!user) return;
    let cancelled = false;
    fetchModelCards()
      .then((cards) => {
        if (!cancelled) setAvailableModels(cards.models.map((m) => m.id));
      })
      .catch(() => {
        // Without the list, the selector offers only the guaranteed rules-v1 entry.
      });
    return () => {
      cancelled = true;
    };
  }, [user]);

  if (authLoading || !user) {
    return (
      <main className="flex min-h-[60vh] items-center justify-center">
        <Loader2 className="h-6 w-6 animate-spin text-slate" />
      </main>
    );
  }

  return (
    <main className="mx-auto w-full max-w-5xl px-4 py-8 space-y-6">
      {source && audiotool.status !== "project-open" && (
        <p className="text-sm text-gravel">
          {source.key === "project_id" ? "Project fragments selected." : "One fragment selected."}{" "}
          Choose a destination to try the selection.{" "}
          <button className="underline" onClick={clearSource}>Use full library</button>
        </p>
      )}
      {audiotool.status === "idle" || audiotool.status === "authorizing" || audiotool.status === "error" ? (
        <ConnectionPanel
          status={audiotool.status}
          error={audiotool.error}
          onConnect={connect}
        />
      ) : audiotool.status === "connected" ? (
        <section className="mx-auto max-w-md space-y-4">
          <header className="flex items-center justify-between">
            <h1 className="text-lg font-medium text-obsidian">
              Open a project
            </h1>
            {audiotool.userName && (
              <span className="text-sm text-slate">
                {audiotool.userName}
              </span>
            )}
          </header>
          {session && !linked && (
            <p role="status" className="text-sm text-amber-800">The linked project is unavailable in this account.</p>
          )}
          {destinations.length === 0 ? (
            <p className="rounded-xl border border-chalk bg-powder p-6 text-center text-sm text-slate">
              No Audiotool projects found for this account yet. Create one in
              Audiotool, then reload this page.
            </p>
          ) : (
            <ul className="space-y-2">
              {destinations.map((project) => (
                <li key={project.name}>
                  <button
                    type="button"
                    disabled={openingProject !== null}
                    onClick={() => {
                      setOpeningProject(project.name);
                      void audiotool
                        .openProject(project.name)
                        .catch(() => {})
                        .finally(() => setOpeningProject(null));
                    }}
                    className="flex w-full items-center gap-3 rounded-xl border border-chalk bg-surface px-4 py-3 text-left text-gravel hover:bg-powder disabled:opacity-60"
                  >
                    {openingProject === project.name ? (
                      <Loader2 className="h-4 w-4 animate-spin" />
                    ) : (
                      <FolderOpen className="h-4 w-4 text-slate" />
                    )}
                    {project.displayName}
                    {project === linked && <span className="ml-auto text-xs text-slate">Linked session</span>}
                  </button>
                </li>
              ))}
            </ul>
          )}
          {audiotool.error && (
            <p role="alert" className="text-sm text-red-600">
              {audiotool.error}
            </p>
          )}
        </section>
      ) : (
        <OpenSession
          key={scope}
          ownerId={user.uid}
          source={source}
          clearSource={clearSource}
          audiotool={audiotool}
          availableModels={availableModels}
          importHistory={importHistory}
          scope={scope}
        />
      )}
    </main>
  );
}

function OpenSession({
  audiotool, availableModels, importHistory, scope, ownerId, source, clearSource,
}: {
  audiotool: ReturnType<typeof useAudiotool>;
  availableModels?: string[];
  importHistory: Map<string, Set<string>>;
  scope: string;
  ownerId: string;
  source?: LibrarySource;
  clearSource: () => void;
}) {
  const recordFeedback = useCallback(
    (payload: FeedbackPayload) => sendFeedbackQueued(payload, ownerId), [ownerId],
  );
  const [cursors, setCursors] = useState<string[]>([]);
  const before = cursors.at(-1) ?? null;
  const { fragments, refresh, loading, error: libraryError, nextCursor, sourceTitle } =
    useFragments(before, source);
  const libraryPage = JSON.stringify([source?.key, source?.id, before]);
  const [intent, setIntent] = useState("");
  // LLM reading of the intent, after the user has reviewed its chips.
  const [parsedIntent, setParsedIntent] = useState<ParsedIntent | null>(null);
  const [inserts, setInserts] = useState<{
    receipt: InsertReceipt;
    document: NexusDocumentPort;
    feedback: FeedbackPayload;
    mirrorLink: Promise<unknown>;
    mirrorId?: string | null;
    title: string;
    tags: string[];
  }[]>([]);
  const lastInsert = inserts.at(-1);
  const [undoNotice, setUndoNotice] = useState<string | null>(null);
  const mutationInFlight = useRef(false);
  const [mutation, setMutation] = useState<"insert" | "undo" | null>(null);
  const [undoError, setUndoError] = useState<string | null>(null);
  const [importing, setImporting] = useState<{ done: number; total: number } | null>(null);
  const [importMessage, setImportMessage] = useState<string | null>(null);
  const [importComplete, setImportComplete] = useState(() => {
    const completed = importHistory.get(scope);
    const doc = audiotool.document();
    if (!doc || !completed) return false;
    const names = listImportableSampleNames(doc);
    return names.length > 0 && names.every((name) => completed.has(name));
  });
  // Why audio-based rankers may have fallen back, shown next to the model chip.
  const [sessionAudioNote, setSessionAudioNote] = useState<string | null>(null);
  const [rankingProgress, setRankingProgress] = useState("");
  const activeAnalysis = useRef<AbortController | null>(null);
  // An asynchronous interpretation applies to the next request. It must
  // never interrupt a preview or analysis the musician already started.
  useEffect(() => () => activeAnalysis.current?.abort(), [libraryPage, intent]);

  const sessionTags = useMemo(
    () => [...new Set(inserts.flatMap(entry => entry.tags))],
    [inserts],
  );
  const [audition, setAudition] = useState<{ id: string; loading: boolean } | null>(null);
  const preview = useRef<{
    controller: AbortController;
    audio?: HTMLAudioElement;
    url?: string;
  } | null>(null);
  // Retain just the most recent preview in this account, project and library page.
  const previewBlob = useRef<{ fragment: Fragment; blob: Blob } | null>(null);
  const [previewError, setPreviewError] = useState<string | null>(null);
  // Cached session audio results (key: see session-audio.ts). Asking again
  // for an unchanged session does not re-download and re-encode its audio.
  const sessionAudioCacheRef = useRef<SessionAudioCache>(new Map());

  const releasePreview = useCallback(() => {
    const current = preview.current;
    if (!current) return;
    preview.current = null;
    setAudition(null);
    current.controller.abort();
    if (current.audio) {
      current.audio.onended = null;
      current.audio.onerror = null;
      current.audio.pause();
    }
    if (current.url) URL.revokeObjectURL(current.url);
  }, []);

  useEffect(() => () => {
    releasePreview();
    previewBlob.current = null;
    setPreviewError(null);
  }, [libraryPage, releasePreview]);

  useEffect(() => () => releasePreview(), [intent, releasePreview]);

  const activeImport = useRef<AbortController | null>(null);
  const mountedRef = useRef(true);
  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      activeImport.current?.abort();
    };
  }, []);

  function getFingerprint(): ReturnType<typeof fingerprintFromDocument> | null {
    const doc = audiotool.document();
    if (!doc?.queryEntities || audiotool.openProjectName === null) return null;
    return fingerprintFromDocument(
      { queryEntities: doc.queryEntities },
      {
        projectId: audiotool.openProjectName,
        textIntent: intent,
      },
    );
  }

  const fingerprint = getFingerprint();

  const previewFragment = useCallback(async (fragment: Fragment) => {
    releasePreview();
    setPreviewError(null);
    const controller = new AbortController();
    const { signal } = controller;
    preview.current = { controller };
    setAudition({ id: fragment._id, loading: true });

    function failed() {
      if (signal.aborted) return;
      releasePreview();
      previewBlob.current = null;
      setPreviewError(`Couldn’t preview “${fragment.title ?? "Untitled fragment"}”. Try again.`);
    }

    try {
      let blob = previewBlob.current?.fragment === fragment ? previewBlob.current.blob : null;
      if (!blob) {
        const token = await getIdToken();
        if (signal.aborted) return;
        const response = await fetch(`/api/fragments/${fragment._id}/audio`, {
          headers: { Authorization: `Bearer ${token}` },
          signal,
        });
        if (!response.ok) throw new Error("Could not load preview audio");
        blob = await response.blob();
        if (signal.aborted) return;
        previewBlob.current = { fragment, blob };
      }
      const url = URL.createObjectURL(blob);
      preview.current.url = url;
      const audio = new Audio(url);
      preview.current.audio = audio;
      audio.onended = () => {
        if (!signal.aborted) releasePreview();
      };
      audio.onerror = failed;
      await audio.play();
      if (!signal.aborted) setAudition({ id: fragment._id, loading: false });
    } catch {
      failed();
    }
  }, [releasePreview]);

  const insertFragment = useCallback(
    async (fragment: Fragment, feedback: FeedbackPayload) => {
      if (mutationInFlight.current) throw new Error("An Audiotool edit is in progress.");
      mutationInFlight.current = true;
      releasePreview();
      setUndoNotice(null);
      setMutation("insert");
      try {
        const doc = audiotool.document();
        const samples = audiotool.samples();
        if (!doc || !samples) {
          throw new Error("No open Audiotool project to insert into");
        }
        const candidate = toCandidates([fragment])[0];
        if (!candidate) {
          throw new Error("This fragment has no playable audio to insert");
        }
        let audioBlob = previewBlob.current?.fragment === fragment ? previewBlob.current.blob : null;
        if (!audioBlob) {
          const token = await getIdToken();
          const response = await fetch(`/api/fragments/${fragment._id}/audio`, {
            headers: { Authorization: `Bearer ${token}` },
          });
          if (!response.ok) throw new Error("Could not load the fragment's audio");
          audioBlob = await response.blob();
        }
        if (!mountedRef.current || audiotool.document() !== doc) {
          throw new Error("The project changed before insertion.");
        }
        const receipt = await nexusInsertFragment(
          {
            samples,
            document: doc as unknown as Parameters<
              typeof nexusInsertFragment
            >[0]["document"],
          },
          {
            fragmentId: fragment._id,
            title: fragment.title ?? "Pocket Producer fragment",
            durationSeconds: candidate.duration_seconds,
            bpm: candidate.bpm,
          },
          {
            audioBlob,
            // The playhead is not read from Nexus, so inserts land at the start
            // of the timeline.
            isCurrent: () => mountedRef.current && audiotool.document() === doc,
            playheadSeconds: 0,
            projectBpm: fingerprint?.bpm ?? null,
          },
        );
        // Keep the link promise so undo can chain its unlink after it. The
        // receipt's mirror writes stay in order without blocking timeline edits.
        const projectName = feedback.project_id;
        const display = audiotool.projects.find((p) => p.name === projectName)?.displayName ?? "";
        const mirrorLink = linkAudiotoolInsert({
          audiotool_project_id: projectName,
          display_name: display,
          fragment_id: fragment._id,
          insertion_id: receipt.regionId,
        }).catch((cause) => console.warn("[audiotool-project] link failed:", cause));
        setInserts(previous => [...previous, {
          receipt,
          document: doc,
          feedback: { ...feedback, insertion_id: receipt.regionId },
          title: fragment.title ?? "Fragment",
          mirrorLink,
          tags: fragment.tags.map(t => t.toLowerCase()),
        }]);
        void mirrorLink.then(link => {
          setInserts(previous => previous.map(entry => entry.receipt === receipt
            ? { ...entry, mirrorId: link?.project_id ?? null }
            : entry));
        });
        setUndoError(null);
        return receipt.regionId;
      } finally {
        mutationInFlight.current = false;
        setMutation(null);
      }
    },
    [audiotool, fingerprint, releasePreview],
  );

  const handleUndo = useCallback(async () => {
    if (!lastInsert || mutationInFlight.current) return;
    const doc = audiotool.document();
    if (doc !== lastInsert.document) return;
    mutationInFlight.current = true;
    releasePreview();
    setUndoNotice(null);
    setMutation("undo");
    setUndoError(null);
    try {
      await undoInsert(
        doc as unknown as Parameters<typeof undoInsert>[0],
        lastInsert.receipt,
      );
      recordFeedback({ ...lastInsert.feedback, event: "undo" });
      void lastInsert.mirrorLink
        .then(() => unlinkAudiotoolInsert({
          audiotool_project_id: lastInsert.feedback.project_id,
          fragment_id: lastInsert.receipt.fragmentId,
          insertion_id: lastInsert.receipt.regionId,
        }))
        .catch((cause) => console.warn("[audiotool-project] unlink failed:", cause));
      setInserts(previous => previous.slice(0, -1));
      setUndoNotice(`Removed “${lastInsert.title}” from the timeline.`);
    } catch (cause) {
      setUndoError(cause instanceof Error ? cause.message : "Could not undo the insertion. Try again.");
    } finally {
      mutationInFlight.current = false;
      setMutation(null);
    }
  }, [audiotool, lastInsert, recordFeedback, releasePreview]);

  const handleImportProject = useCallback(async () => {
    const doc = audiotool.document();
    const samples = audiotool.samples();
    const projectName = audiotool.openProjectName;
    if (!doc || !samples || !projectName || activeImport.current) return;
    const controller = new AbortController();
    activeImport.current = controller;
    const display =
      audiotool.projects.find((p) => p.name === projectName)?.displayName ??
      projectName;
    setImporting({ done: 0, total: 0 });
    setImportMessage(null);
    try {
      const completed = importHistory.get(scope) ?? new Set<string>();
      importHistory.set(scope, completed);
      const result = await importProjectAsFragments(doc, samples, {
        projectDisplayName: display,
        signal: controller.signal,
        alreadyImported: completed,
        onImported: (name) => completed.add(name),
        getAuthToken: async () => {
          const token = await getIdToken();
          if (!token) throw new Error("Not signed in");
          return token;
        },
        onProgress: (done, total) => setImporting({ done, total }),
      });
      if (result.totalSamples === 0) {
        setImportMessage("No importable samples found in this project.");
      } else {
        setImportComplete(result.failed === 0 && result.imported > 0);
        if (result.imported > 0 && mountedRef.current) {
          if (before) setCursors([]);
          else await refresh();
        }
        setImportMessage(
          `Imported ${result.imported} of ${result.totalSamples} samples` +
            (result.failed > 0 ? ` (${result.failed} failed)` : "") +
            " into your library.",
        );
      }
    } catch {
      setImportMessage("Import failed. Please try again.");
    } finally {
      activeImport.current = null;
      setImporting(null);
    }
  }, [audiotool, importHistory, scope, before, refresh]);

  async function rankSuggestions(limit: number, modelId: string, skipped: ReadonlySet<string>) {
    const fresh = getFingerprint();
    if (!fresh) throw new Error("No session to rank against");
    releasePreview();
    setPreviewError(null);
    activeAnalysis.current?.abort();
    const controller = new AbortController();
    activeAnalysis.current = controller;
    const { signal } = controller;
    setRankingProgress("");
    fresh.context_tags = sessionTags;
    fresh.parsed_intent = parsedIntent;
    const doc = audiotool.document();
    const samplesApi = audiotool.samples();
    if (!needsSessionAudio(modelId)) {
      // This ranker does not use session audio: nothing is sent.
      setSessionAudioNote(null);
    } else if (doc && samplesApi) {
      try {
        const token = await getIdToken();
        signal.throwIfAborted();
        if (!token) throw new Error("not authenticated");
        const result = await extractSessionAudio(doc, samplesApi, {
          backendUrl: "/api/ranking/session-embed",
          modelId,
          authToken: token,
          cache: sessionAudioCacheRef.current,
          signal,
          onProgress: setRankingProgress,
          bpm: fresh.bpm,
        });
        signal.throwIfAborted();
        if (result.embeddings.length > 0) {
          fresh.region_audio_embeddings = result.embeddings;
        }
        if (result.chroma.length > 0) {
          fresh.region_chroma_vectors = result.chroma;
        }
        if (result.sessionBeats) {
          fresh.session_beats = result.sessionBeats;
        }
        setSessionAudioNote(describeSessionAudio(result));
      } catch (cause) {
        // A superseded session must not generate a new ranking exposure.
        signal.throwIfAborted();
        // Session audio is best-effort and rules-v1 ranks without it, but
        // the reason must reach the user.
        console.warn("[session-audio] extraction failed:", cause);
        setSessionAudioNote(
          `Session audio unavailable: ${cause instanceof Error ? cause.message : String(cause)}`,
        );
      }
    } else {
      setSessionAudioNote(
        "Session audio unavailable: no open document or samples API.",
      );
    }
    setRankingProgress("");
    // Do not recommend the part we just placed as its own accompaniment.
    const placed = new Set(modelId === "cross-role-v1"
      ? inserts.map(entry => entry.receipt.fragmentId) : []);
    const remaining = fragments.filter(fragment =>
      !skipped.has(fragment._id) && !placed.has(fragment._id));

    return requestRecommendations(fresh, remaining, { limit, modelId });
  }

  return fingerprint ? (
    <>
      <header className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-lg font-medium text-obsidian">
          Continue this session
        </h1>
        <div className="flex items-center gap-4">
          <button
            type="button"
            disabled={importing !== null || importComplete}
            onClick={() => void handleImportProject()}
            className="inline-flex items-center gap-1.5 text-sm text-slate hover:text-gravel disabled:opacity-50"
          >
            {importing ? (
              <>
                <Loader2 className="h-4 w-4 animate-spin" />
                {importing.total > 0
                  ? `Importing ${importing.done}/${importing.total}…`
                  : "Importing…"}
              </>
            ) : importComplete ? (
              "Samples imported ✓"
            ) : (
              "Import samples to library"
            )}
          </button>
          <button
            type="button"
            disabled={mutation !== null || importing !== null}
            onClick={() => void audiotool.closeProject()}
            className="inline-flex items-center gap-1.5 text-sm text-slate hover:text-gravel"
          >
            <Unplug className="h-4 w-4" /> Close project
          </button>
        </div>
      </header>
      {source && (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-chalk bg-powder px-4 py-3 text-sm text-gravel">
          <span className="break-words">
            {source.key === "project_id" ? "Project" : "Fragment"} · {sourceTitle || "Selected source"}
            {!loading && !libraryError && (
              <> · {toCandidates(fragments).length} playable on this page</>
            )}
          </span>
          <button
            className="underline underline-offset-4"
            onClick={() => { setCursors([]); clearSource(); }}
          >
            Use full library
          </button>
        </div>
      )}
      {importMessage && (
        <p className="rounded-xl border border-chalk bg-powder px-4 py-2.5 text-sm text-gravel">
          {importMessage}
        </p>
      )}
      {!source && !loading && !libraryError && !before && fragments.length === 0 && importing === null && !importMessage && (
        <div className="rounded-xl border border-sky-200 bg-sky-50 px-4 py-3 text-sm text-sky-900">
          <span className="font-medium">Your library is empty.</span>{" "}
          Click{" "}
          <button
            type="button"
            onClick={() => void handleImportProject()}
            className="font-medium underline underline-offset-2 hover:text-sky-700"
          >
            Import samples to library
          </button>{" "}
          to turn this project&apos;s sounds into rankable fragments in
          about a minute, or record and upload ideas on the{" "}
          <Link href="/capture" className="font-medium underline underline-offset-2 hover:text-sky-700">
            Capture page
          </Link>
          .
        </div>
      )}
      {undoNotice && <p role="status" className="text-sm text-gravel">{undoNotice}</p>}
      {lastInsert && (
        <div className="sticky top-16 z-10 flex items-center justify-between gap-3 rounded-xl border border-emerald-300 bg-emerald-50 px-4 py-3 text-sm text-emerald-900">
          <span role="status" className="min-w-0 break-words">
            Inserted “{lastInsert.title}” at the start of the timeline.
            {inserts.length > 1 ? ` ${inserts.length} inserts can be undone, newest first. ` : " "}
            {lastInsert.mirrorId && (
              <Link href={`/projects/${lastInsert.mirrorId}`} target="_blank" rel="noopener" className="underline">
                View project
              </Link>
            )}
            {lastInsert.mirrorId === null && "The Projects link could not be saved."}
          </span>
          <button
            type="button"
            disabled={mutation !== null}
            onClick={() => void handleUndo()}
            className="shrink-0 rounded-lg border border-emerald-400 px-4 py-2 text-emerald-900 hover:bg-emerald-100 disabled:opacity-60"
          >
            {mutation === "undo" ? "Undoing…" : "Undo"}
          </button>
        </div>
      )}
      {undoError && <p role="alert" className="text-sm text-red-600">{undoError}</p>}
      {(before || nextCursor) && (
        <nav aria-label="Library pages" className="flex items-center gap-4 text-sm text-slate">
          <span>Ranking fragments on page {cursors.length + 1}</span>
          {before && (
            <button
              type="button"
              disabled={importing !== null}
              onClick={() => setCursors(cursors.slice(0, -1))}
              className="text-obsidian underline underline-offset-2 hover:text-gravel disabled:opacity-60"
            >
              Newer fragments
            </button>
          )}
          {nextCursor && (
            <button
              type="button"
              disabled={importing !== null}
              onClick={() => setCursors([...cursors, nextCursor])}
              className="text-obsidian underline underline-offset-2 hover:text-gravel disabled:opacity-60"
            >
              Older fragments
            </button>
          )}
        </nav>
      )}
      {libraryError && (
        <p role="alert" className="text-sm text-red-600">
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
      {source && !loading && !libraryError && fragments.length === 0 && (
        <p className="text-sm text-gravel">No fragments in this selection.</p>
      )}
      {loading && <p role="status" className="text-sm text-slate">Loading fragments…</p>}
      {previewError && <p role="alert" className="text-sm text-red-600">{previewError}</p>}
      <ContinuationPanel
        libraryPage={libraryPage}
        libraryReady={!loading && !libraryError && fragments.length > 0}
        mutationPending={mutation !== null}
        fingerprint={fingerprint}
        fragments={fragments}
        availableModels={availableModels}
        requestRecommendations={rankSuggestions}
        intentText={intent}
        onIntentChange={setIntent}
        sessionAudioNote={sessionAudioNote}
        rankingProgress={rankingProgress}
        parsedIntent={parsedIntent}
        onParsedIntentChange={setParsedIntent}
        onEditInterpretation={() => {
          activeAnalysis.current?.abort();
          releasePreview();
        }}
        audition={audition}
        onStopPreview={releasePreview}
        onPreview={previewFragment}
        onInsert={insertFragment}
        onFeedback={recordFeedback}
      />
    </>
  ) : (
    <div className="flex min-h-[40vh] items-center justify-center">
      <Loader2 className="h-6 w-6 animate-spin text-slate" />
    </div>
  );
}
