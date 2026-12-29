import { Check, Compass, Flame, Lock, Play, Snowflake, Sparkles, Trophy } from 'lucide-react';
import { Link } from 'react-router-dom';
import { getWorldMeta } from '../../data/roadmapWorlds';
import type { CharacterClassInfo, ModuleItem, User } from '../../types/pyrex';
import { CharacterArt } from '../CharacterArt';
import { RetroCoinAnimation } from '../LottieWidgets';

interface RoadmapHeaderProps {
  isAuthenticated: boolean;
  user: User | null | undefined;
  characterInfo?: CharacterClassInfo | null;
  modules: ModuleItem[];
  completedLessonsCount: number;
  totalLessonsCount: number;
  overallProgressPct: number;
  rankAllTime?: number | null;
  activeWorldId?: number | null;
  onJumpToWorld: (moduleId: number) => void;
  onContinueActive: () => void;
  hasActiveLesson: boolean;
  onOpenStreakDialog?: () => void;
}

export function RoadmapHeader({
  isAuthenticated,
  user,
  characterInfo,
  modules,
  completedLessonsCount,
  totalLessonsCount,
  overallProgressPct,
  rankAllTime,
  activeWorldId,
  onJumpToWorld,
  onContinueActive,
  hasActiveLesson,
  onOpenStreakDialog,
}: RoadmapHeaderProps) {
  const level = user?.character_level ?? 1;
  const xp = user?.xp ?? 0;
  const streak = user?.streak ?? 0;
  const freezes = user?.streak_freezes ?? 1;
  const streakStatus = user?.streak_status ?? 'not_started';
  const accent = characterInfo?.theme_color ?? '#FF9600';

  return (
    <header className="mb-8 rounded-3xl border-2 border-[#263640] bg-[#131F24]/95 p-4 shadow-2xl backdrop-blur-md sm:p-5">
      {/* Top Compact Gaming HUD */}
      <div className="flex flex-col gap-4 lg:flex-row lg:items-center lg:justify-between">
        {/* Player Identity + Level */}
        <div className="flex items-center gap-3.5">
          {isAuthenticated && user ? (
            <Link
              to="/evolution"
              className="group relative flex h-14 w-14 shrink-0 items-center justify-center rounded-2xl border-2 bg-[#0B101E] transition-transform hover:scale-105"
              style={{ borderColor: accent }}
              title="Inspect Character Evolution & Locker"
            >
              <CharacterArt
                characterClass={user.character_class}
                stage={user.evolution_stage}
                equippedCosmetics={user.equipped_cosmetics}
                size={48}
              />
              <span
                className="absolute -bottom-1.5 rounded-md px-1.5 py-0.5 font-pixel text-[8px] font-bold uppercase text-[#0B101E]"
                style={{ backgroundColor: accent }}
              >
                Lv.{level}
              </span>
            </Link>
          ) : (
            <div className="flex h-14 w-14 shrink-0 items-center justify-center rounded-2xl border-2 border-[#1CB0F6]/50 bg-[#0B101E] text-[#1CB0F6]">
              <Compass className="h-7 w-7" />
            </div>
          )}

          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <h1 className="font-silkscreen truncate text-lg font-bold text-white sm:text-xl">
                {isAuthenticated && user ? user.username : 'Python Adventure Map'}
              </h1>
              {isAuthenticated && user ? (
                <span
                  className="rounded-md px-2 py-0.5 text-[10px] font-black uppercase text-[#0B101E]"
                  style={{ backgroundColor: accent }}
                >
                  {characterInfo?.name ?? 'Wanderer'} • Stage {user.evolution_stage}
                </span>
              ) : (
                <span className="rounded-md border border-[#1CB0F6]/40 bg-[#1CB0F6]/15 px-2 py-0.5 font-pixel text-[8px] uppercase text-[#1CB0F6]">
                  Guest Explorer
                </span>
              )}
              {rankAllTime ? (
                <Link
                  to="/leaderboard"
                  className="inline-flex items-center gap-1 rounded-md border border-[#263640] bg-[#0B101E] px-2 py-0.5 text-[11px] font-extrabold text-[#1CB0F6] hover:border-[#1CB0F6]"
                >
                  <Trophy className="h-3 w-3 text-[#FF9600]" />#{rankAllTime}
                </Link>
              ) : null}
            </div>
            <p className="mt-0.5 text-xs font-semibold text-slate-400">
              Master Python, complete challenges, unlock Worlds 1–{modules.length || 9}, and evolve
              alongside Pip.
            </p>
          </div>
        </div>

        {/* Compact RPG Stat Pills */}
        <div className="grid grid-cols-2 gap-2 sm:flex sm:flex-wrap sm:items-center">
          <div className="flex items-center gap-2 rounded-xl border border-[#263640] bg-[#0B101E] px-3 py-2">
            <RetroCoinAnimation size={18} />
            <div>
              <p className="text-[9px] font-bold uppercase tracking-wider text-slate-400">XP</p>
              <p className="font-vt text-lg leading-none tracking-wide text-[#FF9600]">{xp}</p>
            </div>
          </div>

          {isAuthenticated && onOpenStreakDialog ? (
            <button
              type="button"
              onClick={onOpenStreakDialog}
              data-testid="roadmap-streak-button"
              title="Inspect Streak Calendar, Freezes & Timezone"
              className={`flex items-center gap-2 rounded-xl border px-3 py-2 text-left transition-colors ${
                streakStatus === 'freeze_protected'
                  ? 'border-[#1CB0F6]/70 bg-[#151E28] hover:border-[#1CB0F6]'
                  : user?.qualified_today
                    ? 'border-[#58CC02]/60 bg-[#142913] hover:border-[#58CC02]'
                    : 'border-[#263640] bg-[#0B101E] hover:border-[#FF9600]'
              }`}
            >
              {streakStatus === 'freeze_protected' ? (
                <Snowflake className="h-4 w-4 text-[#1CB0F6]" />
              ) : (
                <Flame className="h-4 w-4 fill-[#FF9600] text-[#FF9600]" />
              )}
              <div>
                <p className="text-[9px] font-bold uppercase tracking-wider text-slate-400">
                  Streak • ❄{freezes}
                </p>
                <p className="font-vt text-lg leading-none tracking-wide text-white">{streak}d</p>
              </div>
            </button>
          ) : (
            <div className="flex items-center gap-2 rounded-xl border border-[#263640] bg-[#0B101E] px-3 py-2">
              <Flame className="h-4 w-4 fill-[#FF9600] text-[#FF9600]" />
              <div>
                <p className="text-[9px] font-bold uppercase tracking-wider text-slate-400">
                  Streak
                </p>
                <p className="font-vt text-lg leading-none tracking-wide text-white">{streak}d</p>
              </div>
            </div>
          )}

          <div className="flex items-center gap-2 rounded-xl border border-[#263640] bg-[#0B101E] px-3 py-2">
            <Sparkles className="h-4 w-4 text-[#58CC02]" />
            <div>
              <p className="text-[9px] font-bold uppercase tracking-wider text-slate-400">
                Lessons
              </p>
              <p className="font-vt text-lg leading-none tracking-wide text-white">
                {completedLessonsCount}/{totalLessonsCount}
              </p>
            </div>
          </div>

          <div className="min-w-[132px] rounded-xl border border-[#263640] bg-[#0B101E] px-3 py-2">
            <div className="flex items-center justify-between text-[9px] font-bold uppercase tracking-wider">
              <span className="text-slate-400">Mastery</span>
              <span className="text-[#1CB0F6]">{overallProgressPct}%</span>
            </div>
            <div className="mt-1.5 h-2 w-full overflow-hidden rounded-full bg-[#1E293B]">
              <div
                className="h-full rounded-full bg-gradient-to-r from-[#58CC02] via-[#1CB0F6] to-[#FF9600] transition-all duration-500"
                style={{ width: `${Math.max(4, overallProgressPct)}%` }}
              />
            </div>
          </div>

          {hasActiveLesson && (
            <button
              type="button"
              onClick={onContinueActive}
              className="btn-3d col-span-2 inline-flex items-center justify-center gap-1.5 rounded-xl border-b-4 border-[#46A302] bg-[#58CC02] px-3.5 py-2.5 text-xs font-black uppercase tracking-wider text-[#0B101E] hover:brightness-105 active:border-b-0 sm:col-span-1"
            >
              <Play className="h-3.5 w-3.5 fill-current" />
              Resume Quest
            </button>
          )}
        </div>
      </div>

      {/* World 1-9 Quick Jump Strip */}
      {modules.length > 0 && (
        <div className="mt-4 border-t border-[#263640] pt-3">
          <div className="flex items-center gap-2 overflow-x-auto pb-1">
            <span className="shrink-0 font-pixel text-[8px] uppercase tracking-wider text-slate-400">
              Worlds:
            </span>
            {modules.map((mod) => {
              const meta = getWorldMeta(mod);
              const doneCount = mod.lessons.filter((l) => l.is_completed).length;
              const allDone = mod.lessons.length > 0 && doneCount === mod.lessons.length;
              const isActive = mod.id === activeWorldId;

              return (
                <button
                  key={mod.id}
                  type="button"
                  onClick={() => onJumpToWorld(mod.id)}
                  title={`${meta.worldName} (${mod.title})`}
                  className={`inline-flex shrink-0 items-center gap-1.5 rounded-xl border px-2.5 py-1 text-[11px] font-extrabold transition-colors ${
                    isActive
                      ? 'border-[#1CB0F6] bg-[#1CB0F6]/15 text-[#1CB0F6]'
                      : allDone
                        ? 'border-[#58CC02]/50 bg-[#58CC02]/10 text-[#89E219]'
                        : mod.is_locked
                          ? 'border-[#263640] bg-[#0B101E]/80 text-slate-400 hover:border-slate-500'
                          : 'border-[#37464F] bg-[#0B101E] text-slate-200 hover:border-[#FF9600]'
                  }`}
                >
                  {mod.is_locked ? (
                    <Lock className="h-3 w-3" />
                  ) : allDone ? (
                    <Check className="h-3 w-3 stroke-[3]" />
                  ) : (
                    <span
                      className="h-2 w-2 rounded-full"
                      style={{ backgroundColor: meta.accentColor }}
                    />
                  )}
                  <span>W{meta.worldNumber}</span>
                  <span className="hidden md:inline text-[10px] opacity-85">
                    {meta.worldName}
                  </span>
                </button>
              );
            })}
          </div>
        </div>
      )}
    </header>
  );
}
