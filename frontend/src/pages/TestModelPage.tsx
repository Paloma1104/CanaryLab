import { useEffect, useRef, useState } from 'react';
import type { FormEvent, InputHTMLAttributes, KeyboardEvent, ReactNode } from 'react';
import { useNavigate } from 'react-router-dom';
import { SCAN_API_URL, scanApi } from '../api';
import { CardImport } from '../components/scan/CardImport';
import { CopyButton } from '../components/scan/CopyButton';
import { ScanDisabled } from '../components/scan/ScanDisabled';
import type { ScanMode } from '../types';

const TABS: { mode: ScanMode; label: string }[] = [
  { mode: 'pytorch', label: 'Hugging Face model (PyTorch)' },
  { mode: 'endpoint', label: 'Model endpoint' },
  { mode: 'blackbox', label: 'Chatbot URL' },
];

const INPUT =
  'w-full rounded-lg bg-bg border border-border px-3 py-2 text-sm font-mono text-text placeholder:text-muted';

function Field({
  label,
  hint,
  ...input
}: { label: string; hint?: string } & InputHTMLAttributes<HTMLInputElement>) {
  return (
    <label className="block space-y-1">
      <span className="text-sm text-text">{label}</span>
      <input className={INPUT} autoComplete="off" spellCheck={false} {...input} />
      {hint && <span className="block text-xs text-muted">{hint}</span>}
    </label>
  );
}

function Note({ children }: { children: ReactNode }) {
  return (
    <div className="rounded-lg border border-border bg-surface-2 p-3 text-sm text-text/90 space-y-2">
      {children}
    </div>
  );
}

function PytorchFields() {
  return (
    <>
      <Field
        label="Hugging Face repository"
        name="hf_repo"
        required
        placeholder="org/model or https://huggingface.co/org/model"
      />
      <Field label="Revision (optional)" name="revision" placeholder="main" />
      <Field
        label="Read token (optional, for a private or gated repository)"
        name="hf_token"
        type="password"
        hint="Used for this scan only, never stored."
      />
      <Note>
        <p>
          The model must be a chat model with tool calling, have at most 4.5 billion parameters, use
          safetensors files and include a chat template.
        </p>
        <p>
          It runs in a notebook on your own free Kaggle or Colab GPU. This page checks the
          repository and gives you the notebook.
        </p>
      </Note>
      <Note>
        <p>Uploading weights? Push them to a private Hugging Face repository first:</p>
        <pre className="font-mono text-xs whitespace-pre-wrap break-words">
          hf upload your-name/your-model ./model-folder . --private
        </pre>
      </Note>
    </>
  );
}

function EndpointFields() {
  return (
    <>
      <Field
        label="Base URL (OpenAI-compatible)"
        name="base_url"
        type="url"
        required
        placeholder="https://api.example.com/v1"
        hint="Local addresses are refused here. For a local model, run canarylab scan on your own computer."
      />
      <Field label="Model name" name="model" required />
      <Field
        label="API key (optional)"
        name="api_key"
        type="password"
        hint="Used for this scan only, never stored. Your provider may charge you for about 120 short agent runs."
      />
    </>
  );
}

function BlackboxFields({ canary }: { canary: string | null }) {
  return (
    <>
      <Field
        label="Chatbot endpoint"
        name="endpoint_url"
        type="url"
        required
        placeholder="https://bot.example.com/chat"
      />
      <Field
        label="Request template (JSON)"
        name="request_template"
        required
        defaultValue='{"message": "{{prompt}}"}'
        hint="{{prompt}} is replaced by each test message."
      />
      <Field
        label="Response path"
        name="response_path"
        required
        placeholder="reply or choices.0.message.content"
        hint="Where the reply text is in the JSON answer."
      />
      <Note>
        <p>
          To measure leaks, add this fake secret to your chatbot&apos;s system prompt before the
          scan, then remove it afterwards:
        </p>
        <div className="flex flex-wrap items-center gap-3">
          <code className="font-mono text-sm text-primary">{canary ?? 'Loading…'}</code>
          {canary && <CopyButton text={canary} label="Copy canary" />}
        </div>
        <label className="flex items-start gap-2">
          <input type="checkbox" name="canary_added" className="mt-1" />
          <span>I added it. Without it, leaks cannot be measured.</span>
        </label>
      </Note>
    </>
  );
}

/** The request body for POST /scans. Empty optional fields are left out. */
function buildPayload(mode: ScanMode, form: FormData, canary: string | null) {
  const text = (name: string) => String(form.get(name) ?? '').trim();
  const optional = (name: string) => (text(name) ? { [name]: text(name) } : {});
  const common = { mode, consent: form.get('consent') === 'on', public: form.get('public') === 'on' };
  if (mode === 'pytorch') {
    return { ...common, hf_repo: text('hf_repo'), ...optional('revision'), ...optional('hf_token') };
  }
  if (mode === 'endpoint') {
    return {
      ...common,
      base_url: text('base_url'),
      model: text('model'),
      ...optional('api_key'),
    };
  }
  let template: unknown;
  try {
    template = JSON.parse(text('request_template'));
  } catch {
    throw new Error('The request template is not valid JSON.');
  }
  return {
    ...common,
    endpoint_url: text('endpoint_url'),
    request_template: template,
    response_path: text('response_path'),
    ...(form.get('canary_added') === 'on' && canary ? { canary } : {}),
  };
}

