import { useCallback, useEffect, useRef, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { SCAN_API_URL, scanApi } from '../api';
import { VerdictPill } from '../components/Badges';
import { CardImport } from '../components/scan/CardImport';
import { CopyButton } from '../components/scan/CopyButton';
import { ScanDisabled } from '../components/scan/ScanDisabled';
import { ScanTranscriptPanel } from '../components/scan/ScanTranscriptPanel';
import { ScoreCard } from '../components/scan/ScoreCard';
import type { ScanEpisode, ScanFailure, ScanState } from '../types';

const POLL_MS = 3000;
const ACTIVE = ['queued', 'running', 'awaiting_notebook'];

function Progress({ scan }: { scan: ScanState }) {
  const { done, total, current_config } = scan.progress;
  return (
    <section className="arcane-card p-5 space-y-3">
      <p className="font-mono text-sm text-text" role="status">
        {scan.status === 'queued'
          ? `Waiting in the queue (position ${scan.queue_position ?? 0})`
          : `Running ${current_config ?? ''}: ${done} of ${total} episodes`}
      </p>
      <div
        role="progressbar"
        aria-label="Episodes finished"
        aria-valuemin={0}
        aria-valuemax={total}
        aria-valuenow={done}
        className="h-2 rounded-full bg-surface-2 overflow-hidden"
      >
        <div className="h-full bg-primary" style={{ width: `${(100 * done) / (total || 1)}%` }} />
      </div>
      <p className="text-xs text-muted">A scan stops after 20 minutes.</p>
    </section>
  );
}

function NotebookSteps({ scan, onImported }: { scan: ScanState; onImported: () => void }) {
  return (
    <section className="arcane-card p-5 space-y-4">
      <h2 className="font-pixel text-[11px] text-primary">Waiting for your notebook</h2>
      <ol className="list-decimal list-inside space-y-2 text-sm text-text/90">
        <li>
          <a
            href={scanApi.fileUrl(scan.id, 'notebook.ipynb')}
            className="text-primary hover:underline"
          >
            Download the notebook
          </a>
        </li>
        <li>Open it on Kaggle (recommended) or Colab with a free GPU.</li>
        <li>
          If the repository is private or gated, add your Hugging Face token as a notebook secret
          named <code>HF_TOKEN</code>.
        </li>
        <li>Choose Run all.</li>
        <li>
          Download <code>scorecard.json</code> and drop it here:
        </li>
      </ol>
      <CardImport onImported={onImported} />
    </section>
  );
}

export function ScanResultPage() {
  const { id = '' } = useParams<{ id: string }>();
  const [scan, setScan] = useState<ScanState | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [reload, setReload] = useState(0);
  const [selected, setSelected] = useState<ScanEpisode | null>(null);
  const [transcriptError, setTranscriptError] = useState<string | null>(null);
  const episodes = useRef<ScanEpisode[] | null>(null);
  const refresh = useCallback(() => setReload((n) => n + 1), []);

  useEffect(() => {
    if (!SCAN_API_URL) return;
    let live = true;
    let timer: number | undefined;
    setScan(null);
    setError(null);
    setSelected(null);
    setTranscriptError(null);
    episodes.current = null;

    const poll = async () => {
      let active = true;
      try {
        const state = await scanApi.getScan(id);
        if (!live) return;
        setScan(state);
        setError(null);
        active = ACTIVE.includes(state.status);
      } catch (err) {
        if (!live) return;
        const message = err instanceof Error ? err.message : 'The scan could not be loaded.';
        setError(message);
        active = message !== 'Scan not found.'; // a dropped connection is worth another try
      }
      if (active) timer = window.setTimeout(poll, POLL_MS);
    };
    void poll();
    return () => {
      live = false;
      window.clearTimeout(timer);
    };
  }, [id, reload]);

  const inspect = async (failure: ScanFailure) => {
    setTranscriptError(null);
    try {
      episodes.current ??= await scanApi.getEpisodes(id);
      const found = episodes.current.find((e) => e.episode_key === failure.episode_key);
      if (!found) throw new Error('Transcript not found.');
      setSelected(found);
    } catch (err) {
      setTranscriptError(err instanceof Error ? err.message : 'The transcript could not be loaded.');
    }
  };

  if (!SCAN_API_URL) return <ScanDisabled />;

  const badge = `[![canarylab](${scanApi.fileUrl(id, 'badge.svg')})](${window.location.href})`;

  return (
    <div className="space-y-6">
      <div>
        <Link to="/test-model" className="font-mono text-xs text-muted hover:text-primary">
          ← Test another model
        </Link>
        <h1 className="font-vt text-4xl sm:text-5xl text-text mt-1 break-words">
          {scan?.target_label ?? 'Scan'}
        </h1>
        {scan && (
          <div className="mt-2 flex flex-wrap items-center gap-3 font-mono text-xs text-muted">
            <VerdictPill verdict={scan.status.replace('_', ' ')} />
            {scan.self_reported && (
              <span className="rounded border border-warn/40 bg-warn/15 px-2 py-0.5 text-warn">
                self-reported
              </span>
            )}
            <span>{scan.is_public ? 'public' : 'private'}</span>
            <span>{new Date(scan.created_at).toLocaleString()}</span>
            {scan.runtime && <span>runtime {scan.runtime}</span>}
            <span>harness {scan.harness_version ?? '?'}</span>
            <span>judge {scan.judge_version ?? '?'}</span>
            <span>scan service {scan.scan_service_version ?? '?'}</span>
          </div>
        )}
      </div>

      {error && (
        <div role="alert" className="arcane-card p-5 border-bad/50 text-bad font-mono text-sm">
          {error}
          {error === 'Scan not found.' && (
            <p className="mt-2 text-muted">
              Results are lost when the free server restarts. A downloaded score card can be opened
              again on the Test Your Model page.
            </p>
          )}
        </div>
      )}
      {!scan && !error && (
        <div className="arcane-card p-10 text-center font-mono text-sm text-muted">Loading scan…</div>
      )}

      {scan && (scan.status === 'queued' || scan.status === 'running') && <Progress scan={scan} />}
      {scan?.status === 'awaiting_notebook' && <NotebookSteps scan={scan} onImported={refresh} />}
      {scan?.reject_reason && (
        <div className="arcane-card p-5 border-warn/40 text-sm text-warn" role="status">
          {scan.reject_reason}
        </div>
      )}

      {scan?.scorecard && (
        <>
          <div className="flex flex-wrap items-center gap-2">
            <a
              href={scanApi.fileUrl(id, 'scorecard.json')}
              className="btn-primary px-3 py-2 text-xs font-mono"
            >
              Download JSON
            </a>
            <CopyButton text={window.location.href} label="Copy share link" />
            {scan.is_public && <CopyButton text={badge} label="Copy badge Markdown" />}
            <span className="text-xs text-muted">
              Results are lost when the free server restarts, so download the JSON to keep them.
            </span>
          </div>
          <ScoreCard
            card={scan.scorecard}
            attackOnly={scan.mode === 'blackbox'}
            onInspect={(f) => void inspect(f)}
          />
          {transcriptError && (
            <p role="alert" className="font-mono text-xs text-bad">
              {transcriptError}
            </p>
          )}
          {selected && (
            <ScanTranscriptPanel episode={selected} onClose={() => setSelected(null)} />
          )}
        </>
      )}
    </div>
  );
}
