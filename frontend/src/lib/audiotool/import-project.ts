// Import the audio samples of an open Audiotool project into the user's
// fragment library.
// - Each unique sample referenced by an audioRegion is downloaded with the
//   Nexus samples.download() API.
// - It is posted to the existing /api/ingest pipeline as a normal audio
//   fragment. Ingest, tagging, and CLAP embedding all take the standard path;
//   there is no import-specific backend surface.
// - A provenance note makes the fragment traceable to its source project.

import type { NexusDocumentPort, NexusSamplesPort } from "@/types/audiotool";

/** Start of the note on every fragment imported from Audiotool. The fragment card looks for it. */
export const AUDIOTOOL_PROVENANCE = "Imported from Audiotool";

type EntityLike = {
  id: string;
  entityType: string;
  fields: Record<string, { value: unknown } | undefined>;
};

type QueryPort = {
  ofTypes: (...types: string[]) => { get: () => EntityLike[] };
};

export type ProjectImportResult = {
  imported: number;
  failed: number;
  totalSamples: number;
};

// Matches the session-audio extraction cap and stays under the backend's
// 60/minute ingest rate limit.
const MAX_IMPORT_SAMPLES = 8;

export function listImportableSampleNames(
  document: NexusDocumentPort,
): string[] {
  const query = document.queryEntities as QueryPort | undefined;
  if (!query) return [];

  const regions = query.ofTypes("audioRegion").get();
  if (regions.length === 0) return [];

  const sampleNameById = new Map<string, string>();
  for (const entity of query.ofTypes("sample").get()) {
    const name = entity.fields.sampleName?.value;
    if (typeof name === "string" && name) {
      sampleNameById.set(entity.id, name);
    }
  }

  const seen = new Set<string>();
  const uniqueSampleNames: string[] = [];
  for (const region of regions) {
    const raw = region.fields.sample?.value;
    const sampleRef =
      typeof raw === "string"
        ? raw
        : typeof (raw as { entityId?: unknown })?.entityId === "string"
          ? (raw as { entityId: string }).entityId
          : null;
    if (!sampleRef) continue;
    const sampleName = sampleNameById.get(sampleRef);
    if (!sampleName || seen.has(sampleName)) continue;
    seen.add(sampleName);
    uniqueSampleNames.push(sampleName);
    if (uniqueSampleNames.length >= MAX_IMPORT_SAMPLES) break;
  }
  return uniqueSampleNames;
}

export type ImportOptions = {
  projectDisplayName: string;
  getAuthToken: () => Promise<string>;
  onProgress?: (done: number, total: number) => void;
  signal?: AbortSignal;
  alreadyImported?: ReadonlySet<string>;
  onImported?: (sampleName: string) => void;
};

export async function importProjectAsFragments(
  document: NexusDocumentPort,
  samplesApi: { download: NexusSamplesPort["download"] },
  options: ImportOptions,
): Promise<ProjectImportResult> {
  const sampleNames = listImportableSampleNames(document).filter(
    (name) => !options.alreadyImported?.has(name),
  );
  if (sampleNames.length === 0) {
    return { imported: 0, failed: 0, totalSamples: 0 };
  }

  const sleep = (ms: number) =>
    new Promise<void>((resolve) => setTimeout(resolve, ms));

  // A project with many samples can outrun the per-user ingest rate limit.
  // postWithRetry honors Retry-After (or backs off) before it counts a sample
  // as failed.
  const MAX_RETRY_AFTER_SECONDS = 60;

  async function postWithRetry(
    url: string,
    body: FormData,
    opts: ImportOptions,
    attempts = 4,
  ): Promise<Response> {
    let response: Response | null = null;
    for (let attempt = 0; attempt < attempts; attempt++) {
      opts.signal?.throwIfAborted();
      const token = await opts.getAuthToken();
      response = await fetch(url, {
        method: "POST",
        headers: { Authorization: `Bearer ${token}` },
        body,
        signal: opts.signal,
      });
      // 429 and 503 usually mean the request was turned away before it ran
      // (a 503 can also come from an instance that died mid-request). Other
      // 5xx may come from a proxy timeout while the upload is still being
      // processed, and a retry would ingest the sample twice.
      const retryable = response.status === 429 || response.status === 503;
      if (!retryable || attempt === attempts - 1) return response;
      const retryAfter = Number(response.headers.get("Retry-After"));
      // A Retry-After over a minute comes from the daily allowance, not the
      // per-minute rate limit. Waiting it out would hang the import for an
      // hour per sample, so the sample is reported as failed.
      if (Number.isFinite(retryAfter) && retryAfter > MAX_RETRY_AFTER_SECONDS) return response;
      const waitMs = Number.isFinite(retryAfter) && retryAfter > 0
        ? retryAfter * 1000
        : 2000 * 2 ** attempt;
      opts.signal?.throwIfAborted();
      await sleep(waitMs);
    }
    return response as Response;
  }

  let imported = 0;
  let failed = 0;
  for (const name of sampleNames) {
    options.signal?.throwIfAborted();
    try {
      const blob = await samplesApi.download(name, { format: "wav" }, options.signal);
      if (blob instanceof Error) {
        throw blob;
      }
      const shortName = name.replace(/\//g, "_");
      const wavBlob =
        blob.type === "audio/wav" ? blob : new Blob([blob], { type: "audio/wav" });
      const formData = new FormData();
      formData.append("file", wavBlob, `${shortName}.wav`);
      formData.append(
        "text",
        `${AUDIOTOOL_PROVENANCE} project "${options.projectDisplayName}" ` +
          `(sample ${shortName}).`,
      );
      const response = await postWithRetry("/api/ingest", formData, options);
      if (response.ok) {
        imported++;
        options.onImported?.(name);
      } else {
        failed++;
      }
    } catch (cause) {
      if (options.signal?.aborted) throw cause;
      failed++;
    }
    options.onProgress?.(imported + failed, sampleNames.length);
  }

  return { imported, failed, totalSamples: sampleNames.length };
}
