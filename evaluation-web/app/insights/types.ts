export type RunStatus =
  | "queued"
  | "syncing"
  | "awaiting_cloud_topics"
  | "normalizing"
  | "projecting_if_needed"
  | "topics_ready"
  | "generating_report"
  | "completed"
  | "partial_failed"
  | "failed";

export type CanonicalFacet = "intent" | "sentiment" | "outcome" | "issues";

export type RunRecord = {
  run_id: string;
  analysis_type: string;
  status: RunStatus;
  progress_message: string;
  from_timestamp: string;
  to_timestamp: string;
  agent_id: string | null;
  environment: string | null;
  project_id: string | null;
  total_traces: number;
  analyzed_traces: number;
  unassigned_traces: number;
  failed_traces: number;
  has_topics: boolean;
  has_report: boolean;
  report_status: "pending" | "running" | "completed" | "failed" | "skipped";
  error_code: string | null;
  error_message: string | null;
  warnings: string[];
  created_at: string;
  started_at: string | null;
  completed_at: string | null;
  updated_at: string;
};

export type TopicItem = {
  topic_id: string;
  label: string;
  description: string;
  trace_count: number;
  ratio: number;
  representative_trace_ids: string[];
  representative_summaries: { trace_id: string; summary: string }[];
  cloud_trace_count: number | null;
};

export type ScatterPoint = {
  trace_id: string;
  topic_id: string | null;
  topic_label: string;
  x: number;
  y: number;
  summary_excerpt: string;
  timestamp: string | null;
  status: string;
};

export type ProjectionMeta = {
  coordinate_source: "native" | "local_umap" | "unavailable";
  reason: string;
  embedding_provider: string | null;
  embedding_model: string | null;
  umap_n_neighbors: number | null;
  umap_random_seed: number | null;
  input_hash: string | null;
  total_points: number;
  displayed_points: number;
  sampled: boolean;
};

export type FacetResult = {
  run_id: string;
  map_id: string | null;
  facet: string;
  fetched_at: string;
  from_timestamp: string;
  to_timestamp: string;
  valid_trace_count: number;
  assigned_trace_count: number;
  unassigned_trace_count: number;
  missing_count: number;
  denominator_note: string;
  scope_note: string;
  status_breakdown: Record<string, number>;
  topics: TopicItem[];
  points: ScatterPoint[];
  coordinate_source: "native" | "local_umap" | "unavailable";
  projection: ProjectionMeta;
  status: "ready" | "awaiting_cloud_topics" | "empty" | "partial" | "failed";
};

export type TopicsResponse = {
  run_id: string;
  status: RunStatus;
  ready: boolean;
  message?: string;
  project_id?: string | null;
  langfuse_base_url?: string;
  cloud_topics_configured?: boolean;
  native_coordinates_available?: boolean;
  warnings?: string[];
  facets: Record<string, FacetResult>;
};

export type TopicTraceItem = {
  trace_id: string;
  topic_id: string | null;
  topic_label: string | null;
  facet: string;
  status: string;
  timestamp: string;
  environment: string | null;
  trace_name: string | null;
  summary_anonymized: string | null;
  pii_redacted: boolean;
};

export type PaginatedTopicTraces = {
  run_id: string;
  topic_id: string;
  facet: string | null;
  total: number;
  page: number;
  limit: number;
  items: TopicTraceItem[];
};

export type TraceDetail = {
  run_id: string;
  trace_id: string;
  environment: string | null;
  trace_name: string | null;
  timestamp: string;
  facets: {
    facet: string;
    status: string;
    topic_id: string | null;
    topic_label: string | null;
    summary_anonymized: string | null;
    pii_redacted: boolean;
  }[];
};

export type RecommendationItem = {
  category: "system_prompt" | "new_tool" | "harness";
  title: string;
  priority: "high" | "medium" | "low";
  current_behavior: string;
  proposed_change: string;
  reason: string;
  affected_trace_count: number;
  evidence_topic_ids: string[];
  evidence_trace_ids: string[];
  expected_effect: string;
  validation_method: string;
  confidence: "high" | "medium" | "low";
  verified_trace_count: number | null;
  evidence_verified: boolean;
  verification_notes: string[];
};

export type InsightsReport = {
  run_id: string;
  status: "completed" | "partial" | "failed";
  model: string;
  generated_at: string;
  summary: {
    executive_summary: string;
    intent_trends: string[];
    sentiment_trends: string[];
    outcome_trends: string[];
    key_issues: { topic_id?: string; label?: string; count?: number; note?: string }[];
    limitations: string[];
  };
  recommendations: RecommendationItem[];
  config_snapshot_at: string | null;
  config_drift_note: string | null;
  tool_calls_used: number;
  iterations_used: number;
  warnings: string[];
};

export type ReportResponse = {
  run_id: string;
  run_status: RunStatus;
  report_status: "pending" | "running" | "completed" | "failed" | "skipped";
  error_code: string | null;
  error_message: string | null;
  report: InsightsReport | null;
  config_snapshot: {
    agent_id: string;
    config_version: string;
    prompt_version: string;
    llm_model: string;
    snapshot_at: string;
  } | null;
};

export type InsightsConfigResponse = {
  settings: Record<string, unknown>;
  langfuse: {
    connected: boolean;
    state: string;
    project_id?: string | null;
    project_name?: string | null;
    topics_facets_count?: number;
    topics_rules_count?: number;
    topics_configured?: boolean;
    error?: string;
  };
  modules: string[];
  coordinate_probe: {
    native_coordinates_supported_by_public_api: boolean;
    verified_at: string;
    note: string;
  };
  hobby_plan_notice: {
    monthly_units_limit: number;
    retention_days: number;
    units_per_trace_4_facets: number;
    guidance: string;
  };
};
