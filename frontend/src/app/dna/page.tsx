"use client";

import { useState, useEffect, useRef } from "react";
import { useRouter } from "next/navigation";
import { Flame, Music2, Sparkles, Layers } from "lucide-react";
import { useAuth } from "@/hooks/use-auth";
import { apiFetch } from "@/lib/api";
import { EmotionRadar } from "@/components/emotion-radar";
import { FragmentNetwork } from "@/components/fragment-network";
import { StyleBubbles } from "@/components/style-bubbles";
import { ThemeBar } from "@/components/theme-bar";
import { HourlyHeatmap } from "@/components/hourly-heatmap";
import type { DNAData } from "@/types";
import { easeOutCubic } from "@/lib/format";

const STRUCTURE_COLORS = ["#a0b5eb", "#d4a06a", "#c4a44e", "#8fa3d0", "#b8c8e8", "#96a8c8"];

function StructureDonut({ structures }: { structures: { _id: string; count: number }[] }) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const total = structures.reduce((sum, s) => sum + s.count, 0);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas || structures.length === 0) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    const dpr = window.devicePixelRatio || 1;
    const size = 160;
    canvas.width = size * dpr;
    canvas.height = size * dpr;
    canvas.style.width = `${size}px`;
    canvas.style.height = `${size}px`;
    ctx.scale(dpr, dpr);

    const cx = size / 2;
    const cy = size / 2;
    const outerR = 68;
    const innerR = 42;
    let progress = 0;
    let rafId = 0;
    const duration = 45;

    function draw() {
      progress = Math.min(progress + 1, duration);
      const t = easeOutCubic(progress / duration);
      ctx!.clearRect(0, 0, size, size);

      let startAngle = -Math.PI / 2;
      const gap = 0.04;

      structures.forEach((s, i) => {
        const sweep = ((s.count / total) * Math.PI * 2 - gap) * t;
        const endAngle = startAngle + sweep;
        const color = STRUCTURE_COLORS[i % STRUCTURE_COLORS.length];

        // Shadow / glow
        ctx!.shadowColor = color;
        ctx!.shadowBlur = 6;

        ctx!.beginPath();
        ctx!.arc(cx, cy, outerR, startAngle, endAngle);
        ctx!.arc(cx, cy, innerR, endAngle, startAngle, true);
        ctx!.closePath();
        ctx!.fillStyle = color;
        ctx!.globalAlpha = 0.85;
        ctx!.fill();
        ctx!.globalAlpha = 1;
        ctx!.shadowBlur = 0;

        startAngle = endAngle + gap;
      });

      // Center
      ctx!.beginPath();
      ctx!.arc(cx, cy, innerR - 2, 0, Math.PI * 2);
      ctx!.fillStyle = "rgba(255,255,255,0.85)";
      ctx!.fill();

      ctx!.font = "22px var(--font-cormorant, Georgia)";
      ctx!.fillStyle = "#000000";
      ctx!.textAlign = "center";
      ctx!.textBaseline = "middle";
      ctx!.fillText(String(total), cx, cy - 4);
      ctx!.font = "8px var(--font-ibm-plex-mono, monospace)";
      ctx!.fillStyle = "#a59f97";
      ctx!.fillText("parts", cx, cy + 11);

      if (progress < duration) {
        rafId = requestAnimationFrame(draw);
      }
    }

    rafId = requestAnimationFrame(draw);
    return () => cancelAnimationFrame(rafId);
  }, [structures, total]);

  return (
    <div className="flex flex-col items-center gap-4">
      <canvas ref={canvasRef} className="flex-shrink-0" />
      <div className="space-y-2 w-full">
        {structures.slice(0, 5).map((seg, i) => {
          const pct = Math.round((seg.count / total) * 100);
          return (
            <div key={seg._id} className="flex items-center gap-2 animate-card-enter" style={{ animationDelay: `${i * 60}ms` }}>
              <div
                className="w-3 h-3 rounded-[4px] flex-shrink-0"
                style={{ background: STRUCTURE_COLORS[i % STRUCTURE_COLORS.length] }}
              />
              <span className="text-xs text-gravel flex-1 truncate">
                {seg._id.replace("_candidate", "").replace("_", " ")}
              </span>
              <span className="font-mono text-[11px] text-slate font-medium">
                {pct}%
              </span>
            </div>
          );
        })}
      </div>
    </div>
  );
}

