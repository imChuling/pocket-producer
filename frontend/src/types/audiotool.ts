// Stable frontend contract types. Field names mirror backend/ranking/schemas.py
// and must not be renamed independently.

/**
 * LLM reading of the free-text intent, mirrored from ParsedIntent in
 * backend/ranking/schemas.py. Always user-reviewed before it ranks:
 * the UI renders it as removable chips and echoes back what survives.
 */
export type ParsedIntent = {
  tags: string[];
  roles: string[];
  bpm: number | null;
  key: string | null;
};

/** The session's first 10 s on the project's beat grid, built by /session-embed. */
export type SessionBeats = {
  bpm: number;
  beat_times: number[];
  beat_chroma: number[][];
  onsets: number[];
};

export type SessionFingerprint = {
  project_id: string;
  bpm: number | null;
  key: string | null;
  playhead_seconds: number;
  track_count: number;
  active_track_types: string[];
  recent_entity_ids: string[];
  text_intent: string;
  /** Tags of fragments inserted this session; context for the fusion ranker. */
  context_tags?: string[];
  /** Computed by /session-embed from the session's region audio; the browser copies them in. */
  region_audio_embeddings?: number[][] | null;
  /** 12-dim chroma per session region, from the same backend encode call. */
  region_chroma_vectors?: number[][] | null;
  /** User-approved LLM interpretation of text_intent; null degrades to raw text matching. */
  parsed_intent?: ParsedIntent | null;
  /** Beat-synchronous chroma and onsets; absent when the project tempo is unknown. */
  session_beats?: SessionBeats | null;
};

export type RecommendationEvent =
  | "preview"
  | "accept"
  | "reject"
  | "insert"
  | "undo";

export type RankEvidence = {
  code:
    | "tempo_match"
    | "key_match"
    | "track_gap"
    | "intent_match"
    | "novelty"
    | "recency"
    | "model_signal"
    | "role_gap_fill"
    | "harmonic_fit"
    | "timbral_match"
    | "tag_overlap"
    | "beat_harmony"
    | "beat_rhythm";
  label: string;
  contribution: number;
  /** Absolute measurement, distinct from the relative score contribution. */
  raw_value?: number | null;
};

export type RankedCandidate = {
  fragment_id: string;
  score: number;
  evidence: RankEvidence[];
  /** Signal vector behind the score, when the serving ranker exposes one. */
  signals?: number[] | null;
  signal_available?: boolean[] | null;
};

export type RankResponse = {
  request_id: string;
  model_id: string;
  fallback_used: boolean;
  candidates: RankedCandidate[];
  /** Names of the entries in each candidate's `signals`. */
  signal_names?: string[] | null;
};

export type AudiotoolStatus =
  | "idle"
  | "authorizing"
  | "connected"
  | "project-open"
  | "error";

export type ProjectSummary = {
  name: string;
  displayName: string;
};

/**
 * Structural ports over the parts of @audiotool/nexus we use.
 * Narrow on purpose: tests inject fakes, production adapts the real SDK.
 * OAuth tokens stay in this browser tab (lib/audiotool/client.ts copies them
 * once to build the samples client) and are never sent to the Pocket
 * Producer backend.
 */
export type NexusDocumentPort = {
  start: () => Promise<void>;
  stop: () => Promise<void>;
  /** Entity query surface of the real SyncedDocument; optional in fakes. */
  queryEntities?: unknown;
  dawUrl?: string;
};

export type NexusSamplesPort = {
  upload: (options: {
    file: Blob;
    displayName: string;
    bpm?: number;
  }) => Promise<{ name: string; uploaded: Promise<void | Error> } | Error>;
  download: (
    sample: string,
    options?: { format?: "flac" | "wav" | "mp3" | "preview" },
    signal?: AbortSignal,
  ) => Promise<Blob | Error>;
};

export type NexusClientPort = {
  userName: string;
  open: (project: string) => Promise<NexusDocumentPort>;
  listProjects: () => Promise<ProjectSummary[]>;
  samples?: NexusSamplesPort;
  logout?: () => void;
};

export type NexusAuthResult =
  | ({ status: "authenticated" } & NexusClientPort)
  | { status: "unauthenticated"; error?: Error };

/**
 * `interactive: false` means "use an existing session if there is one, but
 * never navigate the user away", used to finish the OAuth redirect on mount.
 */
export type NexusAuthorize = (options?: {
  interactive?: boolean;
}) => Promise<NexusAuthResult>;

export type AudiotoolControllerState = {
  status: AudiotoolStatus;
  userName: string | null;
  projects: ProjectSummary[];
  openProjectName: string | null;
  error: string | null;
};
