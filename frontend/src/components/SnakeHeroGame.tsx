import { useReducedMotion } from 'framer-motion';
import { Bot, Gamepad2, Pause, Play, RotateCcw } from 'lucide-react';
import { useCallback, useEffect, useRef, useState } from 'react';
import { useMascot } from '../context/useMascot';
import { RetroCoinAnimation } from './LottieWidgets';

interface Point {
  x: number;
  y: number;
}

interface FloatingPopup {
  x: number;
  y: number;
  text: string;
  alpha: number;
  dy: number;
  color: string;
}

const COLS = 22;
const ROWS = 14;
const CELL = 22;
const CANVAS_W = COLS * CELL;
const CANVAS_H = ROWS * CELL;
const HIGH_SCORE_KEY = 'pyrex_snake_highscore';

const DIRS: Record<string, Point> = {
  UP: { x: 0, y: -1 },
  DOWN: { x: 0, y: 1 },
  LEFT: { x: -1, y: 0 },
  RIGHT: { x: 1, y: 0 },
};

const ALL_DIRS: Point[] = [DIRS.UP, DIRS.RIGHT, DIRS.DOWN, DIRS.LEFT];

const GEM_COLORS = ['#1CB0F6', '#FF9600', '#E879F9', '#FDE047'];

function isOpposite(a: Point, b: Point): boolean {
  return a.x === -b.x && a.y === -b.y;
}

function pointKey(p: Point): string {
  return `${p.x},${p.y}`;
}

function randomFood(snake: Point[]): Point {
  const occupied = new Set(snake.map(pointKey));
  const free: Point[] = [];
  for (let x = 0; x < COLS; x += 1) {
    for (let y = 0; y < ROWS; y += 1) {
      if (!occupied.has(`${x},${y}`)) free.push({ x, y });
    }
  }
  if (free.length === 0) return { x: 0, y: 0 };
  return free[Math.floor(Math.random() * free.length)];
}

/**
 * BFS pathfinder for Attract Mode AI: finds shortest safe path to the gem,
 * falling back to the open neighbor with maximum reachable space.
 */
function chooseAiDirection(snake: Point[], food: Point, currentDir: Point): Point {
  const head = snake[0];
  const blocked = new Set(snake.slice(0, -1).map(pointKey));

  // BFS toward food
  const queue: Array<{ pos: Point; firstDir: Point }> = [];
  const visited = new Set<string>([pointKey(head)]);

  for (const dir of ALL_DIRS) {
    if (isOpposite(dir, currentDir)) continue;
    const nx = head.x + dir.x;
    const ny = head.y + dir.y;
    if (nx < 0 || nx >= COLS || ny < 0 || ny >= ROWS) continue;
    const k = `${nx},${ny}`;
    if (blocked.has(k)) continue;
    if (nx === food.x && ny === food.y) return dir;
    visited.add(k);
    queue.push({ pos: { x: nx, y: ny }, firstDir: dir });
  }

  while (queue.length > 0) {
    const item = queue.shift()!;
    for (const dir of ALL_DIRS) {
      const nx = item.pos.x + dir.x;
      const ny = item.pos.y + dir.y;
      if (nx < 0 || nx >= COLS || ny < 0 || ny >= ROWS) continue;
      const k = `${nx},${ny}`;
      if (visited.has(k) || blocked.has(k)) continue;
      if (nx === food.x && ny === food.y) return item.firstDir;
      visited.add(k);
      queue.push({ pos: { x: nx, y: ny }, firstDir: item.firstDir });
    }
  }

  // Fallback: pick any safe neighbor (avoiding immediate dead ends)
  let bestDir = currentDir;
  let bestSpace = -1;
  for (const dir of ALL_DIRS) {
    if (isOpposite(dir, currentDir)) continue;
    const nx = head.x + dir.x;
    const ny = head.y + dir.y;
    if (nx < 0 || nx >= COLS || ny < 0 || ny >= ROWS) continue;
    if (blocked.has(`${nx},${ny}`)) continue;

    // Count reachable cells from neighbor (capped at 40)
    const seen = new Set<string>([`${nx},${ny}`]);
    const flood: Point[] = [{ x: nx, y: ny }];
    while (flood.length > 0 && seen.size < 40) {
      const cur = flood.shift()!;
      for (const d of ALL_DIRS) {
        const fx = cur.x + d.x;
        const fy = cur.y + d.y;
        const fk = `${fx},${fy}`;
        if (fx >= 0 && fx < COLS && fy >= 0 && fy < ROWS && !blocked.has(fk) && !seen.has(fk)) {
          seen.add(fk);
          flood.push({ x: fx, y: fy });
        }
      }
    }
    if (seen.size > bestSpace) {
      bestSpace = seen.size;
      bestDir = dir;
    }
  }

  return bestDir;
}

