import { useEffect, useState } from 'react';
import { api } from './api';

// The deployed demo API reports read_only=true on /health; write controls are hidden then.
// While /health is loading (or unreachable) we also hide them, so nothing writable flashes.
export function useReadOnly(): boolean {
  const [readOnly, setReadOnly] = useState(true);
  useEffect(() => {
    let live = true;
    api
      .getHealth()
      .then((h) => live && setReadOnly(Boolean(h.read_only)))
      .catch(() => live && setReadOnly(true));
    return () => {
      live = false;
    };
  }, []);
  return readOnly;
}
