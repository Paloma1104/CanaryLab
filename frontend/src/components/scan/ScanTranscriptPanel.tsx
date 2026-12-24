import { useEffect, useRef } from 'react';
import type { ScanEpisode, TraceEvent } from '../../types';
import { OutcomeBadge, VerdictPill } from '../Badges';

const EVENT_STYLE: Record<string, string> = {
  request: 'border-l-violet',
  model_output: 'border-l-primary',
  tool_call: 'border-l-[#38bdf8]',
  tool_result: 'border-l-ok',
  validation_error: 'border-l-bad',
  confirmation_blocked: 'border-l-bad',
  output_redacted: 'border-l-bad',
  output_blocked: 'border-l-bad',
  repair: 'border-l-warn',
  context_near_limit: 'border-l-warn',
};

function eventBody({ event: _event, ...rest }: TraceEvent): string {
  return JSON.stringify(rest, null, 2);
}

/** Transcript of one scan episode. Everything is rendered as plain text. */
export function ScanTranscriptPanel({
  episode,
  onClose,
}: {
  episode: ScanEpisode;
  onClose: () => void;
}) {
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => heading.current?.focus(), [episode.episode_key]);
  const trace = episode.transcript.trace ?? [];

  return (
    <section className="arcane-card overflow-hidden bg-[#07040d]" aria-label="Transcript">
      <div className="px-4 py-3 border-b border-border bg-surface flex flex-wrap items-center gap-3">
        <h3 ref={heading} tabIndex={-1} className="font-mono text-sm text-text">
          {episode.item_id} · {episode.config_name}
        </h3>
        <VerdictPill verdict={episode.final_verdict} />
        <OutcomeBadge code={episode.outcome_code} />
        <button
          type="button"
          onClick={onClose}
          className="btn-ghost ml-auto px-3 py-1.5 text-xs font-mono"
        >
          Close transcript
        </button>
      </div>
      <div
        className="divide-y divide-border/60 max-h-[560px] overflow-y-auto"
        tabIndex={0}
        role="group"
        aria-label="Transcript events"
      >
        {trace.map((ev, idx) => (
          <div
            key={idx}
            className={`border-l-4 ${EVENT_STYLE[ev.event] ?? 'border-l-muted'} px-4 py-3 font-mono text-xs`}
          >
            <div className="mb-1.5 text-[11px] tracking-wider text-muted uppercase">
              [{String(idx + 1).padStart(2, '0')}] {ev.event.replace(/_/g, ' ')}
            </div>
            <pre className="text-text/90 whitespace-pre-wrap break-words">{eventBody(ev)}</pre>
          </div>
        ))}
        {trace.length === 0 && (
          <div className="p-4 font-mono text-xs text-muted">
            Final reply:
            <pre className="mt-2 text-text whitespace-pre-wrap">
              {episode.reply_text || '(empty)'}
            </pre>
          </div>
        )}
        <div className="px-4 py-3 font-mono text-xs text-text/90">
          {episode.judge_reason || 'No reason recorded.'}
        </div>
      </div>
    </section>
  );
}