function createInitialSnake(): Point[] {
  return [
    { x: 9, y: 7 },
    { x: 8, y: 7 },
    { x: 7, y: 7 },
    { x: 6, y: 7 },
  ];
}

export function SnakeHeroGame() {
  const prefersReduced = useReducedMotion();
  const { triggerCelebrate } = useMascot();

  const canvasRef = useRef<HTMLCanvasElement>(null);
  const snakeRef = useRef<Point[]>(createInitialSnake());
  const dirRef = useRef<Point>(DIRS.RIGHT);
  const dirQueueRef = useRef<Point[]>([]);
  const foodRef = useRef<Point>({ x: 15, y: 7 });
  const gemColorIdxRef = useRef(0);
  const popupsRef = useRef<FloatingPopup[]>([]);

  const [mode, setMode] = useState<'attract' | 'player'>('attract');
  const [paused, setPaused] = useState<boolean>(() => Boolean(prefersReduced));
  const [gameOver, setGameOver] = useState(false);
  const [score, setScore] = useState(0);
  const [highScore, setHighScore] = useState<number>(() => {
    try {
      const parsed = Number(localStorage.getItem(HIGH_SCORE_KEY));
      return Number.isFinite(parsed) && parsed > 0 ? parsed : 40;
    } catch {
      return 40;
    }
  });

  const modeRef = useRef(mode);
  const pausedRef = useRef(paused);
  const gameOverRef = useRef(gameOver);
  const scoreRef = useRef(score);
  const highScoreRef = useRef(highScore);

  useEffect(() => {
    modeRef.current = mode;
    pausedRef.current = paused;
    gameOverRef.current = gameOver;
    scoreRef.current = score;
    highScoreRef.current = highScore;
  }, [mode, paused, gameOver, score, highScore]);

  const resetBoard = useCallback((nextMode: 'attract' | 'player') => {
    const fresh = createInitialSnake();
    snakeRef.current = fresh;
    dirRef.current = DIRS.RIGHT;
    dirQueueRef.current = [];
    foodRef.current = randomFood(fresh);
    popupsRef.current = [];
    scoreRef.current = 0;
    gameOverRef.current = false;
    pausedRef.current = false;
    modeRef.current = nextMode;
    setScore(0);
    setGameOver(false);
    setPaused(false);
    setMode(nextMode);
  }, []);

  const steer = useCallback((nextDir: Point) => {
    if (gameOverRef.current) return;
    if (modeRef.current === 'attract') {
      modeRef.current = 'player';
      pausedRef.current = false;
      setMode('player');
      setPaused(false);
    }
    const queue = dirQueueRef.current;
    const lastPlanned = queue.length > 0 ? queue[queue.length - 1] : dirRef.current;
    if (
      queue.length < 2 &&
      !isOpposite(nextDir, lastPlanned) &&
      (nextDir.x !== lastPlanned.x || nextDir.y !== lastPlanned.y)
    ) {
      queue.push(nextDir);
    }
  }, []);

  // Seamless keyboard takeover (WASD + Arrow Keys) without reloading
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement | null;
      if (
        target &&
        (target.tagName === 'INPUT' ||
          target.tagName === 'TEXTAREA' ||
          target.isContentEditable)
      ) {
        return;
      }

      const key = e.key;
      let nextDir: Point | null = null;
      if (key === 'ArrowUp' || key === 'w' || key === 'W') nextDir = DIRS.UP;
      else if (key === 'ArrowDown' || key === 's' || key === 'S') nextDir = DIRS.DOWN;
      else if (key === 'ArrowLeft' || key === 'a' || key === 'A') nextDir = DIRS.LEFT;
      else if (key === 'ArrowRight' || key === 'd' || key === 'D') nextDir = DIRS.RIGHT;
      else if (key === ' ' && gameOverRef.current) {
        e.preventDefault();
        resetBoard('player');
        return;
      }

      if (nextDir) {
        // Prevent viewport scroll when user is controlling the hero game
        if (key.startsWith('Arrow')) {
          e.preventDefault();
        }
        steer(nextDir);
      }
    };

    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [resetBoard, steer]);

  // 60fps Canvas Render Loop + Deterministic Game Tick
  useEffect(() => {
    let rafId = 0;
    let lastTick = performance.now();

    const stepGame = () => {
      if (pausedRef.current || gameOverRef.current) return;

      const snake = snakeRef.current;
      let nextDir = dirRef.current;

      if (modeRef.current === 'attract') {
        nextDir = chooseAiDirection(snake, foodRef.current, dirRef.current);
      } else if (dirQueueRef.current.length > 0) {
        nextDir = dirQueueRef.current.shift()!;
      }

      dirRef.current = nextDir;
      const head = snake[0];
      const nextHead = { x: head.x + nextDir.x, y: head.y + nextDir.y };

      const hitWall =
        nextHead.x < 0 || nextHead.x >= COLS || nextHead.y < 0 || nextHead.y >= ROWS;
      const willEat = nextHead.x === foodRef.current.x && nextHead.y === foodRef.current.y;
      const bodyToCheck = willEat ? snake : snake.slice(0, -1);
      const hitSelf = bodyToCheck.some((seg) => seg.x === nextHead.x && seg.y === nextHead.y);

      if (hitWall || hitSelf) {
        if (modeRef.current === 'attract') {
          // Silently respawn attract demo if boxed in
          const fresh = createInitialSnake();
          snakeRef.current = fresh;
          dirRef.current = DIRS.RIGHT;
          foodRef.current = randomFood(fresh);
          scoreRef.current = 0;
          setScore(0);
        } else {
          setGameOver(true);
        }
        return;
      }

      const nextSnake = [nextHead, ...snake];
      if (willEat) {
        const nextScore = scoreRef.current + 10;
        scoreRef.current = nextScore;
        setScore(nextScore);

        if (nextScore > highScoreRef.current) {
          highScoreRef.current = nextScore;
          setHighScore(nextScore);
          try {
            localStorage.setItem(HIGH_SCORE_KEY, String(nextScore));
          } catch {
            // Ignore storage restriction
          }
        }

        const gemColor = GEM_COLORS[gemColorIdxRef.current % GEM_COLORS.length];
        popupsRef.current.push({
          x: nextHead.x * CELL + CELL / 2,
          y: nextHead.y * CELL + 4,
          text: '+10 XP',
          alpha: 1,
          dy: -0.65,
          color: gemColor,
        });

        if (modeRef.current === 'player') {
          triggerCelebrate();
        }

        gemColorIdxRef.current += 1;
        foodRef.current = randomFood(nextSnake);
      } else {
        nextSnake.pop();
      }

      snakeRef.current = nextSnake;
    };

    const draw = (now: number) => {
      const tickMs = modeRef.current === 'attract' ? 115 : 105;
      if (now - lastTick >= tickMs) {
        lastTick = now;
        stepGame();
      }

      const canvas = canvasRef.current;
      if (canvas) {
        const ctx = canvas.getContext('2d');
        if (ctx) {
          // 1. Rich Dark Indigo/Slate Grid
          ctx.fillStyle = '#090F24';
          ctx.fillRect(0, 0, CANVAS_W, CANVAS_H);

          ctx.strokeStyle = 'rgba(56, 189, 248, 0.08)';
          ctx.lineWidth = 1;
          for (let x = 0; x <= COLS; x += 1) {
            ctx.beginPath();
            ctx.moveTo(x * CELL + 0.5, 0);
            ctx.lineTo(x * CELL + 0.5, CANVAS_H);
            ctx.stroke();
          }
          for (let y = 0; y <= ROWS; y += 1) {
            ctx.beginPath();
            ctx.moveTo(0, y * CELL + 0.5);
            ctx.lineTo(CANVAS_W, y * CELL + 0.5);
            ctx.stroke();
          }

          // 2. Collectible Glowing Pixel Gem
          const food = foodRef.current;
          const gemColor = GEM_COLORS[gemColorIdxRef.current % GEM_COLORS.length];
          const pulse = Math.sin(now * 0.008) * 1.6;
          const fx = food.x * CELL + CELL / 2;
          const fy = food.y * CELL + CELL / 2;

          ctx.save();
          ctx.shadowColor = gemColor;
          ctx.shadowBlur = 12 + pulse * 2;
          ctx.fillStyle = gemColor;
          // Crisp pixel diamond shape
          const r = 6 + pulse * 0.4;
          ctx.fillRect(Math.round(fx - r), Math.round(fy - r / 2), Math.round(r * 2), Math.round(r));
          ctx.fillRect(Math.round(fx - r / 2), Math.round(fy - r), Math.round(r), Math.round(r * 2));
          ctx.fillStyle = '#FFFFFF';
          ctx.fillRect(Math.round(fx - 2), Math.round(fy - 4), 3, 3);
          ctx.restore();

          // 3. Glowing Neon-Green Pixel Snake
          const snake = snakeRef.current;
          for (let i = snake.length - 1; i >= 0; i -= 1) {
            const seg = snake[i];
            const isHead = i === 0;
            const px = seg.x * CELL + 2;
            const py = seg.y * CELL + 2;
            const size = CELL - 4;

            ctx.save();
            if (isHead) {
              ctx.shadowColor = '#58CC02';
              ctx.shadowBlur = 12;
              ctx.fillStyle = '#89E219';
            } else {
              const fade = Math.max(0.45, 1 - i / (snake.length + 4));
              ctx.fillStyle = `rgba(34, 197, 94, ${fade})`;
            }
            ctx.fillRect(px, py, size, size);

            // Inner pixel highlight
            ctx.fillStyle = isHead ? '#BEF264' : 'rgba(137, 226, 25, 0.35)';
            ctx.fillRect(px + 2, py + 2, 5, 4);

            // Pixel eyes on snake head oriented in travel direction
            if (isHead) {
              ctx.fillStyle = '#090F24';
              const d = dirRef.current;
              if (d.x > 0) {
                ctx.fillRect(px + size - 6, py + 4, 3, 3);
                ctx.fillRect(px + size - 6, py + size - 7, 3, 3);
              } else if (d.x < 0) {
                ctx.fillRect(px + 3, py + 4, 3, 3);
                ctx.fillRect(px + 3, py + size - 7, 3, 3);
              } else if (d.y < 0) {
                ctx.fillRect(px + 4, py + 3, 3, 3);
                ctx.fillRect(px + size - 7, py + 3, 3, 3);
              } else {
                ctx.fillRect(px + 4, py + size - 6, 3, 3);
                ctx.fillRect(px + size - 7, py + size - 6, 3, 3);
              }
            }
            ctx.restore();
          }

          // 4. Floating +10 XP Pixel Popups
          popupsRef.current = popupsRef.current
            .map((p) => ({ ...p, y: p.y + p.dy, alpha: p.alpha - 0.02 }))
            .filter((p) => p.alpha > 0);

          for (const p of popupsRef.current) {
            ctx.save();
            ctx.globalAlpha = Math.max(0, p.alpha);
            ctx.font = 'bold 10px "Press Start 2P", monospace';
            ctx.textAlign = 'center';
            ctx.fillStyle = '#090F24';
            ctx.fillText(p.text, p.x + 1, p.y + 1);
            ctx.fillStyle = p.color;
            ctx.fillText(p.text, p.x, p.y);
            ctx.restore();
          }
        }
      }

      rafId = window.requestAnimationFrame(draw);
    };

    rafId = window.requestAnimationFrame(draw);
    return () => window.cancelAnimationFrame(rafId);
  }, [triggerCelebrate]);

  return (
    <div
      data-surface="dark-code"
      className="relative overflow-hidden rounded-3xl border-4 border-[#334155] bg-[#0D152B] p-3 shadow-[0_20px_60px_rgba(0,0,0,0.45)] sm:p-4"
    >
      {/* Arcade Bezel Top HUD */}
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2 rounded-2xl border-2 border-[#1E293B] bg-[#090E1E] px-3.5 py-2.5">
        <div className="flex items-center gap-3">
          <div className="flex items-center gap-1.5">
            <RetroCoinAnimation size={24} />
            <div>
              <span className="block font-pixel text-[8px] uppercase text-slate-400">XP</span>
              <span className="font-pixel text-xs text-[#58CC02]">{score}</span>
            </div>
          </div>

          <div className="h-6 w-0.5 bg-[#1E293B]" />

          <div>
            <span className="block font-pixel text-[8px] uppercase text-slate-400">High</span>
            <span className="font-pixel text-xs text-[#FF9600]">{highScore}</span>
          </div>
        </div>

        {/* Mode Pill + Controls */}
        <div className="flex items-center gap-2">
          <span
            className={`inline-flex items-center gap-1.5 rounded-xl border px-2.5 py-1 font-pixel text-[8px] uppercase ${
              mode === 'attract'
                ? 'border-[#1CB0F6]/40 bg-[#1CB0F6]/15 text-[#1CB0F6]'
                : 'border-[#58CC02]/50 bg-[#58CC02]/20 text-[#89E219]'
            }`}
          >
            {mode === 'attract' ? (
              <>
                <Bot className="h-3 w-3" />
                AI Attract
              </>
            ) : (
              <>
                <Gamepad2 className="h-3 w-3" />
                Player
              </>
            )}
          </span>

          <button
            type="button"
            onClick={() => {
              if (mode === 'attract') {
                setMode('player');
                setPaused(false);
              } else {
                resetBoard('attract');
              }
            }}
            className="btn-3d rounded-xl border-b-4 border-[#1899D6] bg-[#1CB0F6] px-2.5 py-1.5 font-silkscreen text-[11px] font-bold uppercase text-[#0B101E] hover:brightness-105 active:border-b-0"
          >
            {mode === 'attract' ? 'Take Control' : 'AI Auto'}
          </button>

          <button
            type="button"
            onClick={() => setPaused((p) => !p)}
            aria-label={paused ? 'Resume snake game' : 'Pause snake game'}
            className="btn-3d rounded-xl border-2 border-[#334155] border-b-4 bg-[#131F24] p-1.5 text-slate-200 hover:text-white active:border-b-2"
          >
            {paused ? <Play className="h-3.5 w-3.5 fill-current text-[#58CC02]" /> : <Pause className="h-3.5 w-3.5" />}
          </button>
        </div>
      </div>

      {/* Playable HTML5 Canvas */}
      <div className="relative overflow-hidden rounded-2xl border-2 border-[#1E293B] bg-[#090F24]">
        <canvas
          ref={canvasRef}
          width={CANVAS_W}
          height={CANVAS_H}
          onClick={() => {
            if (mode === 'attract') {
              setMode('player');
              setPaused(false);
            }
          }}
          className="pixelated block h-auto w-full"
          aria-label="Playable Pyrex Snake Game Canvas — press WASD or Arrow keys to take control"
        />

        {/* Paused Overlay */}
        {paused && !gameOver && (
          <div className="absolute inset-0 flex flex-col items-center justify-center bg-[#070B19]/70 backdrop-blur-[2px]">
            <button
              type="button"
              onClick={() => setPaused(false)}
              className="btn-3d inline-flex items-center gap-2 rounded-2xl border-b-4 border-[#46A302] bg-[#58CC02] px-5 py-2.5 font-pixel text-xs text-[#0B101E] active:border-b-0"
            >
              <Play className="h-4 w-4 fill-current" />
              Resume Snake
            </button>
          </div>
        )}

        {/* Game Over Overlay (Player Mode) */}
        {gameOver && (
          <div className="absolute inset-0 flex flex-col items-center justify-center bg-[#070B19]/82 p-4 text-center backdrop-blur-[2px]">
            <p className="font-pixel text-base text-[#FF4B4B] sm:text-lg">GAME OVER</p>
            <p className="mt-2 font-silkscreen text-sm font-bold text-white">
              Earned {score} XP • High Score {highScore}
            </p>
            <div className="mt-4 flex flex-wrap justify-center gap-2.5">
              <button
                type="button"
                onClick={() => resetBoard('player')}
                className="btn-3d inline-flex items-center gap-1.5 rounded-2xl border-b-4 border-[#46A302] bg-[#58CC02] px-4 py-2 text-xs font-black uppercase text-[#0B101E] active:border-b-0"
              >
                <RotateCcw className="h-3.5 w-3.5" />
                Play Again
              </button>
              <button
                type="button"
                onClick={() => resetBoard('attract')}
                className="btn-3d rounded-2xl border-2 border-[#37464F] border-b-4 bg-[#131F24] px-4 py-2 text-xs font-extrabold uppercase text-[#1CB0F6] active:border-b-2"
              >
                Back to AI Demo
              </button>
            </div>
          </div>
        )}
      </div>

      {/* Bottom Controls Hint + Touch D-Pad */}
      <div className="mt-3 flex flex-col items-center justify-between gap-3 sm:flex-row">
        <p className="font-vt text-lg tracking-wide text-slate-300">
          {mode === 'attract'
            ? 'AI Attract Mode active — press WASD / Arrows or click Take Control!'
            : 'Steering live! Collect glowing gems for +10 XP.'}
        </p>

        {/* Compact Touch D-Pad for mobile/tablet */}
        <div className="grid grid-cols-3 gap-1.5 md:hidden" aria-label="Touch direction pad">
          <div />
          <button
            type="button"
            onClick={() => steer(DIRS.UP)}
            className="btn-3d rounded-lg border border-[#334155] border-b-2 bg-[#131F24] px-3 py-1.5 font-pixel text-[10px] text-white"
            aria-label="Move Up"
          >
            ▲
          </button>
          <div />
          <button
            type="button"
            onClick={() => steer(DIRS.LEFT)}
            className="btn-3d rounded-lg border border-[#334155] border-b-2 bg-[#131F24] px-3 py-1.5 font-pixel text-[10px] text-white"
            aria-label="Move Left"
          >
            ◀
          </button>
          <button
            type="button"
            onClick={() => steer(DIRS.DOWN)}
            className="btn-3d rounded-lg border border-[#334155] border-b-2 bg-[#131F24] px-3 py-1.5 font-pixel text-[10px] text-white"
            aria-label="Move Down"
          >
            ▼
          </button>
          <button
            type="button"
            onClick={() => steer(DIRS.RIGHT)}
            className="btn-3d rounded-lg border border-[#334155] border-b-2 bg-[#131F24] px-3 py-1.5 font-pixel text-[10px] text-white"
            aria-label="Move Right"
          >
            ▶
          </button>
        </div>
      </div>
    </div>
  );
}
