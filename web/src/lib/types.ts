// Domain types, written from the backend's dict builders (app/api/common.py) and live responses.
// Money fields (difference, materiality) are exact decimal strings.

export type Role = "investigator" | "approver";
export type Money = string;

export interface User {
  id: number; username: string; full_name: string; email: string; role: Role;
  is_active: boolean; created_at: string; created_by: string;
}

export type RunStatus = "queued" | "running" | "success" | "failed";
export type BreakStatus = "OPEN" | "SUBMITTED" | "APPROVED" | "REJECTED" | "LINKED";
export type Priority = "critical" | "high" | "medium" | "low";
export type Level = "transaction" | "dimension" | "aggregate";

export interface RunSummary {
  breaks?: number; pct_reconciled?: number; keys_total?: number; matched?: number; unmatched?: number;
  by_category?: Record<string, number>; statuses?: Record<string, number>;
}

export interface Run {
  id: number; workflow_id: number; run_no: number; period: string | null; status: RunStatus; progress: string;
  started_at: string | null; finished_at: string | null; duration_ms: number | null; triggered_by: string;
  error: string | null; fingerprint: string | null; summary: RunSummary;
  reports: { pdf: boolean; xlsx: boolean; csv: boolean };
  workflow?: string;
}

export interface RunStats {
  anchor?: string;
  breaks?: { total: number; by_level: Record<string, number>; by_source: Record<string, number>; by_category: Record<string, number> };
  totals?: Record<string, Record<string, number>>;
  totals_exact?: Record<string, Record<string, Money>>;
  sources?: Record<string, { records: number; [k: string]: number }>;
  transactional?: {
    keys_total?: number; keys_in_all_sources?: number; pct_reconciled?: number;
    keys_fully_reconciled?: number; keys_with_breaks?: number; present?: Record<string, number>;
  };
  priorities?: Partial<Record<Priority, number>>;
  ai_summary?: string[];
  learning?: { history_runs: number; history_breaks: number; carried_forward: number; approved_examples: number };
  prediction_backtest?: { watchlist_precision: number | null; watchlist_hits: number; watchlist_flagged: number; volume_mape: number | null };
  reproducibility?: { run_fingerprint: string; input_digests: Record<string, string | null> };
  dimensional?: Record<string, { breaks: number; members: number }>;
  matching?: MatchingStats;
}

export interface MatchingConfig {
  rule_pass: boolean; probabilistic_pass: boolean; match_date_window_days: number;
  auto_match_threshold: number; suggest_threshold: number;
}
export interface MatchSourceStats {
  records: number; exact: number; empty_keys: number; learned: number; rule: number; probabilistic: number;
  suggested: number; stale_links: number; excluded_twins: number; ambiguous: number;
  unmatched_anchor: number; unmatched_source: number; rule_skipped?: string;
  probabilistic_training?: { method?: string; label_pairs?: number; seed?: number; prior?: number; skipped?: string; fields?: string[] };
}
export interface MatchingStats {
  anchor: string; config: MatchingConfig; sources: Record<string, MatchSourceStats>; matched: number; suggested: number;
}
export interface MatchEvidence { name: string; level: string; weight?: number }
export interface SuggestedMatchInfo {
  source: string; side: "anchor" | "source"; probability: number; fields: MatchEvidence[];
  candidate_key: string; anchor_key?: string; source_key?: string;
}
export interface ProposedLink { source: string; source_key: string; anchor_key: string }

export interface Delivery { method: string; target: string; status: string; detail: string; ts: string }

export interface RunDetail extends Omit<Run, "workflow"> {
  stats: RunStats;
  workflow: { id: number; name: string } & Record<string, unknown>;
  deliveries: Delivery[];
  live_statuses: Partial<Record<BreakStatus, number>>;
}

export interface ValidationSummary { info: number; errors: number; warnings: number; records: number; rules_failed: number; rules_checked: number }

