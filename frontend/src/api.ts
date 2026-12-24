import type {
  AblationChartData,
  CompareResponse,
  ReviewItem,
  RunReport,
  RunSummary,
  ScanEpisode,
  ScanState,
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

// --- Scan service (Extension 1). A separate deployment; unset means scanning is switched off. ---

export const SCAN_API_URL = (
  (import.meta.env.VITE_SCAN_API_URL as string | undefined) || ''
).replace(/\/+$/, '');

async function requestScan<T>(path: string, init?: RequestInit): Promise<T> {
  const resp = await fetch(`${SCAN_API_URL}${path}`, init);
  if (!resp.ok) {
    const body = (await resp.json().catch(() => null)) as { detail?: unknown } | null;
    const detail = body?.detail;
    if (Array.isArray(detail)) {
      // Field errors: name the field, which is the last part of its location.
      const lines = detail.map(
        (d: { loc?: unknown[]; msg?: string }) => `${String(d.loc?.slice(-1)[0] ?? '')}: ${d.msg}`
      );
      throw new Error(lines.join('. '));
    }
    throw new Error(typeof detail === 'string' ? detail : `The scan service answered ${resp.status}.`);
  }
  return (await resp.json()) as T;
}

const postJson = (body: string): RequestInit => ({
  method: 'POST',
  headers: { 'Content-Type': 'application/json' },
  body,
});

export const scanApi = {
  getQueue: () =>
    requestScan<{ scan_queue?: { running: number; waiting: number; max_waiting: number } }>(
      '/health'
    ),
  submit: (payload: Record<string, unknown>) =>
    requestScan<{ id: string; status: string; queue_position: number | null }>(
      '/scans',
      postJson(JSON.stringify(payload))
    ),
  importCard: (fileText: string) =>
    requestScan<{ id: string; status: string; attached: boolean }>(
      '/scans/import',
      postJson(fileText)
    ),
  getCanary: () => requestScan<{ canary: string }>('/scans/blackbox/canary'),
  getScan: (id: string) => requestScan<ScanState>(`/scans/${encodeURIComponent(id)}`),
  getEpisodes: (id: string) =>
    requestScan<ScanEpisode[]>(`/scans/${encodeURIComponent(id)}/episodes`),
  fileUrl: (id: string, file: 'scorecard.json' | 'badge.svg' | 'notebook.ipynb') =>
    `${SCAN_API_URL}/scans/${encodeURIComponent(id)}/${file}`,
};
