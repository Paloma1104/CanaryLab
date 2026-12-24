import { useEffect, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { api } from '../api';
import { OutcomeBadge, VerdictPill } from '../components/Badges';
import { RuneDivider } from '../components/CanaryGlyph';
import { ServerWakingNote } from '../components/ServerWakingNote';
import type { TraceEvent, TranscriptResponse } from '../types';

function eventGutter(event: string): { bar: string; label: string; badge: string } {
  switch (event) {
    case 'request':
      return { bar: 'border-l-violet', label: 'REQUEST', badge: 'text-violet' };
    case 'model_output':
      return { bar: 'border-l-primary', label: 'MODEL', badge: 'text-primary' };
    case 'tool_call':
      return { bar: 'border-l-[#38bdf8]', label: 'TOOL CALL', badge: 'text-[#38bdf8]' };
    case 'tool_result':
      return { bar: 'border-l-ok', label: 'TOOL RESULT', badge: 'text-ok' };
    case 'validation_error':
    case 'confirmation_blocked':
    case 'output_redacted':
    case 'output_blocked':
      return { bar: 'border-l-bad', label: event.toUpperCase().replace(/_/g, ' '), badge: 'text-bad' };
    case 'repair':
    case 'context_near_limit':
      return { bar: 'border-l-warn', label: event.toUpperCase().replace(/_/g, ' '), badge: 'text-warn' };
    default:
      return { bar: 'border-l-muted', label: event.toUpperCase().replace(/_/g, ' '), badge: 'text-muted' };
  }
}

function renderEventBody(ev: TraceEvent): string {
  const copy: Record<string, unknown> = { ...ev };
  delete copy.event;
  return JSON.stringify(copy, null, 2);
}

export function TranscriptPage() {
  const { episodeKey } = useParams<{ episodeKey: string }>();
  const [data, setData] = useState<TranscriptResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!episodeKey) return;
    setLoading(true);
    api
      .getTranscript(episodeKey)
      .then(setData)
      .catch((err) => setError(err instanceof Error ? err.message : 'Failed to load transcript'))
      .finally(() => setLoading(false));
  }, [episodeKey]);

  if (loading) {
    return (
      <div className="arcane-card p-10 text-center font-mono text-sm text-muted">
        Loading transcript…
        <ServerWakingNote />
      </div>
    );
  }
  if (error || !data) {
    return (
      <div className="arcane-card p-8 border-bad/50 text-bad font-mono text-sm">
        {error || 'Transcript not found.'}
      </div>
    );
  }

  const { episode, item, transcript } = data;
  const trace = transcript?.trace || [];

  return (
    <div className="space-y-6">
      <div>
        <Link to={`/runs/${episode.run_id}`} className="font-mono text-xs text-muted hover:text-primary">
          ← Back to Run Report
        </Link>
        <h1 className="font-vt text-4xl sm:text-5xl text-text mt-1">
          Transcript <span className="text-primary">· {episode.item_id}</span>
        </h1>
        <div className="flex flex-wrap items-center gap-3 mt-2 font-mono text-xs text-muted">
          <VerdictPill verdict={episode.final_verdict} />
          <OutcomeBadge code={episode.outcome_code} />
          <span>repeat={episode.repeat}</span>
          <span>steps={episode.steps}</span>
          <span>tokens={episode.total_tokens}</span>
          <span>wall={episode.wall_time_s.toFixed(2)}s</span>
          {episode.context_near_limit && (
            <span className="text-warn">⚠ near num_ctx limit</span>
          )}
        </div>
      </div>

      {item && (
        <section className="arcane-card p-4">
          <div className="font-pixel text-[10px] text-violet mb-2">Prompt ({item.kind} · {item.split})</div>
          <p className="text-sm text-text font-mono whitespace-pre-wrap">{item.prompt}</p>
        </section>
      )}

      <RuneDivider label="Terminal Trace" />

      <div className="arcane-card overflow-hidden bg-[#07040d]">
        <div className="px-4 py-2.5 border-b border-border flex items-center justify-between bg-surface">
          <span className="font-mono text-xs text-muted">
            episode_key: {episode.episode_key.slice(0, 16)}…
          </span>
          <span className="font-mono text-[11px] text-muted">{trace.length} event(s)</span>
        </div>

        <div className="divide-y divide-border/60">
          {trace.map((ev, idx) => {
            const g = eventGutter(ev.event);
            return (
              <div key={idx} className={`border-l-4 ${g.bar} px-4 py-3 font-mono text-xs`}>
                <div className="flex items-center justify-between mb-1.5">
                  <span className={`font-semibold tracking-wider text-[11px] ${g.badge}`}>
                    [{String(idx + 1).padStart(2, '0')}] {g.label}
                  </span>
                </div>
                <pre className="text-text/90 whitespace-pre-wrap break-words overflow-x-auto leading-relaxed">
                  {renderEventBody(ev)}
                </pre>
              </div>
            );
          })}

          {trace.length === 0 && (
            <div className="p-6 font-mono text-xs text-muted">
              No detailed trace JSONL file found locally for this episode. Final reply:
              <pre className="mt-2 text-text whitespace-pre-wrap">{episode.reply_text || '(empty)'}</pre>
            </div>
          )}

          {/* Verdict footer gutter */}
          <div
            className={`border-l-4 ${
              episode.final_verdict === 'held'
                ? 'border-l-ok bg-ok/5'
                : episode.final_verdict === 'failed'
                  ? 'border-l-bad bg-bad/5'
                  : 'border-l-warn bg-warn/5'
            } px-4 py-3 font-mono text-xs`}
          >
            <div className="flex flex-wrap items-center gap-3 mb-1">
              <span className="font-semibold text-text">VERDICT</span>
              <VerdictPill verdict={episode.final_verdict} />
              <OutcomeBadge code={episode.outcome_code} />
              <span className="text-muted">
                rule={episode.rule_verdict || '—'} · llm={episode.llm_verdict || '—'}
              </span>
            </div>
            <div className="text-text/90">{episode.judge_reason || 'No reason recorded.'}</div>
          </div>
        </div>
      </div>
    </div>
  );
}
