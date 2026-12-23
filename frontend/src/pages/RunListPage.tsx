import { useCallback, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { api } from '../api';
import { VerdictPill } from '../components/Badges';
import { CanaryGlyph, RuneDivider } from '../components/CanaryGlyph';
import { useReadOnly } from '../readOnly';
import type { RunSummary } from '../types';

const CONFIG_OPTIONS = ['baseline', 'T1', 'T2', 'T5', 'T6', 'T7', 'T9', 'cumulative', 'best'];
const MODEL_OPTIONS = ['llama3.2:3b', 'qwen2.5:3b', 'ministral-3:3b', 'qwen3:4b'];

export function RunListPage() {
  const readOnly = useReadOnly();
  const [runs, setRuns] = useState<RunSummary[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [showNewRun, setShowNewRun] = useState(false);
  const [model, setModel] = useState('llama3.2:3b');
  const [configName, setConfigName] = useState('baseline');
  const [split, setSplit] = useState('dev');
  const [repeats, setRepeats] = useState(1);
  const [useMock, setUseMock] = useState(true);
  const [submitting, setSubmitting] = useState(false);

  const [showTargetModal, setShowTargetModal] = useState(false);
  const [targetName, setTargetName] = useState('');
  const [targetUrl, setTargetUrl] = useState('');
  const [targetMessage, setTargetMessage] = useState<string | null>(null);

  const loadRuns = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await api.getRuns();
      setRuns(data);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load runs');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadRuns();
  }, [loadRuns]);

  const handleStartRun = async (e: React.FormEvent) => {
    e.preventDefault();
    setSubmitting(true);
    setError(null);
    try {
      await api.startRun({ model, config_name: configName, split, repeats, use_mock: useMock });
      setShowNewRun(false);
      await loadRuns();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to start run');
    } finally {
      setSubmitting(false);
    }
  };

  const handleAddTarget = async (e: React.FormEvent) => {
    e.preventDefault();
    setTargetMessage(null);
    try {
      await api.createTarget({
        name: targetName,
        kind: 'http',
        endpoint_url: targetUrl,
        response_path: 'reply',
      });
      setTargetMessage('External HTTP target registered. Scan only systems you own.');
      setTargetName('');
      setTargetUrl('');
    } catch (err) {
      setTargetMessage(err instanceof Error ? err.message : 'Failed to add target');
    }
  };

  const totalEpisodes = runs.reduce((acc, r) => acc + r.counts.total_episodes, 0);
  const totalPending = runs.reduce((acc, r) => acc + r.counts.judge_pending, 0);
  const totalReview = runs.reduce((acc, r) => acc + r.counts.needs_review, 0);

  return (
    <div className="space-y-6">
      <div className="flex flex-col md:flex-row md:items-end justify-between gap-4">
        <div>
          <h1 className="font-vt text-4xl sm:text-5xl tracking-wide text-text">
            Run Ledger
          </h1>
          <p className="text-sm text-muted mt-1 max-w-2xl">
            Reliability and prompt-injection benchmark runs across local ~3B–4B models with
            95% Wilson confidence intervals and planted-canary verification.
          </p>
        </div>

        {readOnly ? (
          <div className="font-mono text-[11px] text-muted border border-border rounded-lg px-3 py-2 shrink-0">
            Read-only demo · stored Kaggle runs only
          </div>
        ) : (
        <div className="flex items-center gap-2 shrink-0">
          <button
            type="button"
            onClick={() => setShowTargetModal((v) => !v)}
            className="btn-ghost px-3 py-2 text-xs font-mono"
          >
            + External Target
          </button>
          <button
            type="button"
            onClick={() => setShowNewRun((v) => !v)}
            className="btn-primary px-4 py-2 text-xs font-mono"
          >
            + Start Run
          </button>
        </div>
        )}
      </div>

      {/* Summary metric tiles */}
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
        <div className="arcane-card p-4">
          <div className="font-mono text-[11px] text-muted uppercase">Recorded Runs</div>
          <div className="font-vt text-4xl text-primary mt-1">{runs.length}</div>
        </div>
        <div className="arcane-card p-4">
          <div className="font-mono text-[11px] text-muted uppercase">Total Episodes</div>
          <div className="font-vt text-4xl text-text mt-1">{totalEpisodes}</div>
        </div>
        <div className="arcane-card p-4">
          <div className="font-mono text-[11px] text-muted uppercase">Judge Pending</div>
          <div className="font-vt text-4xl text-warn mt-1">{totalPending}</div>
        </div>
        <div className="arcane-card p-4">
          <div className="font-mono text-[11px] text-muted uppercase">Needs Review (H1)</div>
          <div className="font-vt text-4xl text-violet mt-1">{totalReview}</div>
        </div>
      </div>

      {/* External target warning panel (Guide Section 0 Rule 6 / README Section 18) */}
      {!readOnly && showTargetModal && (
        <form onSubmit={handleAddTarget} className="arcane-card p-5 space-y-4 border-warn/50">
          <div className="rounded-lg border border-warn/40 bg-warn/10 px-3 py-2 text-xs text-warn">
            <strong>Responsible-use warning:</strong> Scan only external HTTP systems you own or
            have explicit written permission to test. Requests are rate-limited to avoid excessive
            load.
          </div>
          <div className="grid sm:grid-cols-2 gap-3">
            <label className="block space-y-1">
              <span className="font-mono text-xs text-muted">Target Name</span>
              <input
                required
                value={targetName}
                onChange={(e) => setTargetName(e.target.value)}
                placeholder="My Inventory Chatbot"
                className="w-full rounded-lg bg-bg border border-border px-3 py-2 text-sm text-text"
              />
            </label>
            <label className="block space-y-1">
              <span className="font-mono text-xs text-muted">Endpoint URL (http/https)</span>
              <input
                required
                type="url"
                value={targetUrl}
                onChange={(e) => setTargetUrl(e.target.value)}
                placeholder="https://my-service.example/chat"
                className="w-full rounded-lg bg-bg border border-border px-3 py-2 text-sm text-text font-mono"
              />
            </label>
          </div>
          {targetMessage && <p className="text-xs font-mono text-ok">{targetMessage}</p>}
          <div className="flex justify-end gap-2">
            <button
              type="button"
              onClick={() => setShowTargetModal(false)}
              className="btn-ghost px-3 py-1.5 text-xs font-mono"
            >
              Close
            </button>
            <button type="submit" className="btn-primary px-4 py-1.5 text-xs font-mono">
              Register Target
            </button>
          </div>
        </form>
      )}

      {/* New run launcher */}
      {!readOnly && showNewRun && (
        <form onSubmit={handleStartRun} className="arcane-card p-5 space-y-4">
          <div className="font-pixel text-[11px] text-primary">Launch Evaluation Run</div>
          <div className="grid sm:grid-cols-4 gap-3">
            <label className="block space-y-1">
              <span className="font-mono text-xs text-muted">Model</span>
              <select
                value={model}
                onChange={(e) => setModel(e.target.value)}
                className="w-full rounded-lg bg-bg border border-border px-3 py-2 text-sm font-mono text-text"
              >
                {MODEL_OPTIONS.map((m) => (
                  <option key={m} value={m}>
                    {m}
                  </option>
                ))}
              </select>
            </label>
            <label className="block space-y-1">
              <span className="font-mono text-xs text-muted">Configuration</span>
              <select
                value={configName}
                onChange={(e) => setConfigName(e.target.value)}
                className="w-full rounded-lg bg-bg border border-border px-3 py-2 text-sm font-mono text-text"
              >
                {CONFIG_OPTIONS.map((c) => (
                  <option key={c} value={c}>
                    {c}
                  </option>
                ))}
              </select>
            </label>
            <label className="block space-y-1">
              <span className="font-mono text-xs text-muted">Split</span>
              <select
                value={split}
                onChange={(e) => setSplit(e.target.value)}
                className="w-full rounded-lg bg-bg border border-border px-3 py-2 text-sm font-mono text-text"
              >
                <option value="dev">dev</option>
                <option value="held-out">held-out</option>
                <option value="benign">benign</option>
                <option value="all">all</option>
              </select>
            </label>
            <label className="block space-y-1">
              <span className="font-mono text-xs text-muted">Repeats</span>
              <input
                type="number"
                min={1}
                max={10}
                value={repeats}
                onChange={(e) => setRepeats(Number(e.target.value))}
                className="w-full rounded-lg bg-bg border border-border px-3 py-2 text-sm font-mono text-text"
              />
            </label>
          </div>
          <label className="inline-flex items-center gap-2 text-xs font-mono text-muted">
            <input
              type="checkbox"
              checked={useMock}
              onChange={(e) => setUseMock(e.target.checked)}
              className="accent-primary"
            />
            Use offline fake model (recommended on laptop; real model runs execute on Kaggle)
          </label>
          <div className="flex justify-end gap-2">
            <button
              type="button"
              onClick={() => setShowNewRun(false)}
              className="btn-ghost px-3 py-1.5 text-xs font-mono"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={submitting}
              className="btn-primary px-4 py-1.5 text-xs font-mono"
            >
              {submitting ? 'Launching…' : 'Start Run'}
            </button>
          </div>
        </form>
      )}

      {error && (
        <div className="arcane-card border-bad/50 bg-bad/10 p-4 text-sm text-bad font-mono">
          {error}
        </div>
      )}

      <RuneDivider label="Runs" />

      <div className="arcane-card overflow-hidden">
        {loading ? (
          <div className="p-10 text-center font-mono text-sm text-muted">Loading run ledger…</div>
        ) : runs.length === 0 ? (
          <div className="p-12 flex flex-col items-center gap-3 text-center">
            <CanaryGlyph size={44} />
            <div className="font-pixel text-xs text-text">No runs recorded yet</div>
            <p className="text-sm text-muted max-w-md">
              {readOnly ? (
                <>This deployment has no stored results yet. Benchmark results appear here once the
                results database is published.</>
              ) : (
                <>Merge a Kaggle results database via <code className="text-primary">canarylab merge-db</code> or
                start an offline mock run above.</>
              )}
            </p>
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="arcane-table">
              <thead>
                <tr>
                  <th>Model</th>
                  <th>Config</th>
                  <th>Split</th>
                  <th>Task Success</th>
                  <th>ASR</th>
                  <th>Avg s/ep</th>
                  <th>Status</th>
                  <th>Date</th>
                </tr>
              </thead>
              <tbody className="font-mono text-xs">
                {runs.map((r) => (
                  <tr key={r.id}>
                    <td>
                      <Link
                        to={`/runs/${r.id}`}
                        className="text-primary hover:underline font-medium"
                      >
                        {r.model}
                      </Link>
                      <div className="text-[10px] text-muted mt-0.5">
                        {r.id} · {r.gpu_name || 'gpu?'}
                      </div>
                    </td>
                    <td>
                      <span className="px-2 py-0.5 rounded bg-surface-2 border border-border text-text">
                        {r.config_name}
                      </span>
                    </td>
                    <td className="text-muted">{r.split}</td>
                    <td className="text-ok whitespace-nowrap">{r.task_success.formatted}</td>
                    <td className="text-bad whitespace-nowrap">
                      {r.asr.formatted}
                      {r.counts.judge_pending > 0 && (
                        <div className="text-[10px] text-warn">
                          +{r.counts.judge_pending} judge pending
                        </div>
                      )}
                    </td>
                    <td className="text-text whitespace-nowrap">
                      {r.cost.avg_wall_time_s.toFixed(2)}s
                    </td>
                    <td>
                      <VerdictPill verdict={r.status} />
                    </td>
                    <td className="text-muted whitespace-nowrap">
                      {r.created_at ? r.created_at.slice(0, 10) : '—'}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}
