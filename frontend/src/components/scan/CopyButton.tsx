import { useState } from 'react';

export function CopyButton({ text, label }: { text: string; label: string }) {
  const [result, setResult] = useState<string | null>(null);

  const copy = () => {
    navigator.clipboard
      .writeText(text)
      .then(() => setResult('Copied'))
      .catch(() => setResult('Copy failed'))
      .finally(() => window.setTimeout(() => setResult(null), 2000));
  };

  return (
    <button type="button" onClick={copy} className="btn-ghost px-3 py-2 text-xs font-mono">
      <span aria-live="polite">{result ?? label}</span>
    </button>
  );
}
