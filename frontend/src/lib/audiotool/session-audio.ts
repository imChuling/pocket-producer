// Analyze up to eight unique Nexus samples. Beat Fit only needs the session
// grid; the full path also returns CLAP embeddings and per-sample chroma.

import { downloadSamples } from "./download-samples";
import { audioWarming } from "../model-warmup";
import type { NexusDocumentPort, NexusSamplesPort, SessionBeats } from "@/types/audiotool";

type EntityLike = {
  id: string;
  entityType: string;
  fields: Record<string, { value?: unknown; fields?: Record<string, { value?: unknown }> } | undefined>;
};

/** Nexus timeline resolution: ticks in one quarter-note beat. */
const TICKS_PER_BEAT = 3840;

export type RegionPlacement = { start_beats: number; duration_beats: number | null };

/** Where a region sits on the timeline, in beats from zero; null if unreadable. */
function regionPlacement(region: EntityLike): RegionPlacement | null {
  const span = region.fields.region?.fields;
  const start = span?.positionTicks?.value;
  const duration = span?.durationTicks?.value;
  if (typeof start !== "number" || !Number.isFinite(start) || start < 0) return null;
  return {
    start_beats: start / TICKS_PER_BEAT,
    duration_beats:
      typeof duration === "number" && duration > 0 ? duration / TICKS_PER_BEAT : null,
  };
}

type QueryPort = {
  ofTypes: (...types: string[]) => { get: () => EntityLike[] };
};

export type SessionAudioResult = {
  embeddings: number[][];
  /** 12-dim chroma per encoded sample, aligned with `embeddings`. */
  chroma: number[][];
  sampleCount: number;
  encodedCount?: number;
  /** Samples that could not be downloaded from Audiotool. */
  failedCount: number;
  /** Samples the backend could not decode or encode, with its reason. */
  encodeFailures: { file: string; reason: string }[];
  timedOut: boolean;
  /** Set when the backend refused outright (e.g. CLAP disabled, HTTP 503). */
  backendError: string | null;
  /** Why the project supplied no audio usable for the selected ranker. */
  selectionNote?: string;
  /** The session on its beat grid; null without a project tempo or region positions. */
  sessionBeats: SessionBeats | null;
};

const EMPTY: SessionAudioResult = {
  embeddings: [],
  chroma: [],
  sampleCount: 0,
  failedCount: 0,
  encodeFailures: [],
  timedOut: false,
  backendError: null,
  sessionBeats: null,
};

const MAX_SAMPLES = 8;
// Matches ranking/beat_sync.py: only whole beats in the opening ten seconds.
const BEAT_WINDOW_SECONDS = 10;

/**
 * Rankers that never read the session's audio, chroma, or beat grid.
 * - For these, no session sample is downloaded or sent to the backend.
 * - Every other id gets session audio, including ids added later, so a new
 *   audio ranker is not silently starved.
 */
const RANKERS_WITHOUT_SESSION_AUDIO = new Set([
  "rules-v1",
  "recency-v1",
  "text-only-v1",
  "audio-cosine-v1",
]);

export function needsSessionAudio(modelId: string): boolean {
  return !RANKERS_WITHOUT_SESSION_AUDIO.has(modelId);
}

/**
 * Results keyed by the project tempo and by each sample's name and
 * placements (see cacheKey in extractSessionAudio).
 * - An unchanged session reuses its result, so its samples (up to eight) are
 *   not downloaded and re-encoded on every request.
 * - Repeats do not spend `/session-embed`'s 10/min allowance.
 */
export type SessionAudioCache = Map<string, SessionAudioResult>;

const CACHE_MAX_ENTRIES = 8;

