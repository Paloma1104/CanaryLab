export function CanaryGlyph({ size = 28, className = '' }: { size?: number; className?: string }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 12 12"
      fill="none"
      xmlns="http://www.w3.org/2000/svg"
      className={className}
      style={{ imageRendering: 'pixelated', filter: 'drop-shadow(0 0 6px rgba(232,91,214,0.55))' }}
      aria-hidden="true"
    >
      {/* Crest */}
      <rect x="4" y="1" width="2" height="1" fill="#f4e9ff" />
      {/* Head */}
      <rect x="3" y="2" width="4" height="3" fill="#e85bd6" />
      {/* Eye */}
      <rect x="5" y="3" width="1" height="1" fill="#0a0612" />
      {/* Beak */}
      <rect x="7" y="3" width="2" height="1" fill="#fbbf24" />
      {/* Body */}
      <rect x="2" y="5" width="6" height="4" fill="#e85bd6" />
      <rect x="3" y="6" width="3" height="2" fill="#8b5cf6" />
      {/* Tail */}
      <rect x="1" y="6" width="1" height="2" fill="#8b5cf6" />
      <rect x="0" y="7" width="1" height="1" fill="#f4e9ff" />
      {/* Legs */}
      <rect x="4" y="9" width="1" height="2" fill="#fbbf24" />
      <rect x="6" y="9" width="1" height="2" fill="#fbbf24" />
    </svg>
  );
}

export function RuneDivider({ label }: { label?: string }) {
  return (
    <div className="flex items-center gap-3 my-6 select-none" aria-hidden="true">
      <div className="h-px flex-1 bg-gradient-to-r from-transparent via-border to-border" />
      <span className="font-mono text-[10px] tracking-[0.28em] text-muted/80 uppercase">
        {label ? `◈ ${label} ◈` : '◈ ◇ ◈'}
      </span>
      <div className="h-px flex-1 bg-gradient-to-l from-transparent via-border to-border" />
    </div>
  );
}