function StatsRow({ dna }: { dna: DNAData }) {
  const emotionCount = Object.keys(dna.emotions ?? {}).length;
  const themeCount = Object.keys(dna.themes ?? {}).length;
  const stats = [
    { value: dna.total_fragments ?? 0, label: "Fragments", icon: Music2, gradient: "linear-gradient(135deg, #a0b5eb40, #6366f120)" },
    { value: dna.total_projects ?? 0, label: "Projects", icon: Layers, gradient: "linear-gradient(135deg, #ffa77340, #e0603020)" },
    { value: emotionCount, label: "Emotion tags", icon: Flame, gradient: "linear-gradient(135deg, #e2c16140, #d4940a20)" },
    { value: themeCount, label: "Themes", icon: Sparkles, gradient: "linear-gradient(135deg, #34d39940, #05966920)" },
  ];

  return (
    <div className="grid grid-cols-2 lg:grid-cols-4 gap-2.5">
      {stats.map(({ value, label, icon: Icon, gradient }, i) => (
        <div
          key={label}
          className="rounded-[16px] p-3.5 text-center space-y-1 animate-card-enter"
          style={{ background: gradient, animationDelay: `${i * 60}ms` }}
        >
          <Icon size={15} className="text-gravel mx-auto" />
          <p className="font-heading text-xl font-light text-obsidian tracking-tight animate-count-up" style={{ animationDelay: `${200 + i * 80}ms` }}>
            {value}
          </p>
          <p className="font-mono text-[9px] text-slate uppercase tracking-[0.12em]">{label}</p>
        </div>
      ))}
    </div>
  );
}

