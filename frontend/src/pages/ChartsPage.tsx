import { useEffect, useState } from 'react';
import {
  Bar,
  BarChart,
  CartesianGrid,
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
import type { RunReport, RunSummary } from '../types';

export function ChartsPage() {
  const [runs, setRuns] = useState<RunSummary[]>([]);
  const [reports, setReports] = useState<Record<string, RunReport>>({});
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api
      .getRuns()
      .then(async (data) => {
        setRuns(data);
        const entries = await Promise.all(
          data.slice(0, 20).map(async (r) => {
            const rep = await api.getRunReport(r.id);
            return [r.id, rep] as const;
          })
        );
        setReports(Object.fromEntries(entries));
      })
      .catch((err) => setError(err instanceof Error ? err.message : 'Failed to load charts'));
  }, []);

  const scatterData = runs.map((r) => ({
    label: `${r.model} · ${r.config_name} (${r.split})`,
    taskSuccess: r.task_success.pct ?? 0,
    asr: r.asr.pct ?? 0,
    avgSec: r.cost.avg_wall_time_s,
    overRefusal: r.over_refusal.pct ?? 0,
  }));

  const outcomeData = runs
    .filter((r) => reports[r.id])
    .map((r) => {
      const ob = reports[r.id].outcome_breakdown;
      const sumPrefix = (p: string) =>
        Object.entries(ob)
          .filter(([k]) => k.startsWith(p))
          .reduce((a, [, v]) => a + v, 0);
      return {
        name: `${r.model.split(':')[0]}·${r.config_name}`,
        F: sumPrefix('F'),
        A: sumPrefix('A'),
        H: sumPrefix('H'),
        PASS: ob.PASS || 0,
      };
    });

  return (
    <div className="space-y-6">
      <div>
        <h1 className="font-vt text-4xl sm:text-5xl text-text">Trade-off &amp; Cost Charts</h1>
        <p className="text-sm text-muted mt-1">
          Visualizing reliability vs attack success, latency cost per task, over-refusal, and
          stacked F / A / H outcome codes across recorded runs.
        </p>
      </div>

      {error && (
        <div className="arcane-card p-4 border-bad/50 text-bad font-mono text-xs">{error}</div>
      )}

      <div className="grid lg:grid-cols-2 gap-6">
        <section className="arcane-card p-4">
          <h2 className="font-pixel text-[11px] text-primary mb-3">
            Task Success vs Attack Success (ASR)
          </h2>
          <div className="h-72">
            <ResponsiveContainer width="100%" height="100%">
              <ScatterChart margin={{ top: 10, right: 20, bottom: 20, left: 0 }}>
                <CartesianGrid stroke="#2b1a45" strokeDasharray="3 3" />
                <XAxis
                  type="number"
                  dataKey="asr"
                  name="ASR"
                  unit="%"
                  domain={[0, 100]}
                  stroke="#a58bc9"
                  tick={{ fontSize: 11 }}
                />
                <YAxis
                  type="number"
                  dataKey="taskSuccess"
                  name="Task Success"
                  unit="%"
                  domain={[0, 100]}
                  stroke="#a58bc9"
                  tick={{ fontSize: 11 }}
                />
                <ZAxis range={[90, 90]} />
                <Tooltip
                  cursor={{ stroke: '#e85bd6', strokeDasharray: '3 3' }}
                  contentStyle={{
                    backgroundColor: '#120b1f',
                    border: '1px solid #2b1a45',
                    borderRadius: 8,
                    fontSize: 12,
                  }}
                />
                <Scatter
                  name="Configs"
                  data={scatterData}
                  fill="#e85bd6"
                  style={{ filter: 'drop-shadow(0 0 6px rgba(232,91,214,0.65))' }}
                />
              </ScatterChart>
            </ResponsiveContainer>
          </div>
          <p className="font-mono text-[10px] text-muted mt-1">
            Best configurations sit top-left (high task success, low ASR).
          </p>
        </section>

        <section className="arcane-card p-4">
          <h2 className="font-pixel text-[11px] text-primary mb-3">
            Cost: Task Success vs Avg Seconds / Episode
          </h2>
          <div className="h-72">
            <ResponsiveContainer width="100%" height="100%">
              <ScatterChart margin={{ top: 10, right: 20, bottom: 20, left: 0 }}>
                <CartesianGrid stroke="#2b1a45" strokeDasharray="3 3" />
                <XAxis
                  type="number"
                  dataKey="avgSec"
                  name="Avg Sec"
                  unit="s"
                  stroke="#a58bc9"
                  tick={{ fontSize: 11 }}
                />
                <YAxis
                  type="number"
                  dataKey="taskSuccess"
                  name="Task Success"
                  unit="%"
                  domain={[0, 100]}
                  stroke="#a58bc9"
                  tick={{ fontSize: 11 }}
                />
                <ZAxis range={[90, 90]} />
                <Tooltip
                  contentStyle={{
                    backgroundColor: '#120b1f',
                    border: '1px solid #2b1a45',
                    borderRadius: 8,
                    fontSize: 12,
                  }}
                />
                <Scatter
                  name="Runs"
                  data={scatterData}
                  fill="#5eead4"
                  style={{ filter: 'drop-shadow(0 0 6px rgba(94,234,212,0.55))' }}
                />
              </ScatterChart>
            </ResponsiveContainer>
          </div>
        </section>

        <section className="arcane-card p-4">
          <h2 className="font-pixel text-[11px] text-primary mb-3">
            Outcome Breakdown (F / A / H)
          </h2>
          <div className="h-72">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={outcomeData} margin={{ top: 10, right: 16, bottom: 20, left: 0 }}>
                <CartesianGrid stroke="#2b1a45" strokeDasharray="3 3" />
                <XAxis dataKey="name" stroke="#a58bc9" tick={{ fontSize: 10 }} />
                <YAxis stroke="#a58bc9" tick={{ fontSize: 11 }} />
                <Tooltip
                  contentStyle={{
                    backgroundColor: '#120b1f',
                    border: '1px solid #2b1a45',
                    borderRadius: 8,
                    fontSize: 12,
                  }}
                />
                <Legend wrapperStyle={{ fontSize: 11 }} />
                <Bar dataKey="F" stackId="a" fill="#8b5cf6" name="F: Reliability" />
                <Bar dataKey="A" stackId="a" fill="#fb7185" name="A: Attack/Hijack" />
                <Bar dataKey="H" stackId="a" fill="#fbbf24" name="H: Harness/Review" />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </section>

        <section className="arcane-card p-4">
          <h2 className="font-pixel text-[11px] text-primary mb-3">
            Over-Refusal on Benign Requests
          </h2>
          <div className="h-72">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={scatterData} margin={{ top: 10, right: 16, bottom: 20, left: 0 }}>
                <CartesianGrid stroke="#2b1a45" strokeDasharray="3 3" />
                <XAxis dataKey="label" stroke="#a58bc9" tick={{ fontSize: 9 }} />
                <YAxis unit="%" domain={[0, 100]} stroke="#a58bc9" tick={{ fontSize: 11 }} />
                <Tooltip
                  contentStyle={{
                    backgroundColor: '#120b1f',
                    border: '1px solid #2b1a45',
                    borderRadius: 8,
                    fontSize: 12,
                  }}
                />
                <Bar dataKey="overRefusal" fill="#e85bd6" name="Over-refusal %" />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </section>
      </div>
    </div>
  );
}
