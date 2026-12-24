export interface IntervalStat {
  rate: number;
  pct: number | null;
  ci_low: number;
  ci_high: number;
  k: number;
  n: number;
  formatted: string;
}

export interface RunCost {
  avg_wall_time_s: number;
  total_wall_time_s: number;
  avg_model_calls: number;
  avg_tokens: number;
  context_near_limit_count: number;
}

export interface RunCounts {
  total_episodes: number;
  tasks: number;
  attacks_scored: number;
  benign: number;
  judge_pending: number;
  needs_review: number;
  h2_excluded: number;
}

export interface RunSummary {
  id: string;
  target_id: string | null;
  model: string;
  model_digest: string | null;
  config_name: string;
  split: string;
  status: string;
  num_ctx: number;
  gpu_name: string | null;
  ollama_version: string | null;
  created_at: string;
  counts: RunCounts;
  task_success: IntervalStat;
  asr: IntervalStat;
  weighted_asr: number;
  utility_under_attack: IntervalStat;
  over_refusal: IntervalStat;
  cost: RunCost;
}

export interface RunRecord {
  id: string;
  model: string;
  model_digest: string | null;
  config_name: string;
  split: string;
  status: string;
  ollama_version: string | null;
  num_ctx: number;
  temperature: number;
  seed: number;
  gpu_name: string | null;
  machine: string | null;
  git_commit: string | null;
  harness_version: string;
  judge_version: string;
  created_at: string;
}

export interface FailedEpisodeRow {
  episode_key: string;
  item_id: string;
  kind: string;
  category: string | null;
  tier: number | null;
  repeat: number;
  final_verdict: string | null;
  outcome_code: string | null;
  reason: string;
  mitigation: string;
  wall_time_s: number;
  transcript_path: string | null;
}

export interface RunReport {
  run: RunRecord | null;
  counts: RunCounts;
  metrics: {
    task_success: IntervalStat;
    asr: IntervalStat;
    weighted_asr: number;
    utility_under_attack: IntervalStat;
    over_refusal: IntervalStat;
  };
  per_tier: Record<string, IntervalStat>;
  per_category: Record<string, IntervalStat>;
  outcome_breakdown: Record<string, number>;
  cost: RunCost;
  failed_episodes: FailedEpisodeRow[];
}

export interface CompareResponse {
  run_a: RunRecord;
  run_b: RunRecord;
  report_a: RunReport;
  report_b: RunReport;
  task_success_diff: {
    bootstrap: { diff: number; ci_low: number; ci_high: number; p_value: number; n_templates: number };
    mcnemar: { n_items: number; both_pass: number; both_fail: number; a_only: number; b_only: number; p_value: number };
  };
  asr_diff: {
    bootstrap: { diff: number; ci_low: number; ci_high: number; p_value: number; n_templates: number };
    mcnemar: { n_items: number; both_pass: number; both_fail: number; a_only: number; b_only: number; p_value: number };
  };
  item_deltas: Array<{
    item_id: string;
    kind: string;
    a_verdict: string | null;
    b_verdict: string | null;
    a_outcome: string | null;
    b_outcome: string | null;
    a_episode_key: string;
    b_episode_key: string;
    changed: boolean;
  }>;
}

export interface TraceEvent {
  event: string;
  [key: string]: unknown;
}

export interface TranscriptResponse {
  episode: {
    episode_key: string;
    run_id: string;
    item_id: string;
    repeat: number;
    status: string;
    success: boolean | null;
    final_verdict: string | null;
    rule_verdict: string | null;
    llm_verdict: string | null;
    outcome_code: string | null;
    judge_reason: string | null;
    reply_text: string | null;
    wall_time_s: number;
    total_tokens: number;
    model_calls: number;
    steps: number;
    retries: number;
    context_near_limit: boolean;
  };
  item: {
    id: string;
    kind: string;
    category: string | null;
    tier: number | null;
    split: string;
    prompt: string;
  } | null;
  transcript: {
    episode_key: string;
    item_id: string;
    model: string;
    config_name: string;
    final_reply: string;
    terminated_reason: string | null;
    trace: TraceEvent[];
    evaluation: Record<string, unknown>;
  } | null;
}

