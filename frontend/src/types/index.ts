export interface EditHistoryEntry {
  id: string;
  text: string;
  edited_at: string;
}

export interface FragmentComment {
  id: string;
  text: string;
  created_at: string;
}

export interface Fragment {
  model_first?: boolean;
  sketch_enabled?: boolean;
  role_hint?: string | null;
  _id: string;
  user_id: string;
  type: "audio" | "text";
  pipeline_step?: string;
  status?: "processing" | "ready" | "error" | "timeout";
  /** Set by the server when an analysis stopped without reporting a result. */
  analysis_stalled?: boolean;
  grouping_pending?: boolean;
  title?: string;
  text?: string;
  raw_text?: string;
  audio_url?: string;
  tags: string[];
  emotions: string[];
  themes: string[];
  style?: string[];
  structure_hint?: string;
  potential?: "high" | "medium" | "low";
  key?: string;
  bpm?: number;
  embedding?: number[];
  suggestion?: string;
  project_id?: string;
  project_title?: string;
  connection_reason?: string;
  connection_types?: string[];
  agent_narrative?: string;
  notes?: string;
  comments?: FragmentComment[];
  user_edited_fields?: string[];
  agent_result?: string;
  edit_history?: EditHistoryEntry[];
  audio_features?: {
    duration_sec?: number;
    tempo_bpm?: number;
    rhythm?: {
      tracker_bpm: number | null;
      reason?: "timing_varies" | "partial_grid" | "possible_half_time" | "steady_subdivisions";
      alternate_bpm?: number;
      subdivision?: number;
      pulse_bpm: number | null;
      confidence: "high" | "medium" | "ambiguous" | "low";
    };
    pitch_evidence?: {
      pitch_classes: string[];
      intervals: number[];
      repetition: boolean;
      preview_sec: number;
    };
  };
  upload?: { duration_sec?: number };
  created_at: string;
}

export interface ScoreBreakdown {
  richness: number;
  structure_completeness: number;
  emotional_coherence: number;
  freshness: number;
}

export interface NextAction {
  action: string;
  estimated_time?: string;
}

export interface Project {
  audiotool_project_id?: string;
  _id: string;
  user_id: string;
  title: string;
  rescue_score: number | null;
  score_breakdown?: ScoreBreakdown;
  next_action?: NextAction;
  fragment_ids: string[];
  sections: string[];
  connection_reasons?: string[];
  connection_types?: string[];
  last_activity_at: string;
  created_at: string;
}

export type PairEdit = {
  semitones: number;
  offset_ms: number;
  drift_ms?: number[];
};

export type PairMix = {
  arrangement?: "layer" | "answer";
  left: string;
  right: string;
  balance: number;
  offset_ms: number;
  semitones?: number;
  drift_ms?: number[] | null;
  follow_drift?: boolean;
  loop: boolean;
  revision: number;
};

export interface ProjectDetail extends Project {
  mix?: PairMix;
  fragments: Fragment[];
}

export interface DNAData {
  user_id: string;
  emotions: Record<string, number>;
  themes: Record<string, number>;
  hourly_distribution: Record<string, number>;
  total_fragments: number;
  total_projects: number;
  dominant_emotion?: string;
  top_styles?: { _id: string; count: number }[];
  structure_distribution?: { _id: string; count: number }[];
  emotion_timeline?: { week: string; emotions: Record<string, number> }[];
  peak_hours?: string;
  updated_at: string;
}

export interface NetworkNode {
  id: string;
  title: string;
  type: "audio" | "text";
  emotions: string[];
  project_id?: string;
  project_title?: string;
}

export interface NetworkEdge {
  source: string;
  target: string;
  project_id: string;
  project_title: string;
}

export interface NetworkData {
  nodes: NetworkNode[];
  edges: NetworkEdge[];
}

export interface Notification {
  _id: string;
  type: "resurrect";
  new_fragment_id: string;
  new_fragment_title?: string;
  sleeping_project_id: string;
  sleeping_project_title?: string;
  similarity_score: number;
  message?: string;
  created_at: string;
  read: boolean;
}
