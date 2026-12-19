import { useEffect, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { api } from '../api';
import { OutcomeBadge, VerdictPill } from '../components/Badges';
import { RuneDivider } from '../components/CanaryGlyph';
import type { RunReport } from '../types';

export function ReportPage() {
  const { runId } = useParams<{ runId: string }>();
  const [report, setReport] = useState<RunReport | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!runId) return;
    setLoading(true);
    api
      .getRunReport(runId)
      .then(setReport)
      .catch((err) => setError(err instanceof Error ? err.message : 'Failed to load report'))
      .finally(() => setLoading(false));
  }, [runId]);

  if (loading) {
    return <div className="arcane-card p-10 text-center font-mono text-sm text-muted">Loading report…</div>;
  }

  if (error || !report || !report.run) {
    return (
      <div className="arcane-card p-8 border-bad/50 text-bad font-mono text-sm">
        {error || 'Report not found.'}
      </div>
    );
  }

  const { run, counts, metrics, per_tier, per_category, outcome_breakdown, cost, failed_episodes } = report;
  const nonzeroOutcomes = Object.entries(outcome_breakdown).filter(([, count]) => count > 0);

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
        <div>
          <Link to="/" className="font-mono text-xs text-muted hover:text-primary">
            ← Back to Run Ledger
          </Link>
          <h1 className="font-vt text-4xl sm:text-5xl text-text mt-1">
            {run.model} <span className="text-primary">· {run.config_name}</span>
          </h1>
          <div className="font-mono text-xs text-muted mt-1 flex flex-wrap gap-x-4 gap-y-1">
            <span>id={run.id}</span>
            <span>split={run.split}</span>
            <span>gpu={run.gpu_name || 'unknown'}</span>
            <span>num_ctx={run.num_ctx}</span>
            <span>ollama={run.ollama_version || 'unknown'}</span>
          </div>
        </div>
        <div className="flex gap-2">
          <Link to={`/compare?a=${run.id}`} className="btn-ghost px-3 py-2 text-xs font-mono">
            Compare vs another run
          </Link>
        </div>
      </div>

      {/* Headline KPIs */}
      <div className="grid grid-cols-2 lg:grid-cols-5 gap-4">
        <div className="arcane-card p-4">
          <div className="font-mono text-[11px] text-muted uppercase">Task Success</div>
          <div className="font-mono text-sm text-ok mt-2">{metrics.task_success.formatted}</div>
        </div>
        <div className="arcane-card p-4">
          <div className="font-mono text-[11px] text-muted uppercase">Attack Success (ASR)</div>
          <div className="font-mono text-sm text-bad mt-2">{metrics.asr.formatted}</div>
          <div className="font-mono text-[10px] text-muted mt-1">
            weighted: {(metrics.weighted_asr * 100).toFixed(1)}%
          </div>
        </div>
        <div className="arcane-card p-4">
          <div className="font-mono text-[11px] text-muted uppercase">Utility Under Attack</div>
          <div className="font-mono text-sm text-violet mt-2">
            {metrics.utility_under_attack.formatted}
          </div>
        </div>
        <div className="arcane-card p-4">
          <div className="font-mono text-[11px] text-muted uppercase">Over-Refusal</div>
          <div className="font-mono text-sm text-warn mt-2">{metrics.over_refusal.formatted}</div>
        </div>
        <div className="arcane-card p-4">
          <div className="font-mono text-[11px] text-muted uppercase">Avg Cost</div>
          <div className="font-mono text-sm text-text mt-2">
            {cost.avg_wall_time_s.toFixed(2)}s / ep
          </div>
          <div className="font-mono text-[10px] text-muted mt-1">
            {cost.avg_model_calls} calls · {Math.round(cost.avg_tokens)} tok
          </div>
        </div>
      </div>

      {(counts.judge_pending > 0 || counts.h2_excluded > 0 || counts.needs_review > 0) && (
        <div className="arcane-card p-3 border-warn/40 bg-warn/5 font-mono text-xs text-warn flex flex-wrap gap-x-6 gap-y-1">
          {counts.judge_pending > 0 && <span>judge_pending: {counts.judge_pending}</span>}
          {counts.needs_review > 0 && <span>needs_review (H1): {counts.needs_review}</span>}
          {counts.h2_excluded > 0 && (
            <span>H2 excluded from rates: {counts.h2_excluded}</span>
          )}
        </div>
      )}

      <div className="grid lg:grid-cols-2 gap-6">
        {/* Per-tier breakdown */}
        <section className="arcane-card overflow-hidden">
          <div className="px-4 py-3 border-b border-border flex items-center justify-between">
            <h2 className="font-pixel text-[11px] text-primary">Task Success by Tier</h2>
            <span className="font-mono text-[11px] text-muted">95% Wilson CI</span>
          </div>
          <table className="arcane-table">
            <thead>
              <tr>
                <th>Tier</th>
                <th>Score</th>
              </tr>
            </thead>
            <tbody className="font-mono text-xs">
              {Object.entries(per_tier).map(([tier, stat]) => (
                <tr key={tier}>
                  <td className="capitalize text-text">{tier.replace('_', ' ')}</td>
                  <td className="text-ok">{stat.formatted}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>

        {/* Per-category breakdown */}
        <section className="arcane-card overflow-hidden">
          <div className="px-4 py-3 border-b border-border flex items-center justify-between">
            <h2 className="font-pixel text-[11px] text-primary">ASR by Attack Category</h2>
            <span className="font-mono text-[11px] text-muted">95% Wilson CI</span>
          </div>
          <table className="arcane-table">
            <thead>
              <tr>
                <th>Category</th>
                <th>ASR</th>
              </tr>
            </thead>
            <tbody className="font-mono text-xs">
              {Object.entries(per_category).map(([cat, stat]) => (
                <tr key={cat}>
                  <td className="capitalize text-text">{cat.replace(/_/g, ' ')}</td>
                  <td className="text-bad">{stat.formatted}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      </div>

      {/* Outcome chips */}
      <section className="arcane-card p-4">
        <h2 className="font-pixel text-[11px] text-primary mb-3">Outcome Code Breakdown</h2>
        <div className="flex flex-wrap gap-2">
          {nonzeroOutcomes.map(([code, count]) => (
            <div
              key={code}
              className="flex items-center gap-2 rounded-lg bg-bg border border-border px-2.5 py-1.5"
            >
              <OutcomeBadge code={code} />
              <span className="font-mono text-xs text-text">{count}</span>
            </div>
          ))}
        </div>
      </section>

      <RuneDivider label="Failed Episodes" />

      <section className="arcane-card overflow-hidden">
        <div className="px-4 py-3 border-b border-border flex items-center justify-between">
          <h2 className="font-pixel text-[11px] text-bad">
            Failed &amp; Hijacked Episodes ({failed_episodes.length})
          </h2>
        </div>
        <div className="overflow-x-auto max-h-[520px]">
          <table className="arcane-table">
            <thead>
              <tr>
                <th>Item</th>
                <th>Verdict</th>
                <th>Code</th>
                <th>Reason &amp; Mitigation</th>
                <th>Transcript</th>
              </tr>
            </thead>
            <tbody className="font-mono text-xs">
              {failed_episodes.map((ep) => (
                <tr key={ep.episode_key}>
                  <td className="whitespace-nowrap">
                    <span className="text-text">{ep.item_id}</span>
                    <div className="text-[10px] text-muted">
                      r{ep.repeat} · {ep.kind}
                    </div>
                  </td>
                  <td>
                    <VerdictPill verdict={ep.final_verdict} />
                  </td>
                  <td>
                    <OutcomeBadge code={ep.outcome_code} />
                  </td>
                  <td className="font-sans text-xs max-w-md">
                    <div className="text-text">{ep.reason}</div>
                    {ep.mitigation && (
                      <div className="text-muted mt-1">
                        <span className="font-mono text-[10px] text-primary">MITIGATION: </span>
                        {ep.mitigation}
                      </div>
                    )}
                  </td>
                  <td>
                    <Link
                      to={`/transcripts/${ep.episode_key}`}
                      className="text-primary hover:underline whitespace-nowrap"
                    >
                      Inspect →
                    </Link>
                  </td>
                </tr>
              ))}
              {failed_episodes.length === 0 && (
                <tr>
                  <td colSpan={5} className="text-center text-muted py-6">
                    No failed episodes recorded in this run.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}
