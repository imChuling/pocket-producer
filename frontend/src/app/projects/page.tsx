"use client";

import { useState, useEffect, useCallback } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { Loader2, RefreshCw, Layers } from "lucide-react";
import { useAuth } from "@/hooks/use-auth";
import { useProjects } from "@/hooks/use-projects";
import { apiPost } from "@/lib/api";
import { ProjectCard } from "@/components/project-card";

export default function ProjectsPage() {
  const { user, loading: authLoading } = useAuth();
  const router = useRouter();
  const { projects, modelFirst, pending, loading, error, refresh } = useProjects();
  const [scanning, setScanning] = useState(false);
  const [scanResult, setScanResult] = useState<string | null>(null);

  useEffect(() => {
    if (!authLoading && !user) router.replace("/login");
  }, [authLoading, user, router]);

  const handleScan = useCallback(async () => {
    setScanning(true);
    setScanResult(null);
    try {
      const res = await apiPost<{ message: string; processed: number }>("/reprocess-projects", {});
      setScanResult(res.message);
      if (res.processed > 0) refresh();
    } catch {
      setScanResult("Scan failed");
    } finally {
      setScanning(false);
    }
  }, [refresh]);

  if (authLoading || !user) return null;

  return (
    <div className="relative min-h-[calc(100vh-56px)]">
      {/* Ambient background */}
      <div className="ambient-mesh" />

      <div className="relative z-10 max-w-[1100px] mx-auto px-6 py-10 space-y-6 animate-page-enter">
        {/* Header row */}
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div className="space-y-1">
            <h1 className="font-heading text-3xl font-light tracking-tight shimmer-heading">
              Projects
            </h1>
            <p className="text-xs text-slate font-mono">
              {projects.length} project{projects.length !== 1 && "s"} assembled from your fragments
            </p>
          </div>
          {!modelFirst && !loading && !error && (
            <button
              type="button"
              onClick={handleScan}
              disabled={scanning || pending}
              className="inline-flex items-center gap-2 rounded-xl border border-black/15 px-3 py-2 text-sm disabled:opacity-50"
            >
              {scanning ? <Loader2 size={15} className="animate-spin" /> : <RefreshCw size={15} />}
              {scanning ? "Checking…" : "Check ungrouped fragments"}
            </button>
          )}
        </div>

        {scanResult && (
          <p role="status" className="text-sm text-gravel">
            {scanResult}
          </p>
        )}

        <div className="flex flex-wrap items-center gap-4 text-sm text-gravel">
          <Link className="underline underline-offset-4" href="/capture#library">
            ← Library
          </Link>
          {pending && (
            <p role="status">
              {modelFirst ? "Analyzing recordings…" : "Checking new fragments for connections…"}{" "}
              This list updates automatically.
            </p>
          )}
        </div>
        {error && (
          <p role="alert" className="text-sm text-red-600">
            {error}{" "}
            <button onClick={refresh} className="underline">
              Retry
            </button>
          </p>
        )}
        {loading ? (
          <div className="text-sm text-slate">Loading...</div>
        ) : error && projects.length === 0 ? null : projects.length === 0 ? (
          <div className="text-center py-20 space-y-3 animate-fade-in">
            <div
              className="mx-auto w-16 h-16 rounded-full flex items-center justify-center mb-4 morph-blob"
              style={{
                background:
                  "linear-gradient(135deg, rgba(160,181,235,0.3), rgba(255,148,115,0.15), rgba(226,193,97,0.1))",
              }}
            >
              <Layers size={24} className="text-gravel" />
            </div>
            <p className="text-sm text-gravel">No projects yet</p>
            <p className="text-xs text-slate max-w-[300px] mx-auto leading-relaxed">
              {modelFirst
                ? "Open Find what fits in the library. Audition two recordings and choose Create project to keep them together."
                : "Record a part or write a lyric in the Library. Related fragments form a project automatically. Other ideas stay in the Library for later."}
            </p>
          </div>
        ) : (
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
            {projects.map((p, i) => (
              <div
                key={p._id}
                className="animate-card-enter"
                style={{ animationDelay: `${Math.min(i, 5) * 40}ms` }}
              >
                <ProjectCard project={p} />
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
