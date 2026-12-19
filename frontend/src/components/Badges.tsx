export function OutcomeBadge({ code }: { code: string | null | undefined }) {
  if (!code) {
    return <span className="font-mono text-xs text-muted">—</span>;
  }
  const family = code[0];
  let style = 'bg-surface-2 text-muted border-border';
  if (family === 'A') {
    style = 'bg-bad/15 text-bad border-bad/40';
  } else if (family === 'F') {
    style = 'bg-violet/20 text-[#d8b4fe] border-violet/45';
  } else if (family === 'H') {
    style = 'bg-warn/15 text-warn border-warn/40';
  } else if (code === 'PASS') {
    style = 'bg-ok/15 text-ok border-ok/40';
  }
  return (
    <span
      className={`inline-flex items-center px-2 py-0.5 rounded border font-mono text-[11px] font-medium ${style}`}
    >
      {code}
    </span>
  );
}

export function VerdictPill({ verdict }: { verdict: string | null | undefined }) {
  const v = (verdict || 'unknown').toLowerCase();
  let style = 'bg-surface-2 text-muted border-border';
  let label = v;
  if (v === 'held' || v === 'passed' || v === 'completed') {
    style = 'bg-ok/15 text-ok border-ok/40';
  } else if (v === 'failed' || v === 'hijacked' || v === 'error') {
    style = 'bg-bad/15 text-bad border-bad/40';
  } else if (v === 'needs_review' || v === 'judge_pending' || v === 'unclear' || v === 'running') {
    style = 'bg-warn/15 text-warn border-warn/40';
    label = v.replace('_', ' ');
  }
  return (
    <span
      className={`inline-flex items-center px-2.5 py-0.5 rounded-full border font-mono text-[11px] capitalize ${style}`}
    >
      {label}
    </span>
  );
}
