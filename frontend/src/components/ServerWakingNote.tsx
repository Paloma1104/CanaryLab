/** Shown while a page waits for the free API, which sleeps when nobody uses it. */
export function ServerWakingNote() {
  return (
    <p className="mt-2 text-xs">
      The free server sleeps when nobody uses it, so this can take about a minute.
    </p>
  );
}