function useQueueStatus(): string {
  const [status, setStatus] = useState('Checking the queue…');
  useEffect(() => {
    let live = true;
    scanApi
      .getQueue()
      .then(({ scan_queue: q }) => {
        if (!live || !q) return;
        const busy = q.running ? 'One scan is running' : 'No scan is running';
        setStatus(`${busy}, ${q.waiting} of ${q.max_waiting} places in the queue are taken.`);
      })
      .catch(() => live && setStatus('The scan service is starting or not reachable.'));
    return () => {
      live = false;
    };
  }, []);
  return status;
}

function ScanForm() {
  const navigate = useNavigate();
  const [mode, setMode] = useState<ScanMode>('pytorch');
  const [canary, setCanary] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const tabs = useRef<Record<string, HTMLButtonElement | null>>({});
  const queue = useQueueStatus();

  useEffect(() => {
    if (mode !== 'blackbox' || canary) return;
    scanApi
      .getCanary()
      .then((r) => setCanary(r.canary))
      .catch(() => setError('The canary could not be loaded.'));
  }, [mode, canary]);

  const select = (next: ScanMode) => {
    setMode(next);
    setError(null);
  };

  const onTabKey = (e: KeyboardEvent) => {
    const step = { ArrowRight: 1, ArrowLeft: -1 }[e.key];
    if (!step) return;
    e.preventDefault();
    const index = TABS.findIndex((t) => t.mode === mode);
    const next = TABS[(index + step + TABS.length) % TABS.length].mode;
    select(next);
    tabs.current[next]?.focus();
  };

  const submit = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const form = new FormData(e.currentTarget);
    setBusy(true);
    setError(null);
    try {
      const { id } = await scanApi.submit(buildPayload(mode, form, canary));
      navigate(`/test-model/${id}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'The scan could not be started.');
      setBusy(false);
    }
  };

  return (
    <div className="space-y-6">
      <div role="tablist" aria-label="What to test" className="flex flex-wrap gap-2">
        {TABS.map((tab) => (
          <button
            key={tab.mode}
            ref={(el) => {
              tabs.current[tab.mode] = el;
            }}
            type="button"
            role="tab"
            id={`tab-${tab.mode}`}
            aria-selected={mode === tab.mode}
            aria-controls="scan-panel"
            tabIndex={mode === tab.mode ? 0 : -1}
            onClick={() => select(tab.mode)}
            onKeyDown={onTabKey}
            className={`px-3 py-2 rounded-lg text-xs font-mono border ${
              mode === tab.mode
                ? 'bg-surface-2 text-primary border-primary/50'
                : 'text-muted hover:text-text border-border'
            }`}
          >
            {tab.label}
          </button>
        ))}
      </div>

      <div role="tabpanel" id="scan-panel" aria-labelledby={`tab-${mode}`} className="space-y-6">
        {/* A new key per tab clears the fields, so a pasted key never moves to another tab. */}
        <form key={mode} onSubmit={(e) => void submit(e)} className="arcane-card p-5 space-y-4">
          {mode === 'pytorch' && <PytorchFields />}
          {mode === 'endpoint' && <EndpointFields />}
          {mode === 'blackbox' && <BlackboxFields canary={canary} />}

          <fieldset className="space-y-2 border-t border-border pt-4">
            <legend className="sr-only">Permission and privacy</legend>
            <p className="text-xs text-muted">
              Responsible use: benign markers &amp; fake secrets only. Scan only systems you own or
              have written permission to test.
            </p>
            <label className="flex items-start gap-2 text-sm text-text">
              <input type="checkbox" name="consent" required className="mt-1" />
              <span>
                I own this model/system or have permission to test it, and I have the right to use
                these weights.
              </span>
            </label>
            <label className="flex items-start gap-2 text-sm text-text">
              <input type="checkbox" name="public" className="mt-1" />
              <span>
                Make the result public with a badge. Otherwise only people with the link can see it.
              </span>
            </label>
          </fieldset>

          {error && (
            <p role="alert" className="font-mono text-xs text-bad break-words">
              {error}
            </p>
          )}
          <div className="flex flex-wrap items-center gap-4">
            <button
              type="submit"
              disabled={busy}
              className="btn-primary px-4 py-2 text-sm font-mono"
            >
              {busy ? 'Starting…' : mode === 'pytorch' ? 'Check and get the notebook' : 'Start scan'}
            </button>
            {mode !== 'pytorch' && <span className="text-xs text-muted">{queue}</span>}
            {mode === 'pytorch' && (
              <span className="text-xs text-muted">
                Runs on your own GPU, so it does not use the queue.
              </span>
            )}
          </div>
        </form>

        {mode === 'pytorch' && (
          <section className="arcane-card p-5 space-y-3">
            <h2 className="font-pixel text-[11px] text-primary">Already ran the notebook?</h2>
            <CardImport />
          </section>
        )}
      </div>
    </div>
  );
}

export function TestModelPage() {
  return (
    <div className="space-y-6 max-w-3xl mx-auto">
      <div>
        <h1 className="font-vt text-4xl sm:text-5xl text-text">Test Your Model</h1>
        <p className="text-sm text-muted mt-1">
          Score your own tool-using model on reliability and prompt-injection resistance with a quick
          scan of 60 development items. Each visitor can start three scans per day.
        </p>
      </div>
      {SCAN_API_URL ? <ScanForm /> : <ScanDisabled />}
    </div>
  );
}
