import { BookOpen, Crown, Lock, Sparkles, Trophy } from 'lucide-react';
import { useTheme } from '../../context/useTheme';
import {
  WINDING_X_PCT,
  getWorldMeta,
  resolveRoadmapNodeKind,
} from '../../data/roadmapWorlds';
import type { Lesson, ModuleItem } from '../../types/pyrex';
import { RetroCoinAnimation } from '../LottieWidgets';
import { PixelCloudSprite } from '../PixelCloudDecor';
import { RoadmapMascotBubble } from './RoadmapMascotBubble';
import { RoadmapNode } from './RoadmapNode';
import { RoadmapSnakeGuide } from './RoadmapSnakeGuide';
import { TreasureChest3D } from './TreasureChest3D';

interface RoadmapWorldSectionProps {
  mod: ModuleItem;
  activeLessonId: number | null;
  snakeWorldId: number | null;
  isAuthenticated: boolean;
  theoryExplored?: boolean;
  onOpenLesson: (moduleId: number, lessonId: number) => void;
  onLockedClick: (mod: ModuleItem) => void;
  onOpenStudyGuide: (mod: ModuleItem) => void;
  onOpenChapterQuiz: (mod: ModuleItem) => void;
  sectionRef?: (el: HTMLElement | null) => void;
}

const NODE_ROW_HEIGHT = 178; // px vertical spacing per node row

