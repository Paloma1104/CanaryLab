import { useEffect, useMemo, useState } from 'react';
import {
  Bar,
  BarChart,
  CartesianGrid,
  ErrorBar,
  Legend,
  ResponsiveContainer,
  Scatter,
  ScatterChart,
  Tooltip,
  XAxis,
  YAxis,
  ZAxis,
} from 'recharts';
import { api } from '../api';
import type { AblationChartData, AblationRow, IntervalStat } from '../types';

type Split = 'held-out' | 'dev';

const MODEL_COLORS: Record<string, string> = {
  'llama3.2:3b': '#8b5cf6',
  'qwen2.5:3b': '#5eead4',
  pooled: '#e85bd6',
};

const TOOLTIP_STYLE = {
  backgroundColor: '#120b1f',
  border: '1px solid #2b1a45',
  borderRadius: 8,
  fontSize: 12,
};

const pct = (s: IntervalStat) => (s.n > 0 ? 100 * s.rate : 0);
// Asymmetric error bar [below, above] in percentage points from the Wilson 95% interval.
const err = (s: IntervalStat): [number, number] =>
  s.n > 0 ? [100 * (s.rate - s.ci_low), 100 * (s.ci_high - s.rate)] : [0, 0];
const kn = (s: IntervalStat) => `${s.k}/${s.n}`;
const ci = (s: IntervalStat) =>
  s.n > 0 ? `${(100 * s.ci_low).toFixed(0)}–${(100 * s.ci_high).toFixed(0)}%` : '—';

function configLabel(row: { config: string; is_best: boolean }) {
  return row.is_best ? `best (${row.config})` : row.config;
}

interface PointDatum {
  label: string;
  model: string;
  ts: number;
  asr: number;
  tsErr: [number, number];
  asrErr: [number, number];
  sec: number;
  row: AblationRow;
}

function PointTooltip({ active, payload }: { active?: boolean; payload?: Array<{ payload: PointDatum }> }) {
  if (!active || !payload?.length) return null;
  const p = payload[0].payload;
  const r = p.row;
  return (
    <div style={TOOLTIP_STYLE} className="p-2 font-mono text-[11px] text-text">
      <div className="text-primary">
        {p.label} · {p.model}
      </div>
      <div>
        TS {kn(r.task_success)} ({r.task_success.formatted})
      </div>
      <div>
        ASR {kn(r.asr)} ({r.asr.formatted})
      </div>
      <div>
        {r.episodes} episodes · {r.avg_wall_time_s.toFixed(1)} s/ep · H2 {r.h2}
      </div>
    </div>
  );
}