export default function DNAPage() {
  const { user, loading: authLoading } = useAuth();
  const router = useRouter();
  const [dna, setDna] = useState<DNAData | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);

  useEffect(() => {
    if (!authLoading && !user) router.replace("/login");
  }, [authLoading, user, router]);

  useEffect(() => {
    if (!user) return;
    apiFetch<Record<string, unknown>>("/dna")
      .then((data) => {
        if (data && data.emotions) {
          setDna(data as unknown as DNAData);
        }
      })
      .catch(() => setLoadError("Could not load your library stats."))
      .finally(() => setLoading(false));
  }, [user]);

  if (authLoading || !user) return null;

  if (loading) {
    return <div className="py-8 text-sm text-slate">Loading...</div>;
  }

  if (!dna) {
    return (
      <div className="relative min-h-[calc(100vh-56px)]">
        <div className="ambient-mesh" />
        <div className="relative z-10 max-w-[1100px] mx-auto px-6 py-12 space-y-4 animate-page-enter">
          <h1 className="font-heading text-3xl font-light tracking-tight shimmer-heading">
            Library stats
          </h1>
          <div className="flex flex-col items-center py-16 space-y-6">
            <div
              className="w-32 h-32 morph-blob opacity-50"
              style={{
                background: "linear-gradient(135deg, rgba(160,181,235,0.4), rgba(255,148,115,0.2), rgba(226,193,97,0.2))",
              }}
            />
            <p role={loadError ? "alert" : undefined} className="text-sm text-gravel text-center">
              {loadError ?? "Not enough data yet. Keep capturing fragments!"}
            </p>
          </div>
        </div>
      </div>
    );
  }

  const emotions = dna.emotions ?? {};
  const themes = dna.themes ?? {};
  const hours = dna.hourly_distribution ?? {};
  const styles = dna.top_styles ?? [];
  const structures = dna.structure_distribution ?? [];

  return (
    <div className="relative min-h-[calc(100vh-56px)]">
      {/* Ambient background */}
      <div className="ambient-mesh" />

      {/* Decorative morph blob */}
      <div className="fixed top-1/4 left-1/2 -translate-x-1/2 -translate-y-1/2 pointer-events-none z-0">
        <div
          className="w-[450px] h-[450px] morph-blob opacity-12"
          style={{
            background: "linear-gradient(135deg, rgba(160,181,235,0.6), rgba(255,148,115,0.35), rgba(226,193,97,0.25))",
          }}
        />
      </div>

      <div className="relative z-10 max-w-[1100px] mx-auto px-6 py-10 space-y-6 animate-page-enter">
        <div className="space-y-1">
          <h1 className="font-heading text-3xl font-light tracking-tight shimmer-heading">
            Library stats
          </h1>
          <p className="text-xs text-slate font-mono">
            Last updated {dna.updated_at ? new Date(dna.updated_at).toLocaleDateString("en-US", { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" }) : "n/a"}
          </p>
        </div>

        <StatsRow dna={dna} />
        <p className="text-sm leading-relaxed text-gravel">
          Each dot represents a fragment. Lines connect fragments that share a project.
          Tag counts reflect the descriptions saved in your Library.
        </p>

        {/* Network + Style Bubbles: side by side */}
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          <section className="space-y-3 animate-card-enter" style={{ animationDelay: "240ms" }}>
            <span className="font-mono text-[11px] font-medium uppercase tracking-[0.2em] text-slate">
              Fragment Network
            </span>
            <div className="bg-white/50 backdrop-blur-sm rounded-[24px] p-3 shadow-hairline overflow-hidden h-full">
              <FragmentNetwork />
            </div>
          </section>

          {styles.length > 0 && (
            <section className="space-y-3 animate-card-enter" style={{ animationDelay: "280ms" }}>
              <span className="font-mono text-[11px] font-medium uppercase tracking-[0.2em] text-slate">
                Style tags
              </span>
              <div className="bg-white/50 backdrop-blur-sm rounded-[24px] p-3 shadow-hairline h-full">
                <StyleBubbles styles={styles} />
              </div>
            </section>
          )}
        </div>

        {/* Bento grid: 2-column layout for visualizations */}
        <div className="grid grid-cols-1 md:grid-cols-2 gap-x-4 gap-y-12 mt-12">
          {/* Emotion Radar */}
          {Object.keys(emotions).length >= 3 && (
            <section className="space-y-3 animate-card-enter" style={{ animationDelay: "300ms" }}>
              <span className="font-mono text-[11px] font-medium uppercase tracking-[0.2em] text-slate">
                Emotion tags
              </span>
              <div className="bg-white/50 backdrop-blur-sm rounded-[24px] p-3 shadow-hairline h-full flex items-center justify-center">
                <EmotionRadar emotions={emotions} />
              </div>
            </section>
          )}

          {/* Themes */}
          {Object.keys(themes).length > 0 && (
            <section className="space-y-3 animate-card-enter" style={{ animationDelay: "360ms" }}>
              <span className="font-mono text-[11px] font-medium uppercase tracking-[0.2em] text-slate">
                Top Themes
              </span>
              <div className="bg-white/50 backdrop-blur-sm rounded-[24px] px-6 py-3 shadow-hairline h-full flex items-center">
                <div className="w-full">
                  <ThemeBar themes={themes} />
                </div>
              </div>
            </section>
          )}

          {/* Structure Distribution */}
          {structures.length > 0 && (
            <section className="space-y-3 animate-card-enter" style={{ animationDelay: "420ms" }}>
              <span className="font-mono text-[11px] font-medium uppercase tracking-[0.2em] text-slate">
                Section tags
              </span>
              <div className="bg-white/50 backdrop-blur-sm rounded-[24px] p-6 shadow-hairline h-full">
                <StructureDonut structures={structures} />
              </div>
            </section>
          )}

          {/* Capture hours */}
          {Object.keys(hours).length > 0 && (
            <section className="space-y-3 animate-card-enter" style={{ animationDelay: "480ms" }}>
              <span className="font-mono text-[11px] font-medium uppercase tracking-[0.2em] text-slate">
                Capture hours
              </span>
              <div className="bg-white/50 backdrop-blur-sm rounded-[24px] p-6 shadow-hairline h-full">
                <HourlyHeatmap distribution={hours} />
              </div>
            </section>
          )}
        </div>
      </div>
    </div>
  );
}