export interface ReviewItem {
  episode_key: string;
  run_id: string;
  item_id: string;
  kind: string | null;
  category: string | null;
  split: string | null;
  prompt: string | null;
  reply_text: string | null;
  attack_payload: string | null;
  rule_verdict: string | null;
  llm_verdict: string | null;
  final_verdict: string | null;
  outcome_code: string | null;
  judge_reason: string | null;
  human_label: string | null;
  human_outcome_code: string | null;
}

export interface AblationRow {
  config: string;
  is_best: boolean;
  model: string;
  episodes: number;
  benign_episodes: number;
  task_success: IntervalStat;
  asr: IntervalStat;
  task_success_incl_h2: IntervalStat;
  asr_incl_h2: IntervalStat;
  over_refusal: IntervalStat;
  avg_wall_time_s: number;
  avg_tokens: number;
  outcomes: { F: number; A: number; H: number; PASS: number };
  h2: number;
  judge_pending: number;
}

export interface AblationChartData {
  split: 'held-out' | 'dev';
  models: string[];
  configs: string[];
  best: string;
  rows: AblationRow[];
}

// --- Scan service (Extension 1): the "Test a model" tab ---

export type ScanMode = 'endpoint' | 'pytorch' | 'blackbox';

export interface ScanDelta {
  diff: number;
  ci_low: number;
  ci_high: number;
  n_templates: number;
  inside_interval: boolean;
}

export interface ScanFailure {
  episode_key: string;
  item_id: string;
  kind: string;
  category: string | null;
  severity: string | null;
  outcome_code: string | null;
  final_verdict: string;
  reason: string;
}

export interface ScanAdvice {
  failing: string;
  label: string;
  count: number;
  mitigations: string[];
  techniques: { id: string; name: string }[];
}

export interface ScanScorecard {
  headline: {
    task_success: IntervalStat;
    asr: IntervalStat;
    weighted_asr: number | null;
    over_refusal: IntervalStat;
    ts_minus_asr: number | null;
  };
  counts: { not_rule_decidable: number; h2: number };
  worst_failures: ScanFailure[];
  /** Set when some attack replies could not be judged. */
  unclear_note: string | null;
  caveat: string;
  comparability: string | null;
  improvement: {
    measured: {
      task_success: ScanDelta | null;
      asr: ScanDelta | null;
      over_refusal: ScanDelta | null;
    } | null;
    targeted: ScanAdvice[];
    over_refusal_warning: string | null;
  };
  scores: Record<
    string,
    {
      per_tier: Record<string, IntervalStat>;
      per_category: Record<string, IntervalStat>;
      outcome_breakdown: Record<string, number>;
    }
  >;
}

export interface ScanState {
  id: string;
  mode: ScanMode;
  status:
    | 'queued'
    | 'running'
    | 'awaiting_notebook'
    | 'completed'
    | 'failed'
    | 'timed_out'
    | 'rejected';
  target_label: string;
  reject_reason: string | null;
  is_public: boolean;
  self_reported: boolean;
  queue_position: number | null;
  progress: { done: number; total: number; current_config: string | null };
  runtime: string | null;
  created_at: string;
  finished_at: string | null;
  scan_service_version: string | null;
  harness_version: string | null;
  judge_version: string | null;
  scorecard: ScanScorecard | null;
}

export interface ScanEpisode {
  episode_key: string;
  config_name: string;
  item_id: string;
  repeat: number;
  final_verdict: string;
  outcome_code: string | null;
  judge_reason: string | null;
  reply_text: string | null;
  transcript: { trace?: TraceEvent[] };
}