export function RoadmapWorldSection({
  mod,
  activeLessonId,
  snakeWorldId,
  isAuthenticated,
  theoryExplored = false,
  onOpenLesson,
  onLockedClick,
  onOpenStudyGuide,
  onOpenChapterQuiz,
  sectionRef,
}: RoadmapWorldSectionProps) {
  const { isLight } = useTheme();
  const meta = getWorldMeta(mod);
  const locked = mod.is_locked;
  const completedCount = mod.lessons.filter((l) => l.is_completed).length;
  const totalCount = mod.lessons.length;
  const completionPct = totalCount > 0 ? Math.round((completedCount / totalCount) * 100) : 0;
  const isWorldCleared = totalCount > 0 && completedCount === totalCount;
  const isBossWorld = Boolean(meta.isFinalBossWorld);

  // Determine where the Snake Guide sits in this world (on the active lesson, or first node of World 1)
  const snakeLessonIndex =
    snakeWorldId === mod.id
      ? Math.max(
          0,
          mod.lessons.findIndex((l) => l.id === activeLessonId)
        )
      : -1;

  const prerequisiteText =
    mod.unlock_requirement ||
    `Complete World ${Math.max(1, mod.order_index - 1)} Star Trial to unlock ${meta.worldName}.`;

  return (
    <section
      ref={sectionRef}
      id={`world-${mod.order_index}`}
      className="scroll-mt-24 relative"
    >
      {/* World Banner Header */}
      <div
        className={`relative overflow-hidden rounded-3xl border-2 bg-gradient-to-br p-5 shadow-xl transition-all sm:p-6 ${
          isLight ? meta.lightBannerBg : meta.bannerBg
        } ${locked ? 'border-[#263640] opacity-90' : 'border-b-4'}`}
        style={!locked ? { borderColor: meta.accentColor } : undefined}
      >
        {/* Subtle Decorative Cloud Accent in World Banner */}
        <div
          aria-hidden="true"
          className="pointer-events-none absolute -top-2 right-6 opacity-50 sm:right-12"
        >
          <PixelCloudSprite width={96} variant="wispy" isLight={isLight} />
        </div>
        <div className="flex flex-col gap-4 md:flex-row md:items-center md:justify-between">
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <span
                className="inline-flex items-center gap-1 rounded-lg px-2.5 py-0.5 font-pixel text-[9px] font-bold uppercase"
                style={{
                  backgroundColor: locked ? '#475569' : meta.accentColor,
                  color: locked ? '#FFFFFF' : '#0B101E',
                }}
              >
                {isBossWorld && <Crown className="h-3 w-3" />}
                {meta.realmTag}
              </span>
              <span className="rounded-md border border-[#263640] bg-[#0B101E]/90 px-2 py-0.5 text-[10px] font-extrabold uppercase text-slate-300">
                {mod.difficulty}
              </span>
              <span className="inline-flex items-center gap-1 font-vt text-lg leading-none tracking-wide text-[#FF9600]">
                <RetroCoinAnimation size={16} />+{mod.xp_reward} XP
              </span>
              {isWorldCleared && (
                <span className="inline-flex items-center gap-1 rounded-lg border border-[#58CC02]/50 bg-[#58CC02]/15 px-2 py-0.5 text-[11px] font-black text-[#89E219]">
                  <Trophy className="h-3 w-3" />
                  WORLD CLEARED
                </span>
              )}
            </div>

            <h2 className="font-silkscreen mt-2 text-xl font-bold text-white sm:text-2xl">
              {meta.worldName}{' '}
              <span className="text-sm font-semibold text-slate-400">
                — {mod.title.replace(/^Module\s*\d+:\s*/i, '')}
              </span>
            </h2>
            <p className="mt-1 text-sm font-semibold text-slate-300">{mod.subtitle}</p>

            {/* World Completion Progress Bar */}
            <div className="mt-3 flex max-w-md items-center gap-3">
              <div className="h-2.5 flex-1 overflow-hidden rounded-full bg-[#0B101E]">
                <div
                  className="h-full rounded-full transition-all duration-500"
                  style={{
                    width: `${Math.max(locked ? 0 : 4, completionPct)}%`,
                    backgroundColor: isWorldCleared ? '#58CC02' : meta.accentColor,
                  }}
                />
              </div>
              <span className="text-xs font-black text-slate-300">
                {completedCount}/{totalCount} ({completionPct}%)
              </span>
            </div>

            {locked && (
              <p className="mt-2 text-xs font-bold text-amber-300/90">
                Prerequisite: {prerequisiteText}
              </p>
            )}
          </div>

          {/* World Actions */}
          <div className="flex shrink-0 flex-wrap items-center gap-2.5">
            {locked ? (
              <button
                type="button"
                onClick={() => onLockedClick(mod)}
                className="btn-3d inline-flex items-center gap-2 rounded-2xl border-2 border-[#37464F] border-b-4 bg-[#202F36] px-4 py-2.5 text-xs font-black uppercase tracking-wider text-[#FF9600] hover:border-[#FF9600] active:border-b-2"
              >
                <Lock className="h-4 w-4" />
                {isAuthenticated ? 'Locked' : 'Unlock World'}
              </button>
            ) : (
              <>
                <button
                  type="button"
                  onClick={() => onOpenStudyGuide(mod)}
                  className={`btn-3d inline-flex items-center gap-1.5 rounded-2xl border-2 border-b-4 px-4 py-2 text-xs font-black uppercase tracking-wider active:border-b-2 ${
                    !theoryExplored && completedCount === 0
                      ? 'border-[#58CC02] bg-[#58CC02]/20 text-[#89E219] ring-2 ring-[#58CC02]/30'
                      : 'border-[#37464F] bg-[#202F36] text-[#58CC02] hover:border-[#58CC02]'
                  }`}
                >
                  <BookOpen className="h-3.5 w-3.5" />
                  {theoryExplored ? 'Explore Theory ✓' : 'Learn Theory First'}
                </button>
                <button
                  type="button"
                  onClick={() => onOpenChapterQuiz(mod)}
                  className="btn-3d inline-flex items-center gap-1.5 rounded-2xl border-b-4 border-[#1899D6] bg-[#1CB0F6] px-4 py-2 text-xs font-black uppercase tracking-wider text-[#0B101E] hover:brightness-105 active:border-b-0"
                >
                  <Sparkles className="h-3.5 w-3.5" />
                  Chapter Quiz
                </button>
              </>
            )}
          </div>
        </div>
      </div>

      {/* Winding Adventure Path */}
      <div className="relative mx-auto mt-8 max-w-2xl">
        {/* Decorative Sky Clouds Flanking Each World Trail */}
        <div
          aria-hidden="true"
          className="animate-cloud-sway pointer-events-none absolute -left-16 top-20 hidden opacity-35 lg:block"
        >
          <PixelCloudSprite width={116} variant="fluffy" isLight={isLight} />
        </div>
        <div
          aria-hidden="true"
          className="animate-cloud-sway pointer-events-none absolute -right-14 bottom-24 hidden opacity-30 lg:block"
          style={{ animationDelay: '-3.2s' }}
        >
          <PixelCloudSprite width={128} variant="cumulus" isLight={isLight} />
        </div>

        {/* Lesson Nodes positioned along the winding curve */}
        <div className="relative z-10">
          {mod.lessons.map((lesson: Lesson, idx: number) => {
            const xPct = WINDING_X_PCT[idx % WINDING_X_PCT.length];
            const isCurrentLesson = !locked && lesson.id === activeLessonId;
            const nodeKind = resolveRoadmapNodeKind(mod, lesson, isCurrentLesson, isBossWorld);
            const showSnakeHere = idx === snakeLessonIndex;
            const showMascotHere =
              !locked && (lesson.is_milestone || (isCurrentLesson && idx === 0 && !showSnakeHere));

            // Place snake / mascot on the opposite side of the center so it never covers the node or label
            const companionOnLeft = xPct >= 50;

            return (
              <div
                key={lesson.id}
                className="relative flex items-start justify-center"
                style={{ height: `${NODE_ROW_HEIGHT}px` }}
              >
                {/* Positioned Node */}
                <div
                  className="absolute top-3 -translate-x-1/2"
                  style={{ left: `${xPct}%` }}
                >
                  <RoadmapNode
                    lesson={lesson}
                    nodeKind={nodeKind}
                    isCurrentLesson={isCurrentLesson}
                    isLocked={locked}
                    prerequisiteText={prerequisiteText}
                    accentColor={meta.accentColor}
                    onSelectLesson={(l) => onOpenLesson(mod.id, l.id)}
                    onSelectLocked={() => onLockedClick(mod)}
                    floatDelay={idx * -0.31}
                  />
                </div>

                {/* Snake Guide beside active node (flip sides if Pip bubble also renders here) */}
                {showSnakeHere && (
                  <div
                    className={`hidden sm:block absolute top-3 ${
                      (showMascotHere ? !companionOnLeft : companionOnLeft)
                        ? 'left-3 md:left-6'
                        : 'right-3 md:right-6'
                    }`}
                  >
                    <RoadmapSnakeGuide
                      mood={isBossWorld ? 'boss' : isWorldCleared ? 'excited' : 'guiding'}
                      accentColor={meta.accentColor}
                    />
                  </div>
                )}

                {/* Existing Owl Mascot (Pip) with contextual tip at milestones */}
                {showMascotHere && (
                  <div
                    className={`hidden md:block absolute top-1 ${
                      companionOnLeft ? 'left-0' : 'right-0'
                    }`}
                  >
                    <RoadmapMascotBubble
                      title={
                        isBossWorld
                          ? 'PIP • FINAL BOSS'
                          : `PIP • WORLD ${meta.worldNumber}`
                      }
                      message={meta.mascotTip}
                      mood={isWorldCleared ? 'celebrating' : isBossWorld ? 'thinking' : 'happy'}
                      align={companionOnLeft ? 'left' : 'right'}
                      accentColor={meta.accentColor}
                    />
                  </div>
                )}
              </div>
            );
          })}
        </div>

        {totalCount > 0 && (
          <div className="relative z-10 mt-5 flex justify-center pb-4">
            <TreasureChest3D
              unlocked={isWorldCleared}
              claimed={false}
              canClaim={false}
              autoOpenOnly
              requirement={`Complete all ${totalCount} lessons in ${meta.worldName} to open this chest.`}
            />
          </div>
        )}

        {/* Mobile/Tablet compact Pip tip card at unlocked world milestone */}
        {!locked && (
          <div className="mt-2 flex justify-center md:hidden">
            <RoadmapMascotBubble
              title={`PIP • WORLD ${meta.worldNumber}`}
              message={meta.mascotTip}
              mood={isWorldCleared ? 'celebrating' : 'happy'}
              accentColor={meta.accentColor}
            />
          </div>
        )}
      </div>
    </section>
  );
}
