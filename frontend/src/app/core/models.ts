export interface ProjectAgentProfile {
  agent_id: string;
  model_id: string;
  provider_id?: string;
  harness_id?: string;
  route?: string;
  effort: string;
  workflows?: string[];
  skills?: string[];
}

export interface ProjectExecutionPolicy {
  max_review_rounds?: number;
  max_correction_attempts?: number;
  code_review_policy?: 'required' | 'risk_based' | 'disabled';
  effective_pause?: boolean;
  global_pause?: boolean;
  is_executor?: boolean;
  shared_capacity_resource?: string | null;
  shared_capacity_limit?: number | null;
}

export interface Project {
  project_id: string;
  display_name?: string;
  name?: string;
  project_type?: 'BROWNFIELD' | 'GREENFIELD';
  repo_path?: string;
  local_path?: string;
  github_repo?: string;
  repository?: string;
  base_branch?: string;
  status?: string;
  agent_profiles?: Record<string, ProjectAgentProfile>;
  execution_policy?: ProjectExecutionPolicy;
  deployment_preview?: {
    enabled?: boolean;
    environment_name?: string;
    e2e_check_name?: string;
  };
  provider_connections?: Record<string, any>;
  onboarding_status?: string;
  active_run_id?: string | null;
  created_at?: string;
  updated_at?: string;
  active_run?: { run_id: string; stage?: string; is_active: boolean } | null;
  deferred_transitions?: Array<{ id: string; transition_type: string; status: string }>;
}

export interface OrchestrationRun {
  run_id: string;
  project_id: string;
  request_id?: string | null;
  change_name?: string | null;
  stage: string;
  status: string;
  base_sha?: string | null;
  candidate_sha?: string | null;
  current_candidate_sha?: string | null;
  created_at?: string;
  updated_at?: string;
  is_active?: boolean;
  active_job_id?: string | null;
  active_agent_id?: string | null;
  error_detail?: string | null;
  metadata?: Record<string, any>;
  human_gate?: string | null;
  stop_details?: Record<string, any> | null;
  apply_cycle?: {
    attempts: number;
    hard_limit: number;
    no_progress: number;
    no_progress_limit: number;
    started_by_action_id?: string | null;
  } | null;
  dispatch?: {
    status: 'WAITING' | 'EXECUTING' | 'RECOVERING' | 'RECOVERY_BLOCKED' | 'RECONCILING' | 'COMPLETED' | 'AMBIGUOUS' | string;
    reason?: string;
    attempt_id?: string;
    attempt_number?: number;
    remote_identifier?: string;
    observed_at?: string;
  } | null;
}

export interface TerminalRunHistoryDetail {
  project_id: string;
  run_id: string;
  change_name?: string | null;
  status: string;
  terminal_at?: string | null;
  data_quality: Record<string, string>;
  summary: {
    total_duration_ms?: number | null;
    effective_duration_ms?: number | null;
    wait_duration_ms?: number | null;
    unclassified_duration_ms?: number | null;
    quality: string;
  };
  stages: Array<{
    stage: string;
    result: string;
    effective_duration_ms?: number | null;
    wait_duration_ms?: number | null;
    retries: number;
    event?: string | null;
    evidence: Array<{ reference: string }>;
  }>;
  interventions: Array<{ category: string; source: string; stage?: string | null; created_at?: string | null }>;
  usage: {
    quality: string;
    total_tokens?: number | null;
    total_cost_usd?: string | null;
    by_provider_model: Array<{ provider: string; model: string; tokens: number; cost_usd: string }>;
  };
  time_bar?: { work_ms: number; wait_ms: number; unclassified_ms: number } | null;
}

export interface RequestItem {
  request_id: string;
  project_id: string;
  issue_number?: number | null;
  number?: number | null;
  title: string;
  body?: string | null;
  status: string;
  reason?: string | null;
  created_at?: string;
  updated_at?: string;
}

export interface QuotaObservation {
  provider: string;
  state: 'AVAILABLE' | 'EXHAUSTED' | 'UNKNOWN';
  observed_at: string;
  source: string;
  remaining_percent?: number | null;
  balance?: number | null;
  currency?: string | null;
  reset_at?: string | null;
  window?: string | null;
  model_id?: string | null;
  sublabel?: string | null;
  stale?: boolean;
  reason?: string | null;
}

export interface DashboardCostModel {
  model: string;
  amount_usd: string;
}

export interface DashboardCostProvider {
  provider: 'deepseek_direct' | 'openrouter' | string;
  label: string;
  amount_usd: string;
  models: DashboardCostModel[];
}

export interface DashboardCostSeriesPoint {
  day: string;
  provider: string;
  model: string;
  amount_usd: string;
  source_timestamps: string[];
}

export interface DashboardCost {
  status: 'available' | 'no_data';
  providers: DashboardCostProvider[];
  series: DashboardCostSeriesPoint[];
}

export interface SettledCostSeries {
  key: string;
  label: string;
  total_usd: string;
  buckets: Record<string, string>;
}

export interface SettledCostDetail {
  entry_id: string;
  project_id: string;
  project_label: string;
  run_id?: string | null;
  change_name?: string | null;
  stage: string;
  effective_model: string;
  run_status: string;
  is_retry: boolean;
  amount_usd: string;
  observed_at: string;
  bucket: string;
}