export async function extractSessionAudio(
  document: NexusDocumentPort,
  samplesApi: { download: NexusSamplesPort["download"] },
  options: {
    backendUrl: string;
    authToken: string;
    signal?: AbortSignal;
    onProgress?: (message: string) => void;
    cache?: SessionAudioCache;
    modelId?: string;
    /** Project tempo; with it the backend places regions on the beat grid. */
    bpm?: number | null;
  },
): Promise<SessionAudioResult> {
  const query = document.queryEntities as QueryPort | undefined;
  if (!query) {
    console.info("[session-audio] document has no queryEntities port");
    return { ...EMPTY };
  }

  const regions = query.ofTypes("audioRegion").get();
  if (regions.length === 0) {
    console.info("[session-audio] no audioRegion entities in document");
    return { ...EMPTY };
  }

  const bpm =
    typeof options.bpm === "number" && Number.isFinite(options.bpm) && options.bpm > 0
      ? options.bpm
      : null;

  let endBeat: number | null = null;
  const beatsOnly = options.modelId === "beat-fit-v1";
  if (beatsOnly) {
    if (bpm === null || bpm < 20 || bpm > 360) {
      return { ...EMPTY, selectionNote: "Beat Fit needs a project tempo between 20 and 360 BPM." };
    }
    endBeat = Math.floor(BEAT_WINDOW_SECONDS * bpm / 60 + 1e-9);
  }

  // Each audioRegion references a sample entity via the `sample` field.
  // The sample entity's `sampleName` field is the `samples/{uuid}` resource name.
  const sampleEntities = query.ofTypes("sample").get();
  const sampleNameById = new Map<string, string>();
  for (const entity of sampleEntities) {
    const name = entity.fields.sampleName?.value;
    if (typeof name === "string" && name) {
      sampleNameById.set(entity.id, name);
    }
  }

  const seen = new Set<string>();
  const uniqueSampleNames: string[] = [];
  const placementsBySample = new Map<string, RegionPlacement[]>();
  for (const region of regions) {
    // The live Nexus SDK returns entity references as objects
    // ({ entityId, entityType }); older fixtures use plain string ids.
    const raw = region.fields.sample?.value;
    const sampleRef =
      typeof raw === "string"
        ? raw
        : typeof (raw as { entityId?: unknown })?.entityId === "string"
          ? (raw as { entityId: string }).entityId
          : null;
    if (!sampleRef) continue;
    const sampleName = sampleNameById.get(sampleRef);
    if (!sampleName) continue;
    const placement = regionPlacement(region);
    if (endBeat !== null && (!placement || placement.start_beats >= endBeat)) continue;
    if (placement) {
      const list = placementsBySample.get(sampleName) ?? [];
      list.push(placement);
      placementsBySample.set(sampleName, list);
    }
    if (seen.has(sampleName)) continue;
    if (uniqueSampleNames.length >= MAX_SAMPLES) continue;
    seen.add(sampleName);
    uniqueSampleNames.push(sampleName);
  }
  if (uniqueSampleNames.length === 0) {
    if (endBeat !== null) {
      return { ...EMPTY, selectionNote: "Beat Fit found no sample placed on the opening beat grid." };
    }
    return { ...EMPTY };
  }

  // Cache key:
  // - Moving a region or changing the tempo changes the beat data and leaves
  //   the vectors alone. Both live in one result, so either change
  //   invalidates it.
  // - Each sample keeps its own placements in the key. Sorting the names on
  //   their own would let two samples swap positions and still hit the old
  //   beat data.
  const gridKey = JSON.stringify([
    bpm,
    [...uniqueSampleNames]
      .sort()
      .map((name) => [name, placementsBySample.get(name) ?? []]),
  ]);
  // A full encode can satisfy a grid-only request, never the reverse.
  const cacheKey = beatsOnly ? "beats:" + gridKey : gridKey;
  if (beatsOnly) {
    const full = options.cache?.get(gridKey);
    if (full?.sessionBeats) return { ...full, embeddings: [], chroma: [] };
  }
  const cached = options.cache?.get(cacheKey);
  if (cached) {
    return {
      ...cached,
      embeddings: cached.embeddings.map((v) => [...v]),
      chroma: cached.chroma.map((v) => [...v]),
    };
  }

  // Cached results and grid-only analysis remain usable during a cold start.
  if (!beatsOnly && audioWarming()) {
    return {
      ...EMPTY,
      sampleCount: uniqueSampleNames.length,
      backendError: "The audio model is warming up. Try again shortly.",
    };
  }

  const files = await downloadSamples(samplesApi, uniqueSampleNames, options.signal, (done) =>
    options.onProgress?.(`Loading session samples (${done}/${uniqueSampleNames.length})…`),
  );
  options.signal?.throwIfAborted();
  const failedCount = uniqueSampleNames.length - files.length;
  if (!files.length) return { ...EMPTY, failedCount };

  const formData = new FormData();
  for (const { name, blob } of files) {
    formData.append("files", blob, `${name.replace(/\//g, "_")}.wav`);
  }
  if (beatsOnly) formData.append("beats_only", "true");
  if (bpm !== null) {
    formData.append("bpm", String(bpm));
    formData.append(
      "placements",
      JSON.stringify(files.map(({ name }) => placementsBySample.get(name) ?? [])),
    );
  }

  options.onProgress?.(beatsOnly ? "Analyzing the opening beats…" : "Analyzing session audio…");
  const response = await fetch(options.backendUrl, {
    method: "POST",
    headers: { Authorization: `Bearer ${options.authToken}` },
    body: formData,
    signal: options.signal,
  });

  if (!response.ok) {
    let detail = `HTTP ${response.status}`;
    try {
      const body = (await response.json()) as { detail?: unknown };
      if (typeof body.detail === "string") detail = body.detail;
    } catch {
      // No JSON detail: keep the HTTP status.
    }
    return { ...EMPTY, sampleCount: files.length, failedCount, backendError: detail };
  }

  const data = (await response.json()) as {
    embeddings: number[][];
    chroma?: number[][];
    encoded?: number;
    failed?: { file: string; reason: string }[];
    timed_out?: boolean;
    session_beats?: SessionBeats | null;
  };
  const result: SessionAudioResult = {
    embeddings: data.embeddings,
    chroma: data.chroma ?? [],
    encodedCount: data.encoded ?? data.embeddings.length,
    sampleCount: files.length,
    failedCount,
    encodeFailures: data.failed ?? [],
    timedOut: data.timed_out ?? false,
    backendError: null,
    sessionBeats: data.session_beats ?? null,
  };
  // Cache only a complete, successful encode. A partial one should be
  // retried next time.
  if (
    options.cache &&
    (beatsOnly ? result.sessionBeats !== null : result.embeddings.length > 0) &&
    failedCount === 0 &&
    result.encodeFailures.length === 0 &&
    !result.timedOut
  ) {
    if (options.cache.size >= CACHE_MAX_ENTRIES) {
      const oldest = options.cache.keys().next().value;
      if (oldest !== undefined) options.cache.delete(oldest);
    }
    options.cache.set(cacheKey, result);
  }
  return result;
}

/** One-line explanation of why session audio may be missing, for the UI. */
export function describeSessionAudio(result: SessionAudioResult): string | null {
  if (result.selectionNote) return result.selectionNote;
  if (result.backendError) return `Session audio unavailable: ${result.backendError}`;
  const parts: string[] = [];
  if (result.failedCount > 0) parts.push(`${result.failedCount} could not be downloaded`);
  if (result.encodeFailures.length > 0) parts.push(`${result.encodeFailures.length} could not be encoded`);
  if (result.timedOut) parts.push("encoding timed out");
  if (result.embeddings.length === 0 && result.sampleCount === 0 && parts.length === 0) {
    return "No audio regions in this session; audio-based rankers fall back to rules.";
  }
  if (parts.length === 0) return null;
  return `${result.encodedCount ?? result.embeddings.length}/${result.sampleCount + result.failedCount} session samples encoded (${parts.join(", ")}).`;
}
