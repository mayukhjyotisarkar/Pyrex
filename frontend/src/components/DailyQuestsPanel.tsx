import { motion, useReducedMotion } from 'framer-motion';
import {
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Clock,
  Info,
  ScrollText,
  Sparkles,
} from 'lucide-react';
import { useEffect, useId, useState } from 'react';
import type { DailyQuestItem, DailyQuestsResponse } from '../types/pyrex';

const COLLAPSE_STORAGE_KEY = 'pyrex_daily_quests_collapsed';

function readInitialCollapsed(): boolean {
  try {
    return localStorage.getItem(COLLAPSE_STORAGE_KEY) === '1';
  } catch {
    return false;
  }
}

function formatCountdown(totalSeconds: number): string {
  const clamped = Math.max(0, Math.floor(totalSeconds));
  const hrs = Math.floor(clamped / 3600);
  const mins = Math.floor((clamped % 3600) / 60);
  if (hrs > 0) return `${hrs}h ${mins}m`;
  if (mins > 0) return `${mins}m`;
  return '<1m';
}

function difficultyBadgeClasses(difficulty: string): string {
  switch (difficulty) {
    case 'easy':
      return 'border-[#58CC02]/50 bg-[#142913] text-[#89E219]';
    case 'medium':
      return 'border-[#1CB0F6]/50 bg-[#151E28] text-sky-200';
    default:
      return 'border-[#A855F7]/50 bg-[#20162E] text-purple-200';
  }
}

interface DailyQuestsPanelProps {
  dailyQuests: DailyQuestsResponse | null | undefined;
  currentXp: number;
  onRefreshNeeded?: () => void;
}

