import type { Fragment } from "@/types";

/** True while the server is still working on the fragment's analysis. */
export function isAnalysisRunning(fragment: Fragment): boolean {
  if (fragment.grouping_pending) return true;
  return (
    fragment.status === "processing" &&
    !fragment.analysis_stalled &&
    fragment.pipeline_step !== "done" &&
    fragment.pipeline_step !== "error"
  );
}
