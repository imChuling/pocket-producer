import Link from "next/link";
import { ArrowRight } from "lucide-react";
import type { Project } from "@/types";

export function ProjectCard({ project }: { project: Project }) {
  const fragmentCount = (project.fragment_ids ?? []).length;
  const reasons = project.connection_reasons ?? [];

  return (
    <Link href={`/projects/${project._id}`} className="block cursor-pointer group">
      <div
        className="backdrop-blur-sm rounded-[24px] p-5 space-y-4 shadow-hairline card-3d gradient-border h-full flex flex-col"
        style={{
          background: "linear-gradient(135deg, rgba(255,255,255,0.8), rgba(160,181,235,0.04), rgba(255,255,255,0.7))",
        }}
      >
        <h3 className="font-heading text-xl font-light text-obsidian leading-snug break-words">
          {project.title}
        </h3>
        {/* Connection reason */}
        {reasons.length > 0 && (
          <p className="text-sm text-gravel leading-relaxed line-clamp-3">
            {reasons[reasons.length - 1]}
          </p>
        )}

        {/* Meta */}
        <div className="flex-1 space-y-2">
          <div className="text-xs text-gravel">
            <span>{fragmentCount} fragment{fragmentCount !== 1 && "s"}</span>
            {(project.sections ?? []).length > 0 && (
              <span> · {project.sections.join(" + ")}</span>
            )}
          </div>
          {project.next_action && (
            <p className="text-sm text-obsidian line-clamp-2">{project.next_action.action}</p>
          )}
        </div>

        {/* Footer hint */}
        <div className="flex items-center justify-end pt-1">
          <span className="text-[11px] text-slate flex items-center gap-1 opacity-0 group-hover:opacity-100 transition-opacity">
            Open <ArrowRight size={11} />
          </span>
        </div>
      </div>
    </Link>
  );
}
