import { useEffect, useRef, useState } from 'react';

interface SparkleParticle {
  id: number;
  startX: number;
  startY: number;
  dx: number;
  dy: number;
  color: string;
}

const SPARKLE_COLORS = ['#58CC02', '#89E219', '#FF9600', '#1CB0F6', '#FDE047'];

/**
 * Custom pixelated green snake cursor with spring-physics trailing segments,
 * blinking eyes, flickering forked tongue, hover perk-up, and click chomp + burst.
 * Automatically disables on touch devices or when prefers-reduced-motion: reduce.
 */
export function SnakeCursor() {
  const [enabled, setEnabled] = useState(false);
  const [visible, setVisible] = useState(false);
  const [isHovering, setIsHovering] = useState(false);
  const [isChomping, setIsChomping] = useState(false);
  const [isBlinking, setIsBlinking] = useState(false);
  const [tongueOut, setTongueOut] = useState(true);
  const [sparkles, setSparkles] = useState<SparkleParticle[]>([]);

  const headRef = useRef<HTMLDivElement>(null);
  const seg1Ref = useRef<HTMLDivElement>(null);
  const seg2Ref = useRef<HTMLDivElement>(null);
  const seg3Ref = useRef<HTMLDivElement>(null);

  const mousePos = useRef({ x: -100, y: -100 });
  const trail = useRef([
    { x: -100, y: -100 },
    { x: -100, y: -100 },
    { x: -100, y: -100 },
    { x: -100, y: -100 },
  ]);
  const chompTimerRef = useRef<number | null>(null);
  const sparkleIdRef = useRef(0);
  const isHoveringRef = useRef(false);
  const isChompingRef = useRef(false);

  // Detect desktop fine pointer & reduced motion preference
  useEffect(() => {
    const pointerQuery = window.matchMedia('(pointer: fine)');
    const motionQuery = window.matchMedia('(prefers-reduced-motion: reduce)');

    const evaluate = () => {
      const ok = pointerQuery.matches && !motionQuery.matches;
      setEnabled(ok);
      document.documentElement.classList.toggle('has-snake-cursor', ok);
    };

    evaluate();
    pointerQuery.addEventListener('change', evaluate);
    motionQuery.addEventListener('change', evaluate);
    return () => {
      document.documentElement.classList.remove('has-snake-cursor');
      pointerQuery.removeEventListener('change', evaluate);
      motionQuery.removeEventListener('change', evaluate);
    };
  }, []);

  // Periodic blinking + tongue flicker
  useEffect(() => {
    if (!enabled) return;
    let blinkTimeout: number | null = null;
    const blinkInterval = window.setInterval(() => {
      setIsBlinking(true);
      blinkTimeout = window.setTimeout(() => setIsBlinking(false), 140);
    }, 3200);
    const tongueInterval = window.setInterval(() => {
      setTongueOut((prev) => !prev);
    }, 480);
    return () => {
      window.clearInterval(blinkInterval);
      window.clearInterval(tongueInterval);
      if (blinkTimeout !== null) window.clearTimeout(blinkTimeout);
    };
  }, [enabled]);

  // 60fps pointer tracking + spring-trail RAF loop
  useEffect(() => {
    if (!enabled) return;

    let rafId = 0;
    const sparkleTimers = new Set<number>();

    const onMouseMove = (e: MouseEvent) => {
      mousePos.current.x = e.clientX;
      mousePos.current.y = e.clientY;
      setVisible((prev) => (prev ? prev : true));

      const target = e.target as HTMLElement | null;
      const interactive = Boolean(
        target?.closest('a, button, input, textarea, select, [role="button"], [data-interactive]')
      );
      if (isHoveringRef.current !== interactive) {
        isHoveringRef.current = interactive;
        setIsHovering(interactive);
      }
    };

    const onMouseLeave = () => setVisible(false);

    const onMouseDown = (e: MouseEvent) => {
      isChompingRef.current = true;
      setIsChomping(true);
      if (chompTimerRef.current) window.clearTimeout(chompTimerRef.current);
      chompTimerRef.current = window.setTimeout(() => {
        isChompingRef.current = false;
        setIsChomping(false);
      }, 190);

      // Pixel sparkle particle burst
      const burst: SparkleParticle[] = Array.from({ length: 6 }, (_, i) => {
        const angle = (Math.PI * 2 * i) / 6 + (Math.random() * 0.4 - 0.2);
        const dist = 18 + Math.random() * 14;
        sparkleIdRef.current += 1;
        return {
          id: sparkleIdRef.current,
          startX: e.clientX - 4,
          startY: e.clientY - 4,
          dx: Math.cos(angle) * dist,
          dy: Math.sin(angle) * dist,
          color: SPARKLE_COLORS[i % SPARKLE_COLORS.length],
        };
      });
      setSparkles((prev) => [...prev.slice(-12), ...burst]);
      const tId = window.setTimeout(() => {
        sparkleTimers.delete(tId);
        setSparkles((prev) => prev.filter((p) => !burst.some((b) => b.id === p.id)));
      }, 360);
      sparkleTimers.add(tId);
    };

    const tick = () => {
      const pts = trail.current;
      pts[0].x += (mousePos.current.x - pts[0].x) * 0.55;
      pts[0].y += (mousePos.current.y - pts[0].y) * 0.55;

      for (let i = 1; i < pts.length; i += 1) {
        pts[i].x += (pts[i - 1].x - pts[i].x) * 0.34;
        pts[i].y += (pts[i - 1].y - pts[i].y) * 0.34;
      }

      const hovering = isHoveringRef.current;
      const chomping = isChompingRef.current;
      const wag = Math.sin(performance.now() * 0.014) * (hovering ? 4 : 1.5);

      if (headRef.current) {
        const dx = mousePos.current.x - pts[1].x;
        const dy = mousePos.current.y - pts[1].y;
        const angle = Math.abs(dx) + Math.abs(dy) > 0.5 ? Math.atan2(dy, dx) * (180 / Math.PI) : 0;
        const clampedAngle = Math.max(-22, Math.min(22, angle * 0.25));
        headRef.current.style.transform = `translate3d(${pts[0].x - 10}px, ${pts[0].y - 10}px, 0) rotate(${clampedAngle}deg) scale(${chomping ? 0.9 : hovering ? 1.15 : 1})`;
      }
      if (seg1Ref.current) {
        seg1Ref.current.style.transform = `translate3d(${pts[1].x - 6}px, ${pts[1].y - 6 + wag * 0.35}px, 0)`;
      }
      if (seg2Ref.current) {
        seg2Ref.current.style.transform = `translate3d(${pts[2].x - 5}px, ${pts[2].y - 5 - wag * 0.65}px, 0)`;
      }
      if (seg3Ref.current) {
        seg3Ref.current.style.transform = `translate3d(${pts[3].x - 4}px, ${pts[3].y - 4 + wag}px, 0)`;
      }

      rafId = window.requestAnimationFrame(tick);
    };

    window.addEventListener('mousemove', onMouseMove, { passive: true });
    document.addEventListener('mouseleave', onMouseLeave);
    window.addEventListener('mousedown', onMouseDown);
    rafId = window.requestAnimationFrame(tick);

    return () => {
      window.cancelAnimationFrame(rafId);
      window.removeEventListener('mousemove', onMouseMove);
      document.removeEventListener('mouseleave', onMouseLeave);
      window.removeEventListener('mousedown', onMouseDown);
      if (chompTimerRef.current) window.clearTimeout(chompTimerRef.current);
      for (const tId of sparkleTimers) window.clearTimeout(tId);
      sparkleTimers.clear();
    };
  }, [enabled]);

  if (!enabled || !visible) return null;

  return (
    <div
      aria-hidden="true"
      className="pointer-events-none fixed inset-0 z-[9999] overflow-hidden"
    >
      {/* Trailing Pixel Body Segments */}
      <div
        ref={seg3Ref}
        className="pixelated absolute top-0 left-0 h-2.5 w-2.5 border border-[#14532D] bg-[#22C55E] opacity-80"
        style={{ willChange: 'transform' }}
      />
      <div
        ref={seg2Ref}
        className="pixelated absolute top-0 left-0 h-3 w-3 border border-[#14532D] bg-[#4ADE80] opacity-90"
        style={{ willChange: 'transform' }}
      />
      <div
        ref={seg1Ref}
        className="pixelated absolute top-0 left-0 h-3.5 w-3.5 border border-[#14532D] bg-[#58CC02]"
        style={{ willChange: 'transform' }}
      />

      {/* Pixelated Green Snake Head */}
      <div
        ref={headRef}
        className="pixelated absolute top-0 left-0 origin-center transition-[filter] duration-100"
        style={{
          willChange: 'transform',
          filter: isHovering ? 'drop-shadow(0 0 6px rgba(88, 204, 2, 0.75))' : 'drop-shadow(0 2px 3px rgba(0,0,0,0.6))',
        }}
      >
        <svg
          width="28"
          height="28"
          viewBox="0 0 14 14"
          shapeRendering="crispEdges"
          className="pixelated"
        >
          {/* Dark pixel outline & bright green head */}
          <rect x="2" y="2" width="8" height="9" fill="#14532D" />
          <rect x="3" y="1" width="6" height="11" fill="#14532D" />
          <rect x="3" y="2" width="6" height="9" fill="#58CC02" />
          <rect x="2" y="3" width="8" height="7" fill="#58CC02" />
          {/* Highlight pixels */}
          <rect x="4" y="2" width="3" height="2" fill="#89E219" />
          {/* Cute cheek dots */}
          <rect x="3" y="8" width="1" height="1" fill="#22C55E" />
          <rect x="8" y="8" width="1" height="1" fill="#22C55E" />

          {/* Blinking Pixel Eyes */}
          {isBlinking ? (
            <>
              <rect x="4" y="4" width="2" height="1" fill="#0B101E" />
              <rect x="7" y="4" width="2" height="1" fill="#0B101E" />
            </>
          ) : (
            <>
              <rect x="4" y="3" width="2" height="2" fill="#FFFFFF" />
              <rect x="5" y="4" width="1" height="1" fill="#0B101E" />
              <rect x="7" y="3" width="2" height="2" fill="#FFFFFF" />
              <rect x="8" y="4" width="1" height="1" fill="#0B101E" />
            </>
          )}

          {/* Mouth: closed, open on hover, or chomp on click */}
          {isHovering && !isChomping ? (
            <rect x="8" y="7" width="3" height="2" fill="#7F1D1D" />
          ) : isChomping ? (
            <rect x="8" y="7" width="3" height="1" fill="#0B101E" />
          ) : null}

          {/* Flickering Red Forked Pixel Tongue */}
          {tongueOut && !isChomping && (
            <>
              <rect x="10" y="7" width="2" height="1" fill="#FF4B4B" />
              <rect x="12" y="6" width="1" height="1" fill="#FF4B4B" />
              <rect x="12" y="8" width="1" height="1" fill="#FF4B4B" />
            </>
          )}
        </svg>
      </div>

      {/* Click Pixel Sparkle Particles */}
      {sparkles.map((p) => (
        <span
          key={p.id}
          className="pixelated absolute h-2 w-2 animate-ping"
          style={{
            left: p.startX + p.dx,
            top: p.startY + p.dy,
            backgroundColor: p.color,
            boxShadow: `0 0 6px ${p.color}`,
          }}
        />
      ))}
    </div>
  );
}