export interface DashboardSettledCost {
  status: 'available' | 'no_data';
  window_days: number;
  granularity: 'daily' | 'weekly' | string;
  total_usd: string;
  has_unattributed: boolean;
  axis: string[];
  by_project: SettledCostSeries[];
  by_model: SettledCostSeries[];
  details: SettledCostDetail[];
}

export interface TemporalTelemetryPoint {
  timestamp: string;
  value: number;
  source_timestamps: string[];
  quality: string;
  source_coverage?: string;
  measure_id?: string | null;
  category_values?: Record<string, number>;
  autonomy_outcomes?: Record<string, number>;
  external_rescue_count?: number;
  eligible_run_count?: number;
  eligible_stage_count?: number;
  autonomous_stage_count?: number;
}

export interface TemporalTelemetrySeries {
  series_id: string;
  label: string;
  measure_id?: string | null;
  units?: string | null;
  project_id?: string | null;
  color: string;
  points: TemporalTelemetryPoint[];
  no_data: boolean;
}

export interface TemporalTelemetryProjection {
  dimension: 'autonomy' | 'time' | 'cost';
  window_days: number;
  granularity: 'daily' | 'weekly';
  axis: string[];
  series: TemporalTelemetrySeries[];
  no_data: boolean;
  units: string;
  excluded: Record<string, number>;
  coverage_limitations?: string[];
  comparable_since?: string | null;
}

export type VerificationVerdict =
  | 'approved_first_pass'
  | 'approved_after_rework'
  | 'rejected'
  | 'no_verdict';

export interface ConfigurationComparisonPoint {
  run_id: string;
  project_id: string;
  project_label: string;
  change_name: string;
  run_status: string;
  duration_minutes: number;
  cost_usd: number;
  cost_usd_text: string;
  verdict: VerificationVerdict;
  verdict_label: string;
  config_key: string;
  config_label: string;
  executor?: string | null;
  provider?: string | null;
  model?: string | null;
  is_mixed: boolean;
  constituent_configs: string[];
  cohort_id?: string | null;
  cohort_label: string;
  cohort_source?: string | null;
  observed_at: string;
  evidence_url: string;
}

export interface ConfigurationComparisonUnplotted {
  run_id: string;
  project_id: string;
  project_label: string;
  change_name: string;
  run_status: string;
  config_key: string;
  config_label: string;
  is_mixed: boolean;
  verdict: VerificationVerdict;
  verdict_label: string;
  cohort_id?: string | null;
  cohort_label: string;
  reason_code: string;
  reason_label: string;
  evidence_url: string;
}

export interface ConfigurationComparisonGroup {
  config_key: string;
  config_label: string;
  executor?: string | null;
  provider?: string | null;
  model?: string | null;
  is_mixed: boolean;
  total_runs: number;
  plotted_count: number;
  unplotted_count: number;
  coverage_pct: number;
  verdict_counts: Record<string, number>;
}

export interface ConfigurationComparisonOption {
  key: string;
  label: string;
}

export interface ConfigurationComparisonProjection {
  window_days: number;
  project_id?: string | null;
  config_key?: string | null;
  cohort_id?: string | null;
  ranking_allowed: boolean;
  ranking_disabled_reason?: string | null;
  points: ConfigurationComparisonPoint[];
  unplotted: ConfigurationComparisonUnplotted[];
  groups: ConfigurationComparisonGroup[];
  project_options: ConfigurationComparisonOption[];
  config_options: ConfigurationComparisonOption[];
  cohort_options: ConfigurationComparisonOption[];
  coverage_limitations: string[];
}

export interface StageBottleneckInterval {
  category: string;
  category_label: string;
  start_at: string;
  end_at: string;
  duration_minutes: number;
  source: string;
}

export interface StageBottleneckRunContribution {
  run_id: string;
  project_id: string;
  project_label: string;
  change_name: string;
  total_minutes: number;
  intervals: StageBottleneckInterval[];
}

export interface StageBottleneckStage {
  stage_key: string;
  stage_label: string;
  effective_work_min: number;
  capacity_wait_min: number;
  human_approval_wait_min: number;
  external_rescue_wait_min: number;
  other_observed_wait_min: number;
  uncovered_span_min: number;
  total_min: number;
  measured_run_count: number;
  unmeasured_run_count: number;
  coverage_pct: number;
  contributions: StageBottleneckRunContribution[];
}

export interface StageBottleneckProjection {
  window_days: number;
  project_id?: string | null;
  unit: string;
  total_runs_in_scope: number;
  measured_runs: number;
  unmeasured_runs: number;
  contradictory_intervals_excluded: number;
  stages: StageBottleneckStage[];
  project_options: ConfigurationComparisonOption[];
  coverage_limitations: string[];
}

export interface UserSession {
  authenticated: boolean;
  user?: {
    email: string;
    name?: string;
    picture?: string;
  } | null;
}

export interface ApiResponse<T> {
  ok: boolean;
  status: number;
  data: T | null;
  error?: string;
  offline?: boolean;
  aborted?: boolean;
}