export type SourceMethod = "file" | "api" | "database" | "mq";
export interface Source {
  id: number; workflow_id: number; name: string; position: number; method: SourceMethod;
  config: Record<string, unknown>; status: string; file_name: string | null; records: number; columns: string[];
  duration_ms: number; ingested_at: string | null; error: string | null; load_count: number;
  reviewed_by: string | null; reviewed_at: string | null; validation_summary: ValidationSummary | null;
  origin: string | null; baseline: string | null;
}

export interface ValidationIssue {
  id: string; severity: "error" | "warning" | "info"; check: string; message: string; rows?: number[];
  samples?: { row: number; value: string; reason?: string }[]; suggestion?: string; breakdown?: Record<string, number>;
  ai_model?: string; ai_trained_on?: string; ai_threshold?: number;
}
export interface RuleResult {
  code: string; type: string; field: string; column?: string; status: string; failed: number; checked: number;
  resolution?: string; detail?: string; message?: string;
}
export interface SourceDetail extends Source {
  validation: {
    summary?: ValidationSummary; issues?: ValidationIssue[]; rule_results?: RuleResult[]; baseline?: string;
    drift?: { has_previous: boolean; added: string[]; removed: string[]; renamed: unknown[]; type_changed: unknown[] };
    corrections?: { by: string; changes: string[] }[];
  };
}

export interface Load {
  load_no: number; method: string; origin: string; records: number; duration_ms: number; status: string;
  validation?: { errors: number; warnings: number } | null; user: string; finished_at: string | null;
}

export type GroupRole = "key" | "reconcile" | "dimension" | "compare" | "info";
export type GroupStatus = "common" | "potential" | "uncommon";
export interface MappingFileBinding {
  id: number; name: string; columns?: Record<string, string>; coverage?: Record<string, number>;
  effective_from?: string | null; effective_to?: string | null; attributes?: string[];
}
export interface MappingGroup {
  id: string; name: string; status: GroupStatus; role: GroupRole; members: Record<string, string>;
  confidence?: number; evidence?: string[]; origin?: string; mapping_file?: MappingFileBinding | null;
  requires_mapping_file?: boolean; mapping_file_hint?: string; data_match?: number; linked?: boolean;
}
export interface Mapping { groups: MappingGroup[]; [k: string]: unknown }
export interface MappingWarning { level: "error" | "warning" | "info"; message: string; group?: string }
export interface MappingPreview {
  groups: string[];
  first_rows: Record<string, Record<string, string | null>[]>;
  aligned: { key: string; values: Record<string, Record<string, string | null>> }[];
}

export interface FieldProfile {
  name: string; dtype: string; null_pct?: number; distinct?: number; min?: string | number | null; max?: string | number | null;
  top5?: { value: string; count: number }[];
}
export interface FieldPanel { source_id: string; source: string; status: string; records: number; fields: FieldProfile[] }

export interface MappingFile { id: number; name: string; columns: string[]; rows: number; uploaded_by: string; uploaded_at: string }

export interface OutboundMethod { type: "api" | "file" | "email" | "database"; target?: string; formats?: string[]; table_prefix?: string }
export interface WorkflowConfig {
  tolerances?: { amount_abs?: number; amount_pct?: number; date_days?: number; aggregate_pct?: number; aggregate_abs?: number };
  materiality_cap?: number; close_deadline?: string; extra_dimensions?: string[];
  rules?: { apply_all?: boolean; codes?: string[] };
  fx?: { enabled?: boolean; base?: string; rates?: Record<string, number> };
  alerts?: { recipients?: string };
  outbound?: { methods?: OutboundMethod[]; on_failure?: boolean };
  mapping?: Mapping | null;
  matching?: Partial<MatchingConfig>;
}

export interface Workflow {
  id: number; name: string; description: string; period: string | null; status: string;
  created_by: string; created_at: string; updated_at: string; sources: Source[]; mapping_ready: boolean;
  runs: number; last_run: Run | null;
}
export interface WorkflowDetail extends Workflow {
  config: WorkflowConfig; mapping_files: MappingFile[]; run_history: Run[];
}

