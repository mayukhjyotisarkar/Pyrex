import { CheckCircle2, Flame, ScrollText, Snowflake } from 'lucide-react';
import type { QuestProgressDelta, StreakUpdate } from '../types/pyrex';

interface ActivityRewardPillsProps {
  streakUpdate?: StreakUpdate | null;
  questsUpdated?: QuestProgressDelta[];
  className?: string;
}

export function ActivityRewardPills({
  streakUpdate,
  questsUpdated = [],
  className = '',
}: ActivityRewardPillsProps) {
  const hasStreak = Boolean(streakUpdate && streakUpdate.qualified_today);
  const hasQuests = questsUpdated.length > 0;

  if (!hasStreak && !hasQuests) {
    return null;
  }

  return (
    <div
      role="status"
      aria-live="polite"
      data-testid="activity-reward-pills"
      className={`flex flex-wrap items-center gap-1.5 ${className}`}
    >
      {streakUpdate && streakUpdate.qualified_today && (
        <span className="inline-flex items-center gap-1 rounded-lg border border-[#FF9600]/50 bg-[#1F1A14] px-2.5 py-1 text-[11px] font-black text-amber-200">
          <Flame className="h-3.5 w-3.5 shrink-0 text-[#FF9600]" />
          {streakUpdate.streak_incremented
            ? `${streakUpdate.current_streak}-Day Streak!`
            : `Streak Secured (${streakUpdate.current_streak}d)`}
        </span>
      )}

      {streakUpdate?.freeze_used && streakUpdate.freeze_protected_date && (
        <span className="inline-flex items-center gap-1 rounded-lg border border-[#1CB0F6]/60 bg-[#151E28] px-2.5 py-1 text-[11px] font-black text-sky-200">
          <Snowflake className="h-3.5 w-3.5 shrink-0 text-[#1CB0F6]" />
          Freeze Saved {streakUpdate.freeze_protected_date}
        </span>
      )}

      {streakUpdate?.freeze_refilled && (
        <span className="inline-flex items-center gap-1 rounded-lg border border-[#1CB0F6]/60 bg-[#151E28] px-2.5 py-1 text-[11px] font-black text-sky-200">
          <Snowflake className="h-3.5 w-3.5 shrink-0 text-[#1CB0F6]" />
          +1 Streak Freeze Refilled!
        </span>
      )}

      {questsUpdated.map((q) => (
        <span
          key={q.quest_id}
          className={`inline-flex items-center gap-1 rounded-lg border px-2.5 py-1 text-[11px] font-black ${
            q.just_completed
              ? 'border-[#58CC02]/60 bg-[#142913] text-[#89E219]'
              : 'border-[#37464F] bg-[#131F24] text-slate-200'
          }`}
        >
          {q.just_completed ? (
            <CheckCircle2 className="h-3.5 w-3.5 shrink-0 text-[#58CC02]" />
          ) : (
            <ScrollText className="h-3.5 w-3.5 shrink-0 text-[#1CB0F6]" />
          )}
          {q.just_completed
            ? `Quest Done: ${q.title} (+${q.xp_awarded} XP${
                q.xp_awarded < q.raw_xp_reward ? ' cap-adj' : ''
              })`
            : `${q.title}: ${q.progress_after}/${q.target}`}
        </span>
      ))}
    </div>
  );
}
