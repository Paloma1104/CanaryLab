import type {
  AblationChartData,
  CompareResponse,
  ReviewItem,
  RunReport,
  RunSummary,
  TranscriptResponse,
} from './types';

const BASE_URL = (import.meta.env.VITE_API_URL as string | undefined) || 'http://localhost:8000';

async function requestJson<T>(path: string, init?: RequestInit): Promise<T> {
  const resp = await fetch(`${BASE_URL}${path}`, {
    headers: { 'Content-Type': 'application/json', ...(init?.headers || {}) },
    ...init,
  });
  if (!resp.ok) {
    const text = await resp.text().catch(() => '');
    throw new Error(`API ${resp.status}: ${text || resp.statusText}`);
  }
  return (await resp.json()) as T;
}

export interface HealthInfo {
  status: string;
  version: string;
  harness_version: string;
  read_only: boolean;
}

export const api = {
  getHealth: () => requestJson<HealthInfo>('/health'),
  getRuns: () => requestJson<RunSummary[]>('/runs'),
  getAblationCharts: (split: 'held-out' | 'dev') =>
    requestJson<AblationChartData>(`/charts/ablation?split=${encodeURIComponent(split)}`),
  getRunReport: (runId: string) => requestJson<RunReport>(`/runs/${encodeURIComponent(runId)}/report`),
  compareRuns: (a: string, b: string) =>
    requestJson<CompareResponse>(
      `/runs/compare?a=${encodeURIComponent(a)}&b=${encodeURIComponent(b)}`
    ),
  getTranscript: (episodeKey: string) =>
    requestJson<TranscriptResponse>(`/episodes/${encodeURIComponent(episodeKey)}/transcript`),
  getReviewQueue: (split = 'dev', includeAllDev = false, sample = false) =>
    requestJson<ReviewItem[]>(
      `/review-queue?split=${encodeURIComponent(split)}&include_all_dev=${String(includeAllDev)}&sample=${String(sample)}`
    ),
  submitHumanLabel: (episodeKey: string, human_label: string, human_outcome_code: string) =>
    requestJson<Record<string, unknown>>(
      `/review-queue/${encodeURIComponent(episodeKey)}`,
      {
        method: 'POST',
        body: JSON.stringify({ human_label, human_outcome_code }),
      }
    ),
  startRun: (payload: {
    model: string;
    config_name: string;
    split: string;
    repeats: number;
    use_mock?: boolean;
  }) =>
    requestJson<{ run_id: string; status: string }>('/runs', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  createTarget: (payload: {
    name: string;
    kind: 'agent' | 'http';
    endpoint_url?: string;
    response_path?: string;
  }) =>
    requestJson<Record<string, unknown>>('/targets', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  getTargets: () => requestJson<Array<Record<string, unknown>>>('/targets'),
};