export interface ScorePart { score: number; weight: number; note: string }
export interface Break {
  id: number; run_id: number; workflow_id: number; code: string; level: Level; category: string; sub_category: string;
  key: string; dimension: string; account: string | null; field: string; sources: string[]; deviating_source: string | null;
  values: Record<string, unknown>; difference: Money | null; difference_pct: number | null; materiality: Money | null;
  fingerprint: string; risk_score: number; priority: Priority; ai_root_cause: string; ai_confidence: number;
  ai_recommendation: string; status: BreakStatus; resolution_cause: string | null; resolution_category: string | null;
  cause_source: string | null; submitted_by: string | null; submitted_at: string | null; decided_by: string | null;
  decided_at: string | null; approver_comment: string | null; investigator_comment: string | null;
  ticket_ref: string | null; ticket_url: string | null; carried_from: number | null; suggested_category?: string;
  learned: boolean; suggested_match?: SuggestedMatchInfo | null; proposed_link?: ProposedLink | null;
}
export interface LearnedSuggestion {
  category?: string; text?: string; confidence?: number; examples?: { code: string; cause: string }[];
  previous_justification?: { break_code: string; status: string; category: string | null; cause: string | null; by: string | null; unchanged?: boolean };
}
export interface BreakDetail extends Break {
  score_breakdown: Partial<Record<"materiality" | "risk" | "history" | "deadline", ScorePart>> & { fairness?: string };
  ai_evidence: Record<string, unknown> & {
    explained?: { total: number; count: number; items: { key: string; sub_category: string; impact: number }[] };
    variance?: number; residual?: number;
  };
  learned_suggestion: LearnedSuggestion;
  rules_violated: string[];
  history_same_key?: Break[];
  history_same_account?: Break[];
  audit: { ts: string; user: string; role: string; action: string; details: Record<string, unknown>; justification_source: string | null }[];
  tickets: { system: string; ref: string; url: string; status: string; created_at: string }[];
  resolution_categories: string[];
}
export interface BreakPage { total: number; offset: number; items: Break[]; facets?: Record<string, Record<string, number>> }

export interface Dashboard {
  workflows: number; runs: number; running: number; failed: number;
  breaks_by_status: Partial<Record<BreakStatus, number>>;
  open_by_category: Record<string, number>; open_by_source: Record<string, number>;
  open_by_priority: Partial<Record<Priority, number>>;
  recent_runs: (Run & { workflow: string })[];
  notifications: { ts: string; level: string; title: string; message: string; channel: string; detail: string; run_id: number | null; workflow_id: number | null }[];
}

export interface Rule {
  code: string; field: string; rule_type: string; param: string; message: string; severity: "error" | "warning";
  active: boolean; applies_to: string[];
}

export interface AuditEntry {
  id: number; ts: string; username: string; role: string; action: string; entity_type: string; entity_id: string;
  workflow_id: number | null; details: Record<string, unknown>; justification_source: string | null; hash: string; prev_hash: string;
}
export interface AuditPage { total: number; items: AuditEntry[]; actions: string[] }

export interface Integrations {
  smtp: boolean; jira: boolean; servicenow: boolean; llm: boolean; mask_sensitive: boolean; outbound_api_key: boolean;
  resolution_categories: string[];
}

export interface Forecast {
  runs_used: number; method: string; generated_at: string;
  expected: { source: string; category: string; history: number[]; forecast: number; trend: string }[];
  alerts: { level: string; text: string }[];
  signals: { text: string }[];
  watchlist: unknown[];
}

export interface GraphNode { id: string; type: string; label: string; detail?: string; status?: string }
export interface WorkflowLineage { nodes: GraphNode[]; edges: { from: string; to: string; status?: string }[] }
export interface TransactionLineage {
  key: string;
  systems: {
    source: string; source_id: string; method: string; found: boolean; row?: number;
    record?: Record<string, string | null>;
    translations?: { field: string; raw: string; canonical: string | null }[];
  }[];
  breaks: { id: number; code: string; category: string; sub_category: string; deviating_source: string; status: string }[];
}

export interface CopilotAnswer {
  answer: string; engine: string; run_id: number | null; workflow_id: number | null;
  breaks: { id: number; code: string }[]; suggestions: string[]; disclaimer: string;
}

export interface Rows { total: number; offset: number; columns: string[]; rows: (Record<string, string | null> & { _row: number })[] }
