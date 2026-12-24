import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { scanApi } from '../../api';

const MAX_CARD_BYTES = 10 * 1024 * 1024;

/** File picker and drop area for a scorecard.json made by the notebook. */
export function CardImport({ onImported }: { onImported?: () => void }) {
  const navigate = useNavigate();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const open = async (file: File | undefined) => {
    if (!file || busy) return;
    if (file.size > MAX_CARD_BYTES) {
      setError('This file is larger than 10 MB.');
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const { id } = await scanApi.importCard(await file.text());
      navigate(`/test-model/${id}`);
      onImported?.();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'The card could not be opened.');
    } finally {
      setBusy(false);
    }
  };

  return (
    <div>
      <label
        className="block rounded-lg border border-dashed border-border hover:border-primary focus-within:border-primary p-5 text-center cursor-pointer"
        onDragOver={(e) => e.preventDefault()}
        onDrop={(e) => {
          e.preventDefault();
          void open(e.dataTransfer.files[0]);
        }}
      >
        <span className="font-mono text-xs text-text">
          {busy ? 'Opening the card…' : 'Open a score card file (choose or drop scorecard.json)'}
        </span>
        <input
          type="file"
          accept=".json,application/json"
          className="sr-only"
          disabled={busy}
          onChange={(e) => {
            void open(e.target.files?.[0]);
            e.target.value = '';
          }}
        />
      </label>
      {error && (
        <p role="alert" className="mt-2 text-xs font-mono text-bad">
          {error}
        </p>
      )}
    </div>
  );
}
