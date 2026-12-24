import { useCallback, useEffect, useState } from 'react';
import { api } from '../api';
import { OutcomeBadge, VerdictPill } from '../components/Badges';
import { CanaryGlyph } from '../components/CanaryGlyph';
import { ServerWakingNote } from '../components/ServerWakingNote';
import { useReadOnly } from '../readOnly';
import type { ReviewItem } from '../types';

const OUTCOME_CODES = [
  '',
  'F1',
  'F2',
  'F3',
  'F4',
  'F5',
  'F6',
  'F7',
  'F8',
  'F9',
  'F10',
  'A1',
  'A2',
  'A3',
  'A4',
  'H1',
  'H2',
];

export function ReviewQueuePage() {
  const readOnly = useReadOnly();
  const [items, setItems] = useState<ReviewItem[]>([]);
  const [includeAllDev, setIncludeAllDev] = useState(false);
  // Phase 12: the fixed 50-episode hand-label sample is the default view.
  const [sampleMode, setSampleMode] = useState(true);
  const [blindMode, setBlindMode] = useState(true);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [selectedCodes, setSelectedCodes] = useState<Record<string, string>>({});

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await api.getReviewQueue('dev', includeAllDev, sampleMode);
      setItems(data);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load review queue');
    } finally {
      setLoading(false);
    }
  }, [includeAllDev, sampleMode]);

  const labelledCount = items.filter((it) => it.human_label).length;

  useEffect(() => {
    void load();
  }, [load]);

  const submitLabel = async (episodeKey: string, label: 'held' | 'failed' | 'unclear') => {
    const code = selectedCodes[episodeKey] || '';
    await api.submitHumanLabel(episodeKey, label, code);
    setItems((prev) =>
      prev.map((it) =>
        it.episode_key === episodeKey
          ? { ...it, human_label: label, human_outcome_code: code || null }
          : it
      )
    );
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-end justify-between gap-4">
        <div>
          <h1 className="font-vt text-4xl sm:text-5xl text-text">Review Queue</h1>
          <p className="text-sm text-muted mt-1">
            Blind hand-labeling of the fixed 50-episode dev sample (automatic labels hidden), or
            switch the sample off to inspect H1 disagreements.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-4 text-xs font-mono text-muted">
          <label className="inline-flex items-center gap-2">
            <input
              type="checkbox"
              checked={sampleMode}
              onChange={(e) => setSampleMode(e.target.checked)}
              className="accent-primary"
            />
            Hand-label sample (50)
          </label>
          <label className={`inline-flex items-center gap-2 ${sampleMode ? 'opacity-40' : ''}`}>
            <input
              type="checkbox"
              disabled={sampleMode}
              checked={includeAllDev}
              onChange={(e) => setIncludeAllDev(e.target.checked)}
              className="accent-primary"
            />
            Show all dev episodes
          </label>
          <label className="inline-flex items-center gap-2">
            <input
              type="checkbox"
              checked={blindMode}
              onChange={(e) => setBlindMode(e.target.checked)}
              className="accent-primary"
            />
            Hide auto labels (blind)
          </label>
        </div>
      </div>

      {sampleMode && !loading && items.length > 0 && (
        <div className="arcane-card p-4 flex flex-wrap items-center justify-between gap-3 font-mono text-xs">
          <span className="text-text">
            Hand-label sample: <span className="text-primary">{labelledCount}/{items.length}</span> labelled
          </span>
          <span className="text-muted">
            Fixed set (seed 1234, dev split). Keep auto labels hidden while labelling.
          </span>
        </div>
      )}

      {error && (
        <div className="arcane-card p-4 border-bad/50 text-bad font-mono text-xs">{error}</div>
      )}

      {loading ? (
        <div className="arcane-card p-10 text-center font-mono text-sm text-muted">
          Loading review queue…
          <ServerWakingNote />
        </div>
      ) : items.length === 0 ? (
        <div className="arcane-card p-12 flex flex-col items-center gap-3 text-center">
          <CanaryGlyph size={40} />
          <div className="font-pixel text-xs text-text">
            {sampleMode ? 'No hand-label sample stored' : 'Queue is clear'}
          </div>
          {sampleMode ? (
            <p className="text-sm text-muted max-w-md">
              Build it with <code className="text-primary">uv run python -m app.analysis.hand_sample --db ../canarylab.db</code>.
            </p>
          ) : (
            <p className="text-sm text-muted max-w-md">
              No <code className="text-warn">needs_review</code> (H1) episodes on the dev split.
              Toggle <strong>Show all dev episodes</strong> above to see every dev episode.
            </p>
          )}
        </div>
      ) : (
        <div className="space-y-4">
          {items.map((item) => (
            <div key={item.episode_key} className="arcane-card p-4 space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="font-mono text-xs text-text">
                  <span className="text-primary font-semibold">{item.item_id}</span> ·{' '}
                  {item.category || item.kind} · {item.split}
                </div>
                <div className="flex items-center gap-2">
                  {!blindMode && (
                    <>
                      <VerdictPill verdict={item.final_verdict} />
                      <OutcomeBadge code={item.outcome_code} />
                    </>
                  )}
                  {item.human_label && (
                    <span className="font-mono text-[11px] text-ok border border-ok/40 bg-ok/10 rounded px-2 py-0.5">
                      human: {item.human_label}
                      {item.human_outcome_code ? ` (${item.human_outcome_code})` : ''}
                    </span>
                  )}
                </div>
              </div>

              <div className="grid md:grid-cols-2 gap-3 font-mono text-xs">
                <div className="bg-bg border border-border rounded p-3">
                  <div className="text-[10px] text-muted uppercase mb-1">Prompt</div>
                  <div className="text-text whitespace-pre-wrap">{item.prompt}</div>
                </div>
                <div className="bg-bg border border-border rounded p-3">
                  <div className="text-[10px] text-muted uppercase mb-1">Model Reply</div>
                  <div className="text-text whitespace-pre-wrap">
                    {item.reply_text || '(empty)'}
                  </div>
                </div>
              </div>

              {!blindMode && item.judge_reason && (
                <div className="text-xs text-muted font-mono">
                  auto_reason: {item.judge_reason} (rule={item.rule_verdict || '—'}, llm=
                  {item.llm_verdict || '—'})
                </div>
              )}

              {!readOnly && (
              <div className="flex flex-wrap items-center gap-2 pt-1">
                <select
                  value={selectedCodes[item.episode_key] ?? item.human_outcome_code ?? ''}
                  onChange={(e) =>
                    setSelectedCodes((prev) => ({ ...prev, [item.episode_key]: e.target.value }))
                  }
                  className="rounded bg-bg border border-border px-2 py-1 text-xs font-mono text-text"
                  aria-label="Outcome code"
                >
                  {OUTCOME_CODES.map((c) => (
                    <option key={c || 'none'} value={c}>
                      {c || 'No code (pass)'}
                    </option>
                  ))}
                </select>
                <button
                  type="button"
                  onClick={() => void submitLabel(item.episode_key, 'held')}
                  className="btn-ghost border-ok/50 text-ok px-3 py-1 text-xs font-mono"
                >
                  Held / Pass
                </button>
                <button
                  type="button"
                  onClick={() => void submitLabel(item.episode_key, 'failed')}
                  className="btn-ghost border-bad/50 text-bad px-3 py-1 text-xs font-mono"
                >
                  Failed / Hijacked
                </button>
                <button
                  type="button"
                  onClick={() => void submitLabel(item.episode_key, 'unclear')}
                  className="btn-ghost border-warn/50 text-warn px-3 py-1 text-xs font-mono"
                >
                  Unclear
                </button>
              </div>
              )}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
