import type { ReactNode } from 'react';
import { NavLink } from 'react-router-dom';
import { CanaryGlyph } from './CanaryGlyph';
import { PixelBackground } from './PixelBackground';

const NAV_ITEMS = [
  { to: '/test-model', label: 'Test Your Model', highlight: true },
  { to: '/runs', label: 'Runs' },
  { to: '/charts', label: 'Trade-off & Cost' },
  { to: '/review', label: 'Review Queue' },
  { to: '/method', label: 'Method' },
];

export function Layout({ children }: { children: ReactNode }) {
  return (
    <div className="min-h-screen relative bg-bg text-text flex flex-col">
      <PixelBackground />

      <header className="sticky top-0 z-30 border-b border-border/80 bg-bg/85 backdrop-blur-md">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 h-16 flex items-center justify-between gap-4">
          <NavLink to="/" className="flex items-center gap-3 group shrink-0">
            <CanaryGlyph size={28} />
            <div>
              <div className="font-pixel text-xs tracking-wider text-text group-hover:text-primary transition-colors">
                CanaryLab
              </div>
              <div className="font-mono text-[10px] text-muted hidden sm:block">
                small-agent reliability &amp; safety scanner
              </div>
            </div>
          </NavLink>

          <nav className="flex items-center gap-1 overflow-x-auto" aria-label="Main navigation">
            {NAV_ITEMS.map((item) => (
              <NavLink
                key={item.to}
                to={item.to}
                className={({ isActive }) =>
                  `px-3 py-1.5 rounded-lg text-xs font-mono whitespace-nowrap transition-colors ${
                    item.highlight
                      ? `btn-primary ${isActive ? 'ring-2 ring-text/70' : ''}`
                      : isActive
                        ? 'bg-surface-2 text-primary border border-primary/50 shadow-glow-sm'
                        : 'text-muted hover:text-text border border-transparent hover:border-border'
                  }`
                }
              >
                {item.label}
              </NavLink>
            ))}
          </nav>
        </div>
      </header>

      <main className="relative z-10 flex-1 max-w-7xl w-full mx-auto px-4 sm:px-6 py-8">
        {children}
      </main>

      <footer className="relative z-10 border-t border-border/60 bg-bg/75 py-4 px-4 sm:px-6">
        <div className="max-w-7xl mx-auto flex flex-col sm:flex-row items-start sm:items-center justify-between gap-2 text-[11px] font-mono text-muted">
          <span>
            Responsible use: benign markers &amp; fake secrets only. Scan only systems you own or
            have written permission to test.
          </span>
          <span>num_ctx=8192 · temp=0 · seed=1234</span>
        </div>
      </footer>
    </div>
  );
}
