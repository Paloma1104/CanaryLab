import { useEffect, useRef } from 'react';

interface PixelSpeck {
  x: number;
  y: number;
  size: number;
  speed: number;
  phase: number;
  twinkleSpeed: number;
  baseAlpha: number;
  color: string;
}

const PIXEL_COUNT = 120;
const COLORS = ['232,91,214', '139,92,246', '192,132,252'];

function createSpecks(width: number, height: number): PixelSpeck[] {
  return Array.from({ length: PIXEL_COUNT }, () => ({
    x: Math.random() * width,
    y: Math.random() * height,
    size: 4 + Math.floor(Math.random() * 3), // 4–6 px squares
    speed: 6 + Math.random() * 14, // gentle upward drift px/s
    phase: Math.random() * Math.PI * 2,
    twinkleSpeed: 0.4 + Math.random() * 0.9,
    baseAlpha: 0.08 + Math.random() * 0.16,
    color: COLORS[Math.floor(Math.random() * COLORS.length)],
  }));
}

export function PixelBackground() {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    let width = window.innerWidth;
    let height = window.innerHeight;
    let specks = createSpecks(width, height);

    const resize = () => {
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      width = window.innerWidth;
      height = window.innerHeight;
      canvas.width = Math.floor(width * dpr);
      canvas.height = Math.floor(height * dpr);
      canvas.style.width = `${width}px`;
      canvas.style.height = `${height}px`;
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      specks = createSpecks(width, height);
    };

    const drawStatic = () => {
      ctx.clearRect(0, 0, width, height);
      for (const s of specks) {
        ctx.fillStyle = `rgba(${s.color},${s.baseAlpha.toFixed(3)})`;
        ctx.fillRect(Math.round(s.x), Math.round(s.y), s.size, s.size);
      }
    };

    resize();
    window.addEventListener('resize', resize);

    if (reducedMotion) {
      drawStatic();
      return () => {
        window.removeEventListener('resize', resize);
      };
    }

    let rafId = 0;
    let lastTime = performance.now();

    const tick = (now: number) => {
      const dt = Math.min((now - lastTime) / 1000, 0.1);
      lastTime = now;
      ctx.clearRect(0, 0, width, height);

      for (const s of specks) {
        s.y -= s.speed * dt;
        if (s.y + s.size < 0) {
          s.y = height + s.size;
          s.x = Math.random() * width;
        }
        const twinkle = 0.55 + 0.45 * Math.sin(now * 0.001 * s.twinkleSpeed + s.phase);
        const alpha = s.baseAlpha * twinkle;
        ctx.fillStyle = `rgba(${s.color},${alpha.toFixed(3)})`;
        ctx.fillRect(Math.round(s.x), Math.round(s.y), s.size, s.size);
      }
      rafId = requestAnimationFrame(tick);
    };

    const handleVisibility = () => {
      if (document.hidden) {
        cancelAnimationFrame(rafId);
      } else {
        lastTime = performance.now();
        rafId = requestAnimationFrame(tick);
      }
    };

    rafId = requestAnimationFrame(tick);
    document.addEventListener('visibilitychange', handleVisibility);

    return () => {
      cancelAnimationFrame(rafId);
      window.removeEventListener('resize', resize);
      document.removeEventListener('visibilitychange', handleVisibility);
    };
  }, []);

  return (
    <div
      className="fixed inset-0 pointer-events-none overflow-hidden z-0"
      aria-hidden="true"
    >
      <div className="absolute inset-0 arcane-grid" />
      <div className="ambient-glow-top absolute -top-40 left-1/2 -translate-x-1/2 w-[700px] h-[420px] rounded-full" />
      <div className="ambient-glow-bottom absolute -bottom-48 -right-32 w-[620px] h-[520px] rounded-full" />
      <canvas ref={canvasRef} className="absolute inset-0" />
    </div>
  );
}
