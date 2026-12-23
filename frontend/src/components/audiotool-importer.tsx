"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { Cable, ChevronDown, FolderOpen, Loader2, Check } from "lucide-react";
import { useAudiotool } from "@/hooks/use-audiotool";
import { AUDIOTOOL_PROVENANCE, listImportableSampleNames } from "@/lib/audiotool/import-project";
import { downloadSamples } from "@/lib/audiotool/download-samples";
import { mixSamplesToWav } from "@/lib/audiotool/mix-samples";
import { getIdToken } from "@/lib/firebase";
import { linkAudiotoolInsert } from "@/lib/api";

interface AudiotoolImporterProps {
  onImported: (fragmentId: string) => void;
}

export function AudiotoolImporter({ onImported }: AudiotoolImporterProps) {
  const audiotool = useAudiotool();
  const activeImport = useRef<AbortController | null>(null);
  useEffect(() => () => activeImport.current?.abort(), []);
  const [selectedProject, setSelectedProject] = useState<string | null>(null);
  const [importing, setImporting] = useState(false);
  const [statusMessage, setStatus] = useState<string | null>(null);
  const [connectOpened, setConnectOpened] = useState(false);
  // This tab does not learn about a connection made in the other one.
  const connectHint =
    connectOpened &&
    audiotool.status !== "connected" &&
    audiotool.status !== "project-open"
      ? "Connect in the new tab, then reload this page."
      : null;
  const status = statusMessage ?? connectHint;
  const [importedProjects, setImportedProjects] = useState<Set<string>>(
    () => new Set(),
  );
  const handleConnect = useCallback(() => {
    // A new tab, so this page is not navigated away.
    window.open("/audiotool", "_blank");
    setConnectOpened(true);
  }, []);

  const handleSelectAndOpen = useCallback(
    async (projectName: string) => {
      setSelectedProject(projectName);
      setStatus(null);
      try {
        await audiotool.openProject(projectName);
      } catch {
        setSelectedProject(null);
        setStatus("Could not open project. Please try again.");
      }
    },
    [audiotool],
  );

  const handleImport = useCallback(async () => {
    if (!selectedProject || audiotool.openProjectName !== selectedProject || importing) return;
    const doc = audiotool.document();
    const samples = audiotool.samples();
    if (!doc || !samples) return;

    const display =
      audiotool.projects.find((p) => p.name === selectedProject)
        ?.displayName ?? selectedProject;
    const controller = new AbortController();
    activeImport.current = controller;
    const { signal } = controller;
    setImporting(true);
    setStatus("Downloading samples...");
    try {
      const sampleNames = listImportableSampleNames(doc);
      if (sampleNames.length === 0) {
        setStatus("No audio found in this project.");
        return;
      }

      const files = await downloadSamples(samples, sampleNames, signal, (done) =>
        setStatus(`Downloading samples (${done}/${sampleNames.length})…`),
      );
      signal.throwIfAborted();
      const blobs = files.map(({ blob }) => blob);
      if (blobs.length === 0) {
        setStatus("Could not download any samples.");
        return;
      }

      setStatus("Mixing audio...");
      const mixed = await mixSamplesToWav(blobs);
      signal.throwIfAborted();

      // The whole project becomes one fragment, named after the project.
      setStatus("Saving to library...");
      const formData = new FormData();
      formData.append("file", mixed, `${display}.wav`);
      formData.append(
        "text",
        `${AUDIOTOOL_PROVENANCE} project "${display}".`,
      );
      const token = await getIdToken();
      signal.throwIfAborted();
      // Once a save starts, let it finish so the project link is never orphaned.
      if (!token) throw new Error("Not signed in");
      const response = await fetch("/api/ingest", {
        method: "POST",
        headers: { Authorization: `Bearer ${token}` },
        body: formData,
      });
      if (response.ok) {
        const data = (await response.json()) as { fragment_id: string };
        onImported(data.fragment_id);
        // The recording is already usable while its project mirror is saved.
        const linked = await linkAudiotoolInsert({
          audiotool_project_id: selectedProject,
          display_name: display,
          fragment_id: data.fragment_id,
        }).catch(() => null);
        setImportedProjects((prev) => new Set(prev).add(selectedProject));
        const missing = sampleNames.length - blobs.length;
        const message = linked ? `Imported "${display}".` : "Saved to library. Project link failed.";
        setStatus(missing ? `${message} ${missing} of ${sampleNames.length} samples unavailable.` : message);
      } else {
        setStatus("Upload failed.");
      }
    } catch {
      if (!signal.aborted) setStatus("Import failed.");
    } finally {
      activeImport.current = null;
      setImporting(false);
    }
  }, [audiotool, selectedProject, importing, onImported]);

  const notConnected =
    audiotool.status === "idle" ||
    audiotool.status === "authorizing" ||
    audiotool.status === "error";

  // Not connected: the button opens /audiotool in a new tab.
  if (notConnected) {
    return (
      <div>
        <button
          type="button"
          onClick={handleConnect}
          className="flex w-full items-center justify-center gap-2.5 py-5 px-4 rounded-[20px] border border-dashed border-chalk hover:border-slate/50 cursor-pointer transition-all duration-300"
          style={{ background: "rgba(255,255,255,0.3)" }}
        >
          <div className="w-8 h-8 rounded-full bg-powder flex items-center justify-center">
            <Cable size={14} className="text-slate" />
          </div>
          <span className="text-sm text-gravel">Import from Audiotool</span>
        </button>
        {status && (
          <p className="text-[11px] text-gravel mt-2 text-center">{status}</p>
        )}
      </div>
    );
  }

  // Connected: project picker and import button.
  const isProjectOpen = audiotool.status === "project-open" &&
    selectedProject !== null && audiotool.openProjectName === selectedProject;
  const alreadyImported =
    selectedProject !== null && importedProjects.has(selectedProject);

  return (
    <div
      className="rounded-[20px] border border-chalk overflow-hidden transition-all duration-300"
      style={{ background: "rgba(255,255,255,0.5)" }}
    >
      <div className="px-4 py-3 flex items-center gap-2.5">
        <div className="w-8 h-8 rounded-full bg-powder flex items-center justify-center flex-shrink-0">
          <Cable size={14} className="text-slate" />
        </div>
        <div className="flex-1 min-w-0 relative">
          <select
            value={selectedProject ?? ""}
            onChange={(e) => {
              if (e.target.value) {
                void handleSelectAndOpen(e.target.value);
              }
            }}
            disabled={importing}
            className="w-full appearance-none bg-transparent text-sm text-gravel outline-none cursor-pointer pr-5 truncate"
          >
            <option value="">Select a project...</option>
            {audiotool.projects.map((p) => (
              <option key={p.name} value={p.name}>
                {p.displayName}
              </option>
            ))}
          </select>
          <ChevronDown
            size={12}
            className="absolute right-0 top-1/2 -translate-y-1/2 text-slate pointer-events-none"
          />
        </div>
      </div>

      <div className="px-4 pb-3">
        <button
          type="button"
          onClick={() => void handleImport()}
          disabled={!isProjectOpen || importing || alreadyImported}
          className="w-full flex items-center justify-center gap-2 py-2 rounded-xl text-sm transition-all duration-200 disabled:opacity-50"
          style={{
            background: alreadyImported
              ? "rgba(160,181,235,0.1)"
              : "rgba(160,181,235,0.15)",
            color: "var(--gravel, #777169)",
          }}
        >
          {importing ? (
            <>
              <Loader2 size={14} className="animate-spin" />
              {status ?? "Importing..."}
            </>
          ) : selectedProject && !isProjectOpen ? (
            <>
              <Loader2 size={14} className="animate-spin" />
              Opening project…
            </>
          ) : alreadyImported ? (
            <>
              <Check size={14} />
              Imported
            </>
          ) : (
            <>
              <FolderOpen size={14} />
              Import project audio
            </>
          )}
        </button>
      </div>

      {!importing && status && (
        <div className="px-4 pb-3">
          <p className="text-[11px] text-gravel leading-snug">{status}</p>
        </div>
      )}
    </div>
  );
}
