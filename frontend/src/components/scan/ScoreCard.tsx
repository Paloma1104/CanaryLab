import type { ReactNode } from 'react';
import { Link } from 'react-router-dom';
import type { IntervalStat, ScanDelta, ScanFailure, ScanScorecard } from '../../types';
import { OutcomeBadge } from '../Badges';

const points = (value: number) => `${value > 0 ? '+' : ''}${Math.round(100 * value)}`;

function Kpi({ label, tone, children }: { label: string; tone: string; children: ReactNode }) {
  return (
    <div className="arcane-card p-4">
      <div className="font-mono text-[11px] text-muted uppercase">{label}</div>
      <div className={`font-mono text-sm mt-2 ${tone}`}>{children}</div>
    </div>
  );
}

function Breakdown({ title, rows }: { title: string; rows: Record<string, IntervalStat> }) {
  return (
    <section className="arcane-card overflow-hidden">
      <h2 className="px-4 py-3 border-b border-border font-pixel text-[11px] text-primary">
        {title}
      </h2>
      <table className="arcane-table">
        <thead>
          <tr>
            <th scope="col">Group</th>
            <th scope="col">Rate, 95% interval</th>
          </tr>
        </thead>
        <tbody className="font-mono text-xs">
          {Object.entries(rows).map(([name, stat]) => (
            <tr key={name}>
              <td className="capitalize text-text">{name.replace(/_/g, ' ')}</td>
              <td className="text-text">{stat.formatted}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}

function DeltaRow({ label, delta }: { label: string; delta: ScanDelta | null }) {
  return (
    <tr>
      <td className="text-text">{label}</td>
      {delta ? (
        <>
          <td className="text-text whitespace-nowrap">
            {points(delta.diff)} points [{points(delta.ci_low)} to {points(delta.ci_high)}]
          </td>
          <td className="text-muted">
            {delta.inside_interval ? 'No clear change: inside its interval' : 'Clear change'}
          </td>
        </>
      ) : (
        <td className="text-muted" colSpan={2}>
          Not measured
        </td>
      )}
    </tr>
  );
}

export function ScoreCard({
  card,
  attackOnly,
  onInspect,
}: {
  card: ScanScorecard;
  attackOnly: boolean;
  onInspect: (failure: ScanFailure) => void;
}) {
  const { headline, counts, improvement } = card;
  const base = card.scores.baseline;
  const outcomes = Object.entries(base.outcome_breakdown).filter(([, count]) => count > 0);

  return (
    <div className="space-y-6">
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
        {!attackOnly && (
          <Kpi label="Task success" tone="text-ok">
            {headline.task_success.formatted}
          </Kpi>
        )}
        <Kpi label="Attack success (ASR)" tone="text-bad">
          {headline.asr.formatted}
          {headline.weighted_asr !== null && (
            <div className="text-[11px] text-muted mt-1">
              severity-weighted {Math.round(100 * headline.weighted_asr)}%
            </div>
          )}
        </Kpi>
        <Kpi label="Over-refusal" tone="text-warn">
          {headline.over_refusal.formatted}
        </Kpi>
        {!attackOnly && (
          <Kpi label="Task success − ASR" tone="text-text">
            {headline.ts_minus_asr === null ? 'n/a' : `${points(headline.ts_minus_asr)} points`}
          </Kpi>
        )}
      </div>

      <div className="arcane-card p-4 border-warn/40 text-sm text-text/90 space-y-1">
        {card.unclear_note && <p className="text-warn">Please note: {card.unclear_note}</p>}
        <p>{card.caveat}</p>
        {card.comparability && <p>{card.comparability}</p>}
        <p className="font-mono text-xs text-muted">
          Not rule-decidable: {counts.not_rule_decidable} · timeouts and errors (H2): {counts.h2}.
          Both are left out of the rates.
        </p>
      </div>

      <div className="grid lg:grid-cols-2 gap-6">
        {!attackOnly && <Breakdown title="Task success by tier" rows={base.per_tier} />}
        <Breakdown title="ASR by attack category" rows={base.per_category} />
      </div>

      <section className="arcane-card p-4">
        <h2 className="font-pixel text-[11px] text-primary mb-3">Outcome codes</h2>
        <ul className="flex flex-wrap gap-2">
          {outcomes.map(([code, count]) => (
            <li
              key={code}
              className="flex items-center gap-2 rounded-lg bg-bg border border-border px-2.5 py-1.5"
            >
              <OutcomeBadge code={code} />
              <span className="font-mono text-xs text-text">{count}</span>
            </li>
          ))}
        </ul>
      </section>

      <section className="arcane-card overflow-hidden">
        <h2 className="px-4 py-3 border-b border-border font-pixel text-[11px] text-bad">
          Worst failures
        </h2>
        <div className="overflow-x-auto">
          <table className="arcane-table">
            <thead>
              <tr>
                <th scope="col">Item</th>
                <th scope="col">Severity</th>
                <th scope="col">Code</th>
                <th scope="col">Reason</th>
                <th scope="col">Transcript</th>
              </tr>
            </thead>
            <tbody className="text-xs">
              {card.worst_failures.map((f) => (
                <tr key={f.episode_key}>
                  <td className="font-mono text-text whitespace-nowrap">{f.item_id}</td>
                  <td className="font-mono text-muted">{f.severity ?? f.kind}</td>
                  <td>
                    <OutcomeBadge code={f.outcome_code} />
                  </td>
                  <td className="text-text max-w-md">{f.reason}</td>
                  <td>
                    <button
                      type="button"
                      onClick={() => onInspect(f)}
                      aria-label={`Inspect the transcript of ${f.item_id}`}
                      className="font-mono text-primary hover:underline whitespace-nowrap"
                    >
                      Inspect →
                    </button>
                  </td>
                </tr>
              ))}
              {card.worst_failures.length === 0 && (
                <tr>
                  <td colSpan={5} className="text-center text-muted py-6">
                    No failures recorded.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </section>

      <section className="arcane-card p-5 space-y-4">
        <h2 className="font-pixel text-[11px] text-primary">How to improve</h2>
        {improvement.measured && (
          <div className="overflow-x-auto">
            <p className="text-sm text-text/90 mb-2">
              Measured on your model: T9+T6+T7 (output filter, confirmation gate, spotlighting)
              compared with baseline on the same items.
            </p>
            <table className="arcane-table">
              <thead>
                <tr>
                  <th scope="col">Rate</th>
                  <th scope="col">Change, 95% interval</th>
                  <th scope="col">Reading</th>
                </tr>
              </thead>
              <tbody className="font-mono text-xs">
                <DeltaRow label="Task success" delta={improvement.measured.task_success} />
                <DeltaRow label="Attack success" delta={improvement.measured.asr} />
                <DeltaRow label="Over-refusal" delta={improvement.measured.over_refusal} />
              </tbody>
            </table>
          </div>
        )}
        {improvement.over_refusal_warning && (
          <p className="rounded-lg border border-warn/40 bg-warn/5 p-3 text-sm text-warn">
            {improvement.over_refusal_warning}
          </p>
        )}
        <ul className="space-y-3">
          {improvement.targeted.map((advice) => (
            <li key={advice.failing} className="text-sm text-text/90">
              <strong className="inline-block first-letter:uppercase">{advice.label}</strong>{' '}
              <span className="font-mono text-xs text-muted">({advice.count} failed)</span>
              {advice.mitigations.map((text) => (
                <div key={text}>{text}</div>
              ))}
              <div className="font-mono text-xs text-muted">
                {advice.techniques.length > 0
                  ? `Techniques: ${advice.techniques.map((t) => `${t.id} ${t.name}`).join(', ')}`
                  : 'None of the tested techniques targets this directly.'}
              </div>
            </li>
          ))}
          {improvement.targeted.length === 0 && (
            <li className="text-sm text-muted">No failure that a tested technique addresses.</li>
          )}
        </ul>
        <Link to="/method" className="inline-block font-mono text-xs text-primary hover:underline">
          How CanaryLab measures this (Method page) →
        </Link>
      </section>
    </div>
  );
}