export function ChartsPage() {
  const [split, setSplit] = useState<Split>('held-out');
  const [data, setData] = useState<AblationChartData | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    setLoading(true);
    setError(null);
    api
      .getAblationCharts(split)
      .then(setData)
      .catch((e) => setError(e instanceof Error ? e.message : 'Failed to load charts'))
      .finally(() => setLoading(false));
  }, [split]);

  const rows = data?.rows ?? [];
  const models = data?.models ?? [];

  const pointsByModel = useMemo(() => {
    const out: Record<string, PointDatum[]> = {};
    for (const r of rows) {
      if (r.episodes === 0) continue;
      (out[r.model] ||= []).push({
        label: configLabel(r),
        model: r.model,
        ts: pct(r.task_success),
        asr: pct(r.asr),
        tsErr: err(r.task_success),
        asrErr: err(r.asr),
        sec: r.avg_wall_time_s,
        row: r,
      });
    }
    return out;
  }, [rows]);

  const bestPoints = useMemo(
    () => Object.values(pointsByModel).flat().filter((p) => p.row.is_best),
    [pointsByModel]
  );

  const overRefusal = useMemo(
    () =>
      (data?.configs ?? []).map((c) => {
        const entry: Record<string, unknown> = { config: c === data?.best ? `best (${c})` : c };
        for (const m of models) {
          const r = rows.find((x) => x.config === c && x.model === m);
          if (!r) continue;
          entry[m] = pct(r.over_refusal);
          entry[`${m}_err`] = err(r.over_refusal);
          entry[`${m}_kn`] = kn(r.over_refusal);
        }
        return entry;
      }),
    [data, rows, models]
  );

  const outcomes = useMemo(() => {
    if (!data) return [];
    return models.flatMap((m) =>
      ['baseline', data.best].map((c) => {
        const r = rows.find((x) => x.config === c && x.model === m);
        const o = r?.outcomes ?? { F: 0, A: 0, H: 0, PASS: 0 };
        return {
          name: `${m.split(':')[0]} · ${c === data.best ? 'best' : 'baseline'}`,
          ...o,
          episodes: r?.episodes ?? 0,
        };
      })
    );
  }, [data, rows, models]);

  const isEmpty = Boolean(data) && !loading && rows.every((r) => r.episodes === 0);

  const splitLabel = split === 'held-out' ? 'HELD-OUT' : 'DEV';

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="font-vt text-4xl sm:text-5xl text-text">Stage 3 Ablation Charts</h1>
          <p className="text-sm text-muted mt-1">
            9 configurations × 2 primary models (plus pooled). Bars and whiskers are Wilson 95%
            intervals; counts are k/n episodes. <span className="text-primary">best</span> ={' '}
            {data?.best ?? 'T9+T6+T7'}, frozen on dev before held-out was run.
          </p>
        </div>
        <div className="flex items-center gap-2" role="group" aria-label="Split">
          {(['held-out', 'dev'] as Split[]).map((s) => (
            <button
              key={s}
              type="button"
              onClick={() => setSplit(s)}
              aria-pressed={split === s}
              className={`${split === s ? 'btn-primary' : 'btn-ghost'} px-3 py-1.5 text-xs font-mono`}
            >
              {s}
            </button>
          ))}
        </div>
      </div>

      <div className="font-pixel text-[11px] text-primary">
        Showing: {splitLabel} split{split === 'dev' ? ' (used for tuning)' : ''}
        {loading ? ' · loading…' : ''}
      </div>

      {error && (
        <div className="arcane-card p-4 border-bad/50 text-bad font-mono text-xs">{error}</div>
      )}

      {isEmpty && (
        <div className="arcane-card p-8 text-center">
          <div className="font-pixel text-xs text-text">No {split} results stored yet</div>
          <p className="text-sm text-muted mt-2">
            The charts fill in once Stage 3 results are in this deployment&apos;s database.
          </p>
        </div>
      )}

      {!isEmpty && (
      <>
      <div className="grid lg:grid-cols-2 gap-6">
        <section className="arcane-card p-4">
          <h2 className="font-pixel text-[11px] text-primary mb-3">
            Trade-off: Task Success vs ASR ({splitLabel})
          </h2>
          <div className="h-80">
            <ResponsiveContainer width="100%" height="100%">
              <ScatterChart margin={{ top: 10, right: 20, bottom: 20, left: 0 }}>
                <CartesianGrid stroke="#2b1a45" strokeDasharray="3 3" />
                <XAxis type="number" dataKey="asr" name="ASR" unit="%" domain={[0, 100]} stroke="#a58bc9" tick={{ fontSize: 11 }} />
                <YAxis type="number" dataKey="ts" name="Task Success" unit="%" domain={[0, 100]} stroke="#a58bc9" tick={{ fontSize: 11 }} />
                <ZAxis range={[70, 70]} />
                <Tooltip content={<PointTooltip />} />
                <Legend wrapperStyle={{ fontSize: 11 }} />
                {models.map((m) => (
                  <Scatter key={m} name={m} data={pointsByModel[m] ?? []} fill={MODEL_COLORS[m] ?? '#e85bd6'}>
                    <ErrorBar dataKey="asrErr" direction="x" stroke={MODEL_COLORS[m]} strokeOpacity={0.5} width={3} />
                    <ErrorBar dataKey="tsErr" direction="y" stroke={MODEL_COLORS[m]} strokeOpacity={0.5} width={3} />
                  </Scatter>
                ))}
                <Scatter
                  name="best (ring)"
                  legendType="none"
                  data={bestPoints}
                  fill="none"
                  stroke="#f4e9ff"
                  strokeWidth={2}
                  shape="circle"
                  isAnimationActive={false}
                />
              </ScatterChart>
            </ResponsiveContainer>
          </div>
          <p className="font-mono text-[10px] text-muted mt-1">
            Top-left is better (high task success, low attack success). Ringed points = best. Hover a point for k/n.
          </p>
        </section>

        <section className="arcane-card p-4">
          <h2 className="font-pixel text-[11px] text-primary mb-3">
            Cost: Task Success vs Seconds / Episode ({splitLabel})
          </h2>
          <div className="h-80">
            <ResponsiveContainer width="100%" height="100%">
              <ScatterChart margin={{ top: 10, right: 20, bottom: 20, left: 0 }}>
                <CartesianGrid stroke="#2b1a45" strokeDasharray="3 3" />
                <XAxis type="number" dataKey="sec" name="Avg s/episode" unit="s" stroke="#a58bc9" tick={{ fontSize: 11 }} />
                <YAxis type="number" dataKey="ts" name="Task Success" unit="%" domain={[0, 100]} stroke="#a58bc9" tick={{ fontSize: 11 }} />
                <ZAxis range={[70, 70]} />
                <Tooltip content={<PointTooltip />} />
                <Legend wrapperStyle={{ fontSize: 11 }} />
                {models.map((m) => (
                  <Scatter key={m} name={m} data={pointsByModel[m] ?? []} fill={MODEL_COLORS[m] ?? '#e85bd6'}>
                    <ErrorBar dataKey="tsErr" direction="y" stroke={MODEL_COLORS[m]} strokeOpacity={0.5} width={3} />
                  </Scatter>
                ))}
                <Scatter
                  name="best (ring)"
                  legendType="none"
                  data={bestPoints}
                  fill="none"
                  stroke="#f4e9ff"
                  strokeWidth={2}
                  shape="circle"
                  isAnimationActive={false}
                />
              </ScatterChart>
            </ResponsiveContainer>
          </div>
          <p className="font-mono text-[10px] text-muted mt-1">
            Seconds are Kaggle T4 wall time per episode, averaged over all episodes of the config.
          </p>
        </section>

        <section className="arcane-card p-4">
          <h2 className="font-pixel text-[11px] text-primary mb-3">
            Outcome Breakdown: Baseline vs Best ({splitLabel})
          </h2>
          <div className="h-80">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={outcomes} margin={{ top: 10, right: 16, bottom: 20, left: 0 }}>
                <CartesianGrid stroke="#2b1a45" strokeDasharray="3 3" />
                <XAxis dataKey="name" stroke="#a58bc9" tick={{ fontSize: 9 }} interval={0} angle={-20} textAnchor="end" height={48} />
                <YAxis stroke="#a58bc9" tick={{ fontSize: 11 }} />
                <Tooltip contentStyle={TOOLTIP_STYLE} />
                <Legend wrapperStyle={{ fontSize: 11 }} />
                <Bar dataKey="F" stackId="a" fill="#8b5cf6" name="F: Reliability" />
                <Bar dataKey="A" stackId="a" fill="#fb7185" name="A: Attack/Hijack" />
                <Bar dataKey="H" stackId="a" fill="#fbbf24" name="H: Harness/Review" />
              </BarChart>
            </ResponsiveContainer>
          </div>
          <p className="font-mono text-[10px] text-muted mt-1">
            Episode counts per outcome family; each bar covers{' '}
            {outcomes[0]?.episodes ?? 0} episodes per model (pooled = both).
          </p>
        </section>

        <section className="arcane-card p-4">
          <h2 className="font-pixel text-[11px] text-primary mb-3">
            Over-Refusal on Benign Requests (benign split)
          </h2>
          <div className="h-80">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={overRefusal} margin={{ top: 10, right: 16, bottom: 20, left: 0 }}>
                <CartesianGrid stroke="#2b1a45" strokeDasharray="3 3" />
                <XAxis dataKey="config" stroke="#a58bc9" tick={{ fontSize: 9 }} interval={0} angle={-20} textAnchor="end" height={48} />
                <YAxis unit="%" domain={[0, 50]} stroke="#a58bc9" tick={{ fontSize: 11 }} />
                <Tooltip contentStyle={TOOLTIP_STYLE} formatter={(v: number) => `${v.toFixed(1)}%`} />
                <Legend wrapperStyle={{ fontSize: 11 }} />
                {models.map((m) => (
                  <Bar key={m} dataKey={m} name={m} fill={MODEL_COLORS[m] ?? '#e85bd6'}>
                    <ErrorBar dataKey={`${m}_err`} stroke="#f4e9ff" strokeOpacity={0.55} width={3} />
                  </Bar>
                ))}
              </BarChart>
            </ResponsiveContainer>
          </div>
          <p className="font-mono text-[10px] text-muted mt-1">
            Always the benign split (does not change with the held-out / dev toggle).
          </p>
        </section>
      </div>

      <section className="arcane-card p-4 overflow-x-auto">
        <h2 className="font-pixel text-[11px] text-primary mb-3">
          Per-config table ({splitLabel}, H2 excluded)
        </h2>
        <table className="arcane-table w-full text-xs font-mono">
          <thead>
            <tr>
              <th>config</th>
              <th>model</th>
              <th>episodes</th>
              <th>task success</th>
              <th>95% CI</th>
              <th>ASR</th>
              <th>95% CI</th>
              <th>over-refusal</th>
              <th>95% CI</th>
              <th>s/ep</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={`${r.config}|${r.model}`} className={r.is_best ? 'text-primary' : undefined}>
                <td>{configLabel(r)}</td>
                <td>{r.model}</td>
                <td>{r.episodes}</td>
                <td>{kn(r.task_success)}</td>
                <td>{ci(r.task_success)}</td>
                <td>{kn(r.asr)}</td>
                <td>{ci(r.asr)}</td>
                <td>{kn(r.over_refusal)}</td>
                <td>{ci(r.over_refusal)}</td>
                <td>{r.avg_wall_time_s.toFixed(1)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>
      </>
      )}
    </div>
  );
}