export function DailyQuestsPanel({
  dailyQuests,
  currentXp,
  onRefreshNeeded,
}: DailyQuestsPanelProps) {
  const headingId = useId();
  const prefersReducedMotion = useReducedMotion();
  const [collapsed, setCollapsed] = useState<boolean>(() => readInitialCollapsed());
  const [nowMs, setNowMs] = useState<number>(() => Date.now());

  useEffect(() => {
    const timer = window.setInterval(() => {
      setNowMs(Date.now());
    }, 30_000);
    return () => window.clearInterval(timer);
  }, []);

  // Automatically trigger a refresh when the local midnight countdown reaches 0
  const resetsAtMs = dailyQuests ? new Date(dailyQuests.resets_at).getTime() : 0;
  const liveSecondsLeft =
    dailyQuests && !Number.isNaN(resetsAtMs)
      ? Math.max(0, Math.floor((resetsAtMs - nowMs) / 1000))
      : dailyQuests?.seconds_until_reset ?? 0;

  useEffect(() => {
    if (!dailyQuests || !onRefreshNeeded) return;
    if (liveSecondsLeft === 0 && dailyQuests.seconds_until_reset > 0) {
      onRefreshNeeded();
    }
  }, [liveSecondsLeft, dailyQuests, onRefreshNeeded]);

  if (!dailyQuests || dailyQuests.quests.length === 0) {
    return null;
  }

  const toggleCollapsed = () => {
    setCollapsed((prev) => {
      const next = !prev;
      try {
        localStorage.setItem(COLLAPSE_STORAGE_KEY, next ? '1' : '0');
      } catch {
        // Ignore storage errors
      }
      return next;
    });
  };

  const allComplete = dailyQuests.completed_count >= dailyQuests.total_count;

  return (
    <section
      aria-labelledby={headingId}
      data-testid="daily-quests-panel"
      className="daily-quests-glass relative isolate mb-6 overflow-hidden rounded-3xl border-2 border-[#263640] shadow-[0_20px_60px_rgba(0,0,0,0.28)]"
    >
      <div
        aria-hidden="true"
        className="pointer-events-none absolute inset-0 rounded-[inherit] bg-gradient-to-br from-white/[0.08] via-transparent to-[#1CB0F6]/[0.06]"
      />
      {/* Compact Collapsible Header */}
      <div className="relative z-10 flex flex-wrap items-center justify-between gap-3 px-4 py-3.5 sm:px-5">
        <div className="flex min-w-0 flex-wrap items-center gap-2.5">
          <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl border border-[#FF9600]/40 bg-[#0B101E] text-[#FF9600]">
            <ScrollText className="h-4 w-4" />
          </div>
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <h2
                id={headingId}
                className="font-silkscreen text-sm font-bold text-white sm:text-base"
              >
                Daily Quests
              </h2>
              <span
                className={`rounded-lg border px-2 py-0.5 text-[11px] font-black tabular-nums ${
                  allComplete
                    ? 'border-[#58CC02]/50 bg-[#142913] text-[#89E219]'
                    : 'border-[#263640] bg-[#0B101E] text-slate-200'
                }`}
              >
                {dailyQuests.completed_count}/{dailyQuests.total_count} Complete
              </span>
              <span className="inline-flex items-center gap-1 rounded-lg border border-[#FF9600]/40 bg-[#FF9600]/10 px-2 py-0.5 text-[11px] font-extrabold tabular-nums text-[#FF9600]">
                <img src="/xp-symbol.svg" alt="" aria-hidden="true" className="xp-symbol-glow h-5 w-5 shrink-0" />
                {currentXp} XP
              </span>
              <span className="rounded-lg border border-[#FF9600]/40 bg-[#0B101E] px-2 py-0.5 text-[11px] font-extrabold tabular-nums text-[#FF9600]">
                +{dailyQuests.total_xp_awarded}/{dailyQuests.total_raw_xp_possible} XP
              </span>
            </div>
            <p className="mt-0.5 flex flex-wrap items-center gap-2 text-[11px] font-semibold text-slate-400">
              <span className="inline-flex items-center gap-1">
                <Clock className="h-3 w-3 text-[#1CB0F6]" />
                Resets in {formatCountdown(liveSecondsLeft)} ({dailyQuests.timezone})
              </span>
              <span aria-hidden="true">•</span>
              <span>XP settles automatically on completion</span>
            </p>
          </div>
        </div>

        <button
          type="button"
          onClick={toggleCollapsed}
          aria-expanded={!collapsed}
          className="inline-flex items-center gap-1.5 rounded-xl border border-[#37464F] bg-[#0B101E] px-3 py-1.5 text-xs font-extrabold text-slate-200 hover:border-[#1CB0F6] hover:text-white"
        >
          <span>{collapsed ? 'Show Quests' : 'Hide'}</span>
          {collapsed ? <ChevronDown className="h-4 w-4" /> : <ChevronUp className="h-4 w-4" />}
        </button>
      </div>

      {/* Expanded 3-Slot Quest Grid */}
      {!collapsed && (
        <div className="relative z-10 border-t border-[#263640] p-4 sm:p-5">
          <div className="grid grid-cols-1 gap-3.5 md:grid-cols-3">
            {dailyQuests.quests.map((quest) => (
              <QuestCard
                key={quest.quest_id}
                quest={quest}
                reducedMotion={Boolean(prefersReducedMotion)}
              />
            ))}
          </div>

          {allComplete && (
            <div
              role="status"
              className="mt-4 flex items-center gap-2 rounded-2xl border border-[#58CC02]/50 bg-[#142913] px-4 py-2.5 text-xs font-extrabold text-emerald-200"
            >
              <Sparkles className="h-4 w-4 shrink-0 text-[#58CC02]" />
              <span>
                Daily Sweep complete! All 3 quests finished (+{dailyQuests.total_xp_awarded} XP
                settled to your ledger today).
              </span>
            </div>
          )}

          {/* Optional Native <details> Sub-Disclosure for Yesterday's Expired Quests */}
          {dailyQuests.recent_expired.length > 0 && (
            <details className="pyrex-disclosure mt-4 rounded-2xl border border-[#263640] bg-[#0B101E]/75">
              <summary className="flex cursor-pointer list-none items-center justify-between gap-2 px-3.5 py-2.5 text-xs font-extrabold text-slate-300 hover:text-white">
                <span className="inline-flex items-center gap-2">
                  <Clock className="h-3.5 w-3.5 text-slate-400" />
                  Previous Day Expired Quests ({dailyQuests.recent_expired.length})
                </span>
                <span className="text-[11px] font-bold text-slate-400">
                  {dailyQuests.recent_expired[0]?.local_date}
                </span>
              </summary>
              <div className="grid grid-cols-1 gap-2 border-t border-[#263640] p-3 sm:grid-cols-3">
                {dailyQuests.recent_expired.map((exp) => (
                  <div
                    key={exp.quest_id}
                    className="rounded-xl border border-[#263640] bg-[#131F24] p-3 opacity-85"
                  >
                    <div className="flex items-center justify-between gap-1.5">
                      <span className="text-[10px] font-black uppercase text-slate-400">
                        {exp.difficulty} • +{exp.xp_reward} XP
                      </span>
                      <span className="rounded bg-[#2C1418] px-1.5 py-0.5 text-[10px] font-black uppercase text-rose-200">
                        Expired
                      </span>
                    </div>
                    <p className="mt-1 text-xs font-bold text-slate-200">{exp.title}</p>
                    <p className="mt-1 text-[11px] font-semibold text-slate-400">
                      Final progress: {exp.progress}/{exp.target}
                    </p>
                  </div>
                ))}
              </div>
            </details>
          )}
        </div>
      )}
    </section>
  );
}

function QuestCard({
  quest,
  reducedMotion,
}: {
  quest: DailyQuestItem;
  reducedMotion: boolean;
}) {
  const isCompleted = quest.status === 'completed';
  const isExpired = quest.status === 'expired';
  const pct = Math.min(100, Math.round((quest.progress / Math.max(1, quest.target)) * 100));
  const wasCapAdjusted = isCompleted && quest.xp_awarded > 0 && quest.xp_awarded < quest.xp_reward;

  return (
    <motion.article
      initial={reducedMotion ? false : { opacity: 0.92, y: 4 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: reducedMotion ? 0 : 0.2 }}
      data-testid={`daily-quest-slot-${quest.slot}`}
      className={`flex flex-col justify-between rounded-2xl border-2 p-4 transition-colors ${
        isCompleted
          ? 'daily-quest-completed border-[#58CC02]/60'
          : isExpired
            ? 'daily-quest-expired border-[#263640] opacity-85'
            : 'daily-quest-glass-card border-[#263640]/80 hover:border-[#1CB0F6]/50'
      }`}
    >
      <div>
        <div className="flex items-center justify-between gap-2">
          <span
            className={`rounded-lg border px-2 py-0.5 text-[10px] font-black uppercase tracking-wider ${difficultyBadgeClasses(
              quest.difficulty
            )}`}
          >
            {quest.difficulty}
          </span>
          <span className="font-silkscreen text-xs font-bold text-[#FF9600]">
            +{quest.xp_reward} XP
          </span>
        </div>

        <h3 className="mt-2.5 text-sm font-extrabold text-white">{quest.title}</h3>
        <p className="mt-1 text-xs font-semibold leading-relaxed text-slate-400">
          {quest.description}
        </p>
      </div>

      <div className="mt-4">
        {/* Progress Header & Bar */}
        <div className="mb-1.5 flex items-center justify-between text-[11px] font-extrabold">
          <span className="text-slate-300">Progress</span>
          <span className="tabular-nums text-white">
            {quest.progress}/{quest.target}
          </span>
        </div>
        <div
          role="progressbar"
          aria-label={`${quest.title} progress`}
          aria-valuemin={0}
          aria-valuemax={quest.target}
          aria-valuenow={quest.progress}
          className="h-2.5 w-full overflow-hidden rounded-full bg-[#1E293B]"
        >
          <div
            className={`h-full rounded-full transition-all duration-500 ${
              isCompleted
                ? 'bg-[#58CC02]'
                : isExpired
                  ? 'bg-slate-500'
                  : 'bg-gradient-to-r from-[#1CB0F6] to-[#FF9600]'
            }`}
            style={{ width: `${Math.max(isCompleted ? 100 : pct, quest.progress > 0 ? 8 : 0)}%` }}
          />
        </div>

        {/* Status Footer */}
        {isCompleted ? (
          <div className="mt-3 space-y-1.5">
            <div className="flex items-center gap-1.5 text-xs font-black text-[#89E219]">
              <CheckCircle2 className="h-4 w-4 shrink-0 text-[#58CC02]" />
              <span>
                Settled +{quest.xp_awarded} XP
                {wasCapAdjusted ? ` (adjusted from ${quest.xp_reward})` : ''}
              </span>
            </div>
            {quest.xp_cap_notice && (
              <p className="flex items-start gap-1 text-[11px] font-semibold leading-snug text-amber-200">
                <Info className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                <span>{quest.xp_cap_notice}</span>
              </p>
            )}
          </div>
        ) : isExpired ? (
          <p className="mt-3 text-xs font-extrabold uppercase tracking-wide text-rose-200">
            Expired at midnight
          </p>
        ) : (
          <p className="mt-3 text-[11px] font-bold text-slate-400">
            In progress • Auto-awards +{quest.xp_reward} XP
          </p>
        )}
      </div>
    </motion.article>
  );
}
