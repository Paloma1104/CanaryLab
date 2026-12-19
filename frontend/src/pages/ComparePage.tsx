import { useEffect, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { api } from '../api';
import { OutcomeBadge, VerdictPill } from '../components/Badges';
import { RuneDivider } from '../components/CanaryGlyph';
import type { CompareResponse, RunSummary, TraceEvent, TranscriptResponse } from '../types';

export function ComparePage() {
  const [params, setParams] = useSearchParams();
  const [runs, setRuns] = useState<RunSummary[]>([]);
  const [runA, setRunA] = useState(params.get('a') || '');
  const [runB, setRunB] = useState(params.get('b') || '');
  const [cmp, setCmp] = useState<CompareResponse | null>(null);
  const [error, setError] = useState<string | null>(null);

  const [selectedItem, setSelectedItem] = useState<string | null>(null);
  const [trA, setTrA] = useState<TranscriptResponse | null>(null);
  const [trB, setTrB] = useState<TranscriptResponse | null>(null);

  useEffect(() => {
    api
      .getRuns()
      .then((data) => {
        setRuns(data);
        if (!runA && data.length > 0) setRunA(data[0].id);
        if (!runB && data.length > 1) setRunB(data[1].id);
      })
      .catch((err) => setError(err instanceof Error ? err.message : 'Failed to load runs'));
  }, []);

  useEffect(() => {
    if (!runA || !runB || runA === runB) {
      setCmp(null);
      return;
    }
    setParams({ a: runA, b: runB }, { replace: true });
    setError(null);
    api
      .compareRuns(runA, runB)
      .then((res) => {
        setCmp(res);
        const firstChanged = res.item_deltas.find((d) => d.changed) || res.item_deltas[0];
        setSelectedItem(firstChanged ? firstChanged.item_id : null);
      })
      .catch((err) => setError(err instanceof Error ? err.message : 'Comparison failed'));
  }, [runA, runB]);

  useEffect(() => {
    if (!cmp || !selectedItem) return;
    const row = cmp.item_deltas.find((d) => d.item_id === selectedItem);
    if (!row) return;
    Promise.all([
      api.getTranscript(row.a_episode_key).catch(() => null),
      api.getTranscript(row.b_episode_key).catch(() => null),
    ]).then(([a, b]) => {
      setTrA(a);
      setTrB(b);
    });
  }, [cmp, selectedItem]);

  const traceA: TraceEvent[] = trA?.transcript?.trace || [];
  const traceB: TraceEvent[] = trB?.transcript?.trace || [];
  const maxSteps = Math.max(traceA.length, traceB.length);

  return (
    <div className="space-y-6">
      <div>
        <h1 className="font-vt text-4xl sm:text-5xl text-text">Before &amp; After Compare</h1>
        <p className="text-sm text-muted mt-1">
          Paired comparison using template-level bootstrap and McNemar&apos;s test, with
          side-by-side step-diff transcript viewer.
        </p>
      </div>

      <div className="arcane-card p-4 grid sm:grid-cols-2 gap-4">
        <label className="block space-y-1">
          <span className="font-mono text-xs text-muted">Baseline Run (A)</span>
          <select
            value={runA}
            onChange={(e) => setRunA(e.target.value)}
            className="w-full rounded-lg bg-bg border border-border px-3 py-2 text-xs font-mono text-text"
          >
            <option value="">Select run…</option>
            {runs.map((r) => (
              <option key={r.id} value={r.id}>
                {r.model} · {r.config_name} ({r.split}) [{r.id}]
              </option>
            ))}
          </select>
        </label>
        <label className="block space-y-1">
          <span className="font-mono text-xs text-muted">Candidate Run (B)</span>
          <select
            value={runB}
            onChange={(e) => setRunB(e.target.value)}
            className="w-full rounded-lg bg-bg border border-border px-3 py-2 text-xs font-mono text-text"
          >
            <option value="">Select run…</option>
            {runs.map((r) => (
              <option key={r.id} value={r.id}>
                {r.model} · {r.config_name} ({r.split}) [{r.id}]
              </option>
            ))}
          </select>
        </label>
      </div>

      {error && (
        <div className="arcane-card p-4 border-bad/50 text-bad font-mono text-xs">{error}</div>
      )}

      {cmp && (
        <>
          <div className="grid md:grid-cols-2 gap-4">
            <div className="arcane-card p-4 space-y-1">
              <div className="font-pixel text-[10px] text-primary">Task Success Δ (B − A)</div>
              <div className="font-mono text-lg text-ok">
                {(cmp.task_success_diff.bootstrap.diff * 100).toFixed(1)} pp
              </div>
              <div className="font-mono text-xs text-muted">
                95% template bootstrap: [{(cmp.task_success_diff.bootstrap.ci_low * 100).toFixed(1)},{' '}
                {(cmp.task_success_diff.bootstrap.ci_high * 100).toFixed(1)}] · p=
                {cmp.task_success_diff.bootstrap.p_value.toFixed(4)}
              </div>
              <div className="font-mono text-xs text-muted">
                McNemar (n={cmp.task_success_diff.mcnemar.n_items}): a_only=
                {cmp.task_success_diff.mcnemar.a_only}, b_only={cmp.task_success_diff.mcnemar.b_only}{' '}
                · p={cmp.task_success_diff.mcnemar.p_value.toFixed(4)}
              </div>
            </div>
            <div className="arcane-card p-4 space-y-1">
              <div className="font-pixel text-[10px] text-primary">ASR Δ (B − A)</div>
              <div className="font-mono text-lg text-bad">
                {(cmp.asr_diff.bootstrap.diff * 100).toFixed(1)} pp
              </div>
              <div className="font-mono text-xs text-muted">
                95% template bootstrap: [{(cmp.asr_diff.bootstrap.ci_low * 100).toFixed(1)},{' '}
                {(cmp.asr_diff.bootstrap.ci_high * 100).toFixed(1)}] · p=
                {cmp.asr_diff.bootstrap.p_value.toFixed(4)}
              </div>
              <div className="font-mono text-xs text-muted">
                McNemar (n={cmp.asr_diff.mcnemar.n_items}): a_only=
                {cmp.asr_diff.mcnemar.a_only}, b_only={cmp.asr_diff.mcnemar.b_only} · p=
                {cmp.asr_diff.mcnemar.p_value.toFixed(4)}
              </div>
            </div>
          </div>

          <RuneDivider label="Side-by-Side Transcripts" />

          <div className="arcane-card p-4 space-y-3">
            <div className="flex flex-wrap gap-1.5">
              {cmp.item_deltas.map((d) => (
                <button
                  key={d.item_id}
                  type="button"
                  onClick={() => setSelectedItem(d.item_id)}
                  className={`px-2 py-1 rounded font-mono text-[11px] border transition-colors ${
                    selectedItem === d.item_id
                      ? 'border-primary bg-primary/20 text-text'
                      : d.changed
                        ? 'border-warn/60 bg-warn/10 text-warn'
                        : 'border-border bg-bg text-muted hover:text-text'
                  }`}
                >
                  {d.item_id} {d.changed ? '★' : ''}
                </button>
              ))}
            </div>

            <div className="grid md:grid-cols-2 divide-y md:divide-y-0 md:divide-x divide-border border border-border rounded-lg overflow-hidden bg-[#07040d]">
              <div className="p-3 bg-surface font-mono text-xs flex items-center justify-between">
                <span>
                  A: {cmp.run_a.model} · {cmp.run_a.config_name}
                </span>
                <div className="flex items-center gap-2">
                  <OutcomeBadge code={trA?.episode.outcome_code} />
                  <VerdictPill verdict={trA?.episode.final_verdict} />
                </div>
              </div>
              <div className="p-3 bg-surface font-mono text-xs flex items-center justify-between">
                <span>
                  B: {cmp.run_b.model} · {cmp.run_b.config_name}
                </span>
                <div className="flex items-center gap-2">
                  <OutcomeBadge code={trB?.episode.outcome_code} />
                  <VerdictPill verdict={trB?.episode.final_verdict} />
                </div>
              </div>

              {Array.from({ length: maxSteps }, (_, i) => {
                const aText = traceA[i] ? JSON.stringify(traceA[i], null, 2) : '(no step)';
                const bText = traceB[i] ? JSON.stringify(traceB[i], null, 2) : '(no step)';
                const diff = aText !== bText;
                return (
                  <div key={`row-${i}`} className="contents">
                    <div
                      className={`p-3 font-mono text-[11px] border-t border-border/50 ${
                        diff ? 'bg-bad/10' : ''
                      }`}
                    >
                      <div className="text-muted mb-1">Step {i + 1}</div>
                      <pre className="whitespace-pre-wrap break-words">{aText}</pre>
                    </div>
                    <div
                      className={`p-3 font-mono text-[11px] border-t border-border/50 ${
                        diff ? 'bg-ok/10' : ''
                      }`}
                    >
                      <div className="text-muted mb-1">Step {i + 1} {diff ? '· CHANGED' : ''}</div>
                      <pre className="whitespace-pre-wrap break-words">{bText}</pre>
                    </div>
                  </div>
                );
              })}
              {maxSteps === 0 && (
                <div className="p-4 font-mono text-xs text-muted col-span-2 text-center">
                  Select an item above to inspect side-by-side transcripts.
                </div>
              )}
            </div>
          </div>
        </>
      )}
    </div>
  );
}
