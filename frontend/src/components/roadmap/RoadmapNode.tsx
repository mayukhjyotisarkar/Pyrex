import { Check, Code2, Crown, Flame, Lock, Play, Star, Swords } from 'lucide-react';
import { useId } from 'react';
import { useTheme } from '../../context/useTheme';
import type { RoadmapNodeKind } from '../../data/roadmapWorlds';
import type { Lesson } from '../../types/pyrex';

interface RoadmapNodeProps {
  lesson: Lesson;
  nodeKind: RoadmapNodeKind;
  isCurrentLesson: boolean;
  isLocked: boolean;
  prerequisiteText: string;
  accentColor: string;
  onSelectLesson: (lesson: Lesson) => void;
  onSelectLocked: () => void;
  floatDelay?: number;
}

export function RoadmapNode({
  lesson,
  nodeKind,
  isCurrentLesson,
  isLocked,
  prerequisiteText,
  accentColor,
  onSelectLesson,
  onSelectLocked,
  floatDelay = 0,
}: RoadmapNodeProps) {
  const hintId = useId();
  const { isLight } = useTheme();

  const isMilestoneOrBoss = nodeKind === 'milestone' || nodeKind === 'boss';
  const sizeClass = isMilestoneOrBoss
    ? 'h-24 w-24'
    : isCurrentLesson
      ? 'h-[86px] w-[86px]'
      : 'h-20 w-20';

  const getVisualClasses = () => {
    switch (nodeKind) {
      case 'completed':
        return 'border-[#46A302] bg-[#58CC02] text-[#0B101E] shadow-[0_0_24px_rgba(88,204,2,0.4)]';
      case 'locked':
        return 'border-[#1E293B] bg-[#1A2530] text-slate-500 opacity-85 hover:opacity-100 hover:border-amber-500/40';
      case 'challenge':
        return 'border-[#C2410C] bg-gradient-to-br from-[#FF9600] to-[#F97316] text-[#0B101E] shadow-[0_0_22px_rgba(255,150,0,0.38)]';
      case 'milestone':
        return 'border-[#B45309] bg-gradient-to-br from-[#FACC15] to-[#FF9600] text-[#0B101E] ring-4 ring-[#FACC15]/25 shadow-[0_0_28px_rgba(250,204,21,0.4)]';
      case 'boss':
        return lesson.is_completed
          ? 'border-[#B45309] bg-gradient-to-br from-[#FACC15] via-[#FF9600] to-[#EF4444] text-[#0B101E] ring-4 ring-[#FACC15]/40 shadow-[0_0_32px_rgba(250,204,21,0.55)]'
          : 'border-[#991B1B] bg-gradient-to-br from-[#EF4444] via-[#F97316] to-[#F59E0B] text-[#0B101E] ring-4 ring-[#EF4444]/30 shadow-[0_0_30px_rgba(239,68,68,0.45)]';
      case 'current':
      default:
        return 'border-[#0284C7] bg-[#1CB0F6] text-[#0B101E] ring-4 ring-[#1CB0F6]/30 shadow-[0_0_26px_rgba(28,176,246,0.45)]';
    }
  };

  const renderIcon = () => {
    if (isLocked) return <Lock className="h-7 w-7" />;
    if (lesson.is_completed && nodeKind === 'boss') return <Crown className="h-10 w-10 stroke-[2.5]" />;
    if (lesson.is_completed) return <Check className="h-8 w-8 stroke-[3.2]" />;
    if (nodeKind === 'boss') return <Swords className="h-10 w-10 stroke-[2.5]" />;
    if (nodeKind === 'milestone') return <Star className="h-10 w-10 fill-current" />;
    if (nodeKind === 'challenge') return <Flame className="h-8 w-8 stroke-[2.5]" />;
    if (isCurrentLesson) return <Play className="h-8 w-8 fill-current" />;
    return <Code2 className="h-8 w-8 stroke-[2.5]" />;
  };

  const badgeLabel = isLocked
    ? null
    : isCurrentLesson && !lesson.is_completed
      ? 'START QUEST'
      : nodeKind === 'boss'
        ? lesson.is_completed
          ? 'BOSS CLEARED'
          : 'FINAL BOSS'
        : nodeKind === 'milestone' && !lesson.is_completed
          ? '★ MILESTONE'
          : nodeKind === 'challenge' && !lesson.is_completed
            ? 'CHALLENGE'
            : null;

  return (
    <div className="relative flex flex-col items-center">
      {badgeLabel && (
        <span
          className={`mb-2 rounded-xl border px-2.5 py-0.5 font-pixel text-[8px] uppercase tracking-wider shadow-md ${
            isCurrentLesson && !lesson.is_completed
              ? 'roadmap-pulse-badge border-[#1CB0F6] bg-[#0B101E] text-[#1CB0F6]'
              : nodeKind === 'boss'
                ? 'border-[#EF4444]/70 bg-[#2A0E12] text-[#FCA5A5]'
                : nodeKind === 'milestone'
                  ? isLight
                    ? 'border-[#D97706] bg-[#FEF3C7] text-[#78350F]'
                    : 'border-amber-400/60 bg-amber-500/15 text-amber-300'
                  : 'border-[#FF9600]/60 bg-[#261708] text-[#FF9600]'
          }`}
        >
          {badgeLabel}
        </span>
      )}

      <div className="relative flex items-center justify-center">
        {/* Pulsing halo for the active current lesson */}
        {isCurrentLesson && !isLocked && !lesson.is_completed && (
          <span
            aria-hidden="true"
            className="roadmap-current-ring pointer-events-none absolute -inset-2.5 rounded-full border-2"
            style={{ borderColor: accentColor }}
          />
        )}

        <button
          type="button"
          onClick={() => (isLocked ? onSelectLocked() : onSelectLesson(lesson))}
          aria-label={
            isLocked
              ? `${lesson.title} (Locked: ${prerequisiteText})`
              : `Open ${lesson.title}, +${lesson.xp_reward} XP`
          }
          aria-describedby={isLocked ? hintId : undefined}
          {...(isLocked ? ({ interestfor: hintId } as Record<string, string>) : {})}
          style={{ animationDelay: `${floatDelay}s` }}
          className={`lesson-node-platform lesson-node-float btn-3d group relative z-10 flex items-center justify-center rounded-full border-b-[6px] transition-transform hover:scale-105 focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-[#1CB0F6] active:border-b-0 ${sizeClass} ${getVisualClasses()}`}
        >
          {renderIcon()}
        </button>

        {/* Native hint popover explaining prerequisite for locked nodes */}
        {isLocked && (
          <div
            id={hintId}
            role="tooltip"
            {...({ popover: 'hint' } as Record<string, string>)}
            className="roadmap-hint-popover rounded-xl border border-[#FF9600]/60 bg-[#0B101E] px-3 py-2 text-center text-xs font-bold text-amber-200 shadow-2xl"
          >
            <p className="font-pixel text-[8px] uppercase text-[#FF9600]">Locked</p>
            <p className="mt-1 max-w-[220px] leading-snug text-slate-200">{prerequisiteText}</p>
          </div>
        )}
      </div>

      {/* Node Label */}
      <div className="mt-2.5 max-w-[190px] text-center sm:max-w-[220px]">
        <p
          className={`text-xs font-extrabold leading-snug sm:text-sm ${
            isLocked ? 'text-slate-400' : 'text-white'
          }`}
        >
          {lesson.title}
        </p>
        <p className="mt-0.5 text-[11px] font-bold text-slate-400">
          {isLocked ? (
            'Locked'
          ) : lesson.is_completed ? (
            <span className="text-[#89E219]">Completed • +{lesson.xp_reward} XP</span>
          ) : (
            <span
              className={
                isLight
                  ? 'inline-block rounded-full border border-[#68A8E4] bg-[#E8F4FF]/95 px-2 py-0.5 text-[#083358] shadow-xs'
                  : undefined
              }
              style={isLight ? undefined : { color: accentColor }}
            >
              +{lesson.xp_reward} XP
            </span>
          )}
        </p>
      </div>
    </div>
  );
}
