import {
  ChevronDown,
  ChevronUp,
  FileText,
  Lock,
  RefreshCw,
  Upload,
  X,
  Zap,
} from 'lucide-react';
import { useCallback, useEffect, useRef, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { DailyQuestsPanel } from '../components/DailyQuestsPanel';
import { DynamicChapterQuizModal } from '../components/DynamicChapterQuizModal';
import { AuthGateModal } from '../components/LessonModal';
import { PixelHourglassLoader } from '../components/LottieWidgets';
import { MascotGuideCard } from '../components/MascotStages';
import { OwlMascot } from '../components/OwlMascot';
import { RoadmapHeader } from '../components/roadmap/RoadmapHeader';
import { RoadmapWorldSection } from '../components/roadmap/RoadmapWorldSection';
import { StreakStatusDialog } from '../components/StreakStatusDialog';
import { StudyMaterialReader } from '../components/StudyMaterialReader';
import { useAuth } from '../context/useAuth';
import { findActiveLessonId } from '../data/roadmapWorlds';
import {
  fetchCurriculum,
  fetchCurriculumSource,
  fetchDashboard,
  fetchModuleStudyMaterial,
  reloadCurriculumPdf,
  uploadCurriculumPdf,
} from '../services/api';
import type {
  CurriculumSourceInfo,
  DashboardResponse,
  ModuleItem,
  ModuleStudyMaterial,
} from '../types/pyrex';
import { attachDialogLightDismissFallback } from '../utils/dialogHelpers';
import { getExploredModuleIds, markModuleTheoryExplored } from '../utils/theoryProgress';

export function CurriculumPage() {
  const { isAuthenticated, user } = useAuth();
  const navigate = useNavigate();
  const [modules, setModules] = useState<ModuleItem[]>([]);
  const [dashboard, setDashboard] = useState<DashboardResponse | null>(null);
  const [curriculumSource, setCurriculumSource] = useState<CurriculumSourceInfo | null>(null);
  const [uploadingPdf, setUploadingPdf] = useState(false);
  const [pdfNotice, setPdfNotice] = useState<string | null>(null);
  const [showToolsDrawer, setShowToolsDrawer] = useState(false);
  const [quizModalModule, setQuizModalModule] = useState<ModuleItem | null>(null);
  const [studyModalModule, setStudyModalModule] = useState<ModuleItem | null>(null);
  const [studyModalData, setStudyModalData] = useState<ModuleStudyMaterial | null>(null);
  const [studyDialogOpen, setStudyDialogOpen] = useState(false);
  const [loadingStudy, setLoadingStudy] = useState(false);
  const [exploredScope, setExploredScope] = useState<{
    userId: number | null;
    ids: number[];
  }>(() => ({ userId: user?.id ?? null, ids: getExploredModuleIds(user?.id) }));
  const studyDialogRef = useRef<HTMLDialogElement>(null);
  const studyReqIdRef = useRef(0);
  const pdfInputRef = useRef<HTMLInputElement>(null);
  const worldRefs = useRef<Record<number, HTMLElement | null>>({});
  const [reloadNonce, setReloadNonce] = useState(0);
  const [loadedKey, setLoadedKey] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [gateModalModule, setGateModalModule] = useState<string | undefined>(undefined);
  const [gateOpen, setGateOpen] = useState(false);
  const [streakDialogOpen, setStreakDialogOpen] = useState(false);
  const [lockedNotice, setLockedNotice] = useState<string | null>(null);

  const currentUserId = user?.id ?? null;
  const exploredModuleIds =
    exploredScope.userId === currentUserId
      ? exploredScope.ids
      : getExploredModuleIds(currentUserId);

  const requestKey = `${isAuthenticated}-${user?.id ?? 'guest'}-${user?.xp ?? 0}-${user?.timezone ?? 'UTC'}-${user?.streak ?? 0}-${reloadNonce}`;
  const loading = loadedKey !== requestKey;
  const showFullLoader = loading && modules.length === 0;

  useEffect(() => {
    let active = true;
    const promises: [
      Promise<{ modules: ModuleItem[] }>,
      Promise<DashboardResponse | null>,
      Promise<CurriculumSourceInfo | null>,
    ] = [
      fetchCurriculum(),
      isAuthenticated ? fetchDashboard().catch(() => null) : Promise.resolve(null),
      fetchCurriculumSource().catch(() => null),
    ];

    Promise.all(promises)
      .then(([currData, dashData, srcData]) => {
        if (!active) return;
        setModules(currData.modules);
        setDashboard(dashData);
        setCurriculumSource(srcData);
        setError(null);
      })
      .catch((err) => {
        if (!active) return;
        setError(
          err instanceof Error
            ? err.message
            : 'Could not load curriculum. Ensure the FastAPI backend is running on port 8000.'
        );
      })
      .finally(() => {
        if (active) setLoadedKey(requestKey);
      });

    return () => {
      active = false;
    };
  }, [isAuthenticated, requestKey]);

  // Clean up study modal state & unmount PDF.js worker whenever native <dialog> closes (Esc, backdrop, button)
  useEffect(() => {
    const dialog = studyDialogRef.current;
    if (!dialog) return;
    const cleanupFallback = attachDialogLightDismissFallback(dialog);
    const handleClose = () => {
      dialog.returnValue = '';
      studyReqIdRef.current += 1;
      setStudyDialogOpen(false);
      setStudyModalData(null);
      setStudyModalModule(null);
      setLoadingStudy(false);
    };
    dialog.addEventListener('close', handleClose);
    return () => {
      cleanupFallback();
      dialog.removeEventListener('close', handleClose);
    };
  }, []);

  const handleMarkExplored = useCallback(
    (modId: number) => {
      markModuleTheoryExplored(modId, currentUserId);
      setExploredScope((prev) => {
        const baseIds =
          prev.userId === currentUserId ? prev.ids : getExploredModuleIds(currentUserId);
        if (prev.userId === currentUserId && baseIds.includes(modId)) {
          return prev;
        }
        return {
          userId: currentUserId,
          ids: baseIds.includes(modId) ? baseIds : [...baseIds, modId],
        };
      });
    },
    [currentUserId]
  );

  const handleOpenStudyGuide = async (mod: ModuleItem) => {
    const reqId = ++studyReqIdRef.current;
    setStudyModalModule(mod);
    setStudyModalData(null);
    setStudyDialogOpen(true);
    setLoadingStudy(true);
    if (studyDialogRef.current && !studyDialogRef.current.open) {
      studyDialogRef.current.showModal();
    }
    try {
      const data = await fetchModuleStudyMaterial(mod.id);
      if (studyReqIdRef.current !== reqId) return;
      setStudyModalData(data);
      handleMarkExplored(mod.id);
    } catch (err) {
      if (studyReqIdRef.current !== reqId) return;
      setLockedNotice(err instanceof Error ? err.message : 'Unable to load study material.');
      studyDialogRef.current?.close();
    } finally {
      if (studyReqIdRef.current === reqId) {
        setLoadingStudy(false);
      }
    }
  };

  const handleUploadPdfFile = async (file: File | undefined) => {
    if (!file) return;
    setUploadingPdf(true);
    setPdfNotice(null);
    try {
      const updated = await uploadCurriculumPdf(file);
      setCurriculumSource(updated);
      setPdfNotice(
        `Loaded "${updated.source_filename}" (${updated.chapters.length} chapters, ${updated.page_count} pages). All quizzes now draw from this PDF!`
      );
      setReloadNonce((n) => n + 1);
    } catch (err) {
      setPdfNotice(err instanceof Error ? err.message : 'PDF upload failed.');
    } finally {
      setUploadingPdf(false);
      if (pdfInputRef.current) pdfInputRef.current.value = '';
    }
  };

  const handleReloadDiskPdf = async () => {
    setUploadingPdf(true);
    setPdfNotice(null);
    try {
      const updated = await reloadCurriculumPdf();
      setCurriculumSource(updated);
      setPdfNotice(
        `Reloaded "${updated.source_filename}" (${updated.chapters.length} chapters) from disk!`
      );
      setReloadNonce((n) => n + 1);
    } catch (err) {
      setPdfNotice(err instanceof Error ? err.message : 'Could not reload PDF from disk.');
    } finally {
      setUploadingPdf(false);
    }
  };

  const handleLockedClick = (mod: ModuleItem) => {
    if (!isAuthenticated) {
      setGateModalModule(mod.title);
      setGateOpen(true);
    } else {
      setLockedNotice(
        mod.unlock_requirement ||
          `Complete the World ${Math.max(1, mod.order_index - 1)} Star Trial to unlock ${mod.title}!`
      );
    }
  };

  const handleJumpToWorld = (moduleId: number) => {
    const el = worldRefs.current[moduleId];
    if (el) {
      el.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }
  };

  const activeUser = dashboard?.user ?? user;
  const charInfo = dashboard?.character_info;
  const mascotInfo = dashboard?.mascot_current;

  const totalLessonsCount =
    dashboard?.total_lessons ?? modules.reduce((acc, m) => acc + m.lessons.length, 0);
  const completedLessonsCount =
    dashboard?.completed_lessons_count ??
    modules.reduce((acc, m) => acc + m.lessons.filter((l) => l.is_completed).length, 0);
  const overallProgressPct =
    dashboard?.overall_progress_pct ??
    (totalLessonsCount > 0 ? Math.round((completedLessonsCount / totalLessonsCount) * 100) : 0);

  const activeLessonId = findActiveLessonId(modules);
  const activeWorld =
    modules.find((m) => m.lessons.some((l) => l.id === activeLessonId)) ??
    modules.find((m) => !m.is_locked) ??
    null;

  const handleContinueActive = () => {
    if (activeWorld && activeLessonId !== null) {
      navigate(`/lesson/${activeWorld.id}/${activeLessonId}`);
    } else if (dashboard?.next_lesson) {
      navigate(`/lesson/${dashboard.next_lesson.module_id}/${dashboard.next_lesson.id}`);
    }
  };

  return (
    <div className="bg-pixel-grid min-h-screen bg-[#0B101E] pb-24 pt-6 text-slate-100">
      <div className="mx-auto max-w-5xl px-4 sm:px-6">
        {/* Compact Gaming-Style Roadmap Header */}
        <RoadmapHeader
          isAuthenticated={isAuthenticated}
          user={activeUser}
          characterInfo={charInfo}
          modules={modules}
          completedLessonsCount={completedLessonsCount}
          totalLessonsCount={totalLessonsCount}
          overallProgressPct={overallProgressPct}
          rankAllTime={dashboard?.rank_all_time}
          activeWorldId={activeWorld?.id ?? null}
          onJumpToWorld={handleJumpToWorld}
          onContinueActive={handleContinueActive}
          hasActiveLesson={Boolean(activeWorld && activeLessonId !== null)}
          onOpenStreakDialog={isAuthenticated ? () => setStreakDialogOpen(true) : undefined}
        />

        {/* Collapsible Daily Quests Panel (3 difficulty slots, automatic XP settlement) */}
        {isAuthenticated && dashboard?.daily_quests && (
          <DailyQuestsPanel
            dailyQuests={dashboard.daily_quests}
            onRefreshNeeded={() => setReloadNonce((n) => n + 1)}
          />
        )}

        {/* Onboarding Nudge if character or skill assessment not done yet */}
        {isAuthenticated && activeUser && (!activeUser.character_class || !activeUser.assessment_completed) && (
          <div className="mb-6 flex flex-wrap items-center justify-between gap-4 rounded-2xl border-2 border-[#FF9600]/50 bg-[#1A2029] px-5 py-3.5">
            <p className="text-sm font-bold text-slate-100">
              {!activeUser.character_class
                ? 'Forge your RPG hero class to personalize your Pyrex adventure!'
                : 'Complete the 3-minute Skill Trial to calibrate your starting world and earn a Wayfarer Scarf!'}
            </p>
            <Link
              to={!activeUser.character_class ? '/character-select' : '/assessment'}
              className="btn-3d rounded-xl border-b-4 border-[#CC7700] bg-[#FF9600] px-4 py-2 text-xs font-black uppercase text-[#0B101E] active:border-b-0"
            >
              {!activeUser.character_class ? 'Choose Character' : 'Take Skill Trial'}
            </Link>
          </div>
        )}

        {/* Guest Signup Strip */}
        {!isAuthenticated && (
          <div className="mb-6 flex flex-wrap items-center justify-between gap-4 rounded-2xl border-2 border-[#1CB0F6]/40 bg-[#131F24] px-5 py-4">
            <div>
              <p className="font-pixel text-[9px] uppercase tracking-widest text-[#FF9600]">
                World 1 Open • Free Preview
              </p>
              <p className="mt-1 text-sm font-bold text-slate-200">
                Try World 1 right now, or create a free hero profile to unlock Worlds 2–9 and save XP.
              </p>
            </div>
            <Link
              to="/login?mode=signup"
              className="btn-3d shrink-0 rounded-xl border-b-4 border-[#CC7700] bg-[#FF9600] px-4 py-2.5 font-silkscreen text-xs font-bold uppercase text-[#0B101E] active:border-b-0"
            >
              Create Hero Profile
            </Link>
          </div>
        )}

        {lockedNotice && (
          <div
            role="status"
            className="mb-6 flex items-center justify-between gap-4 rounded-2xl border-2 border-[#FF9600]/50 bg-[#1F1A14] px-5 py-3.5 text-sm font-bold text-amber-200"
          >
            <div className="flex items-center gap-2.5">
              <Lock className="h-4 w-4 shrink-0 text-[#FF9600]" />
              <span>{lockedNotice}</span>
            </div>
            <button
              type="button"
              onClick={() => setLockedNotice(null)}
              className="text-xs font-black uppercase text-slate-400 hover:text-white"
            >
              Dismiss
            </button>
          </div>
        )}

        {/* Compact Collapsible Companion & Syllabus Drawer (keeps the roadmap clean) */}
        {(curriculumSource || (isAuthenticated && activeUser)) && (
          <div className="mb-8 rounded-2xl border border-[#263640] bg-[#131F24]/80">
            <button
              type="button"
              onClick={() => setShowToolsDrawer((prev) => !prev)}
              aria-expanded={showToolsDrawer}
              className="flex w-full items-center justify-between px-4 py-3 text-left text-xs font-extrabold text-slate-300 hover:text-white"
            >
              <span className="inline-flex items-center gap-2">
                <FileText className="h-4 w-4 text-[#1CB0F6]" />
                <span>
                  Syllabus Source:{' '}
                  <strong className="text-white">
                    {curriculumSource?.chapters.length ?? modules.length} Modules
                  </strong>
                  {mascotInfo ? ` • Pip Spirit Power ${mascotInfo.power_pct}%` : ''}
                </span>
              </span>
              {showToolsDrawer ? (
                <ChevronUp className="h-4 w-4 text-slate-400" />
              ) : (
                <ChevronDown className="h-4 w-4 text-slate-400" />
              )}
            </button>

            {showToolsDrawer && (
              <div className="grid gap-4 border-t border-[#263640] p-4 md:grid-cols-12">
                {curriculumSource && (
                  <div className="md:col-span-7">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-pixel text-[9px] uppercase text-[#1CB0F6]">
                        Dynamic Curriculum PDFs
                      </span>
                      <span
                        className={`rounded-md px-2 py-0.5 text-[10px] font-extrabold uppercase ${
                          curriculumSource.gemini_enabled
                            ? 'bg-[#58CC02]/20 text-[#89E219]'
                            : 'bg-purple-500/20 text-purple-200'
                        }`}
                      >
                        {curriculumSource.gemini_enabled
                          ? 'Gemini AI Active'
                          : 'Dynamic Syllabus Engine'}
                      </span>
                    </div>
                    <p className="mt-1 text-xs font-bold text-white">
                      {curriculumSource.source_filename}
                    </p>
                    {isAuthenticated && activeUser?.is_admin && (
                      <div className="mt-3 flex flex-wrap gap-2">
                        <input
                          ref={pdfInputRef}
                          type="file"
                          accept="application/pdf,.pdf"
                          className="hidden"
                          onChange={(e) => void handleUploadPdfFile(e.target.files?.[0])}
                        />
                        <button
                          type="button"
                          disabled={uploadingPdf}
                          onClick={() => pdfInputRef.current?.click()}
                          className="btn-3d inline-flex items-center gap-1.5 rounded-xl border-b-4 border-[#1899D6] bg-[#1CB0F6] px-3.5 py-2 text-xs font-black uppercase text-[#0B101E] disabled:opacity-60 active:border-b-0"
                        >
                          <Upload className="h-3.5 w-3.5" />
                          {uploadingPdf ? 'Parsing PDF...' : 'Upload Study PDF'}
                        </button>
                        {curriculumSource.pdf_exists_on_disk && (
                          <button
                            type="button"
                            disabled={uploadingPdf}
                            onClick={() => void handleReloadDiskPdf()}
                            className="btn-3d inline-flex items-center gap-1.5 rounded-xl border-2 border-[#37464F] border-b-4 bg-[#202F36] px-3.5 py-2 text-xs font-extrabold uppercase text-slate-200 disabled:opacity-60 active:border-b-2"
                          >
                            <RefreshCw className="h-3.5 w-3.5" />
                            Reload PDFs
                          </button>
                        )}
                      </div>
                    )}
                    {pdfNotice && (
                      <p
                        role="status"
                        className="mt-2.5 rounded-xl border border-[#1CB0F6]/40 bg-[#0B101E] px-3 py-2 text-xs font-bold text-[#1CB0F6]"
                      >
                        {pdfNotice}
                      </p>
                    )}
                  </div>
                )}

                {isAuthenticated && activeUser && (
                  <div className="md:col-span-5">
                    <div className="mb-2 flex items-center justify-between">
                      <span className="font-pixel text-[9px] uppercase text-[#FF9600]">
                        Pip Spirit Power
                      </span>
                      <span className="inline-flex items-center gap-1 text-xs font-black text-[#1CB0F6]">
                        <Zap className="h-3 w-3" />
                        {mascotInfo?.power_pct ?? 25}%
                      </span>
                    </div>
                    <MascotGuideCard
                      stage={activeUser.mascot_stage}
                      title={`Stage ${activeUser.mascot_stage}: ${mascotInfo?.name ?? 'Dimmed Spirit'}`}
                      className="border-0 bg-[#0B101E] p-3"
                    >
                      <p className="text-xs text-slate-300">
                        {mascotInfo?.greeting ??
                          'Complete Python quests to restore my lost spiritual energy!'}
                      </p>
                    </MascotGuideCard>
                  </div>
                )}
              </div>
            )}
          </div>
        )}

        {/* Main Python Adventure Winding Roadmap (Modules 1 to 9) */}
        {showFullLoader ? (
          <div className="flex min-h-[340px] items-center justify-center rounded-3xl border-2 border-[#1E293B] bg-[#131F24]/70">
            <PixelHourglassLoader size={56} label="Charting Your Python Adventure..." />
          </div>
        ) : error ? (
          <div className="rounded-3xl border-2 border-rose-500/40 bg-[#131F24] p-8 text-center">
            <OwlMascot size={78} mood="thinking" className="mx-auto mb-4" />
            <h2 className="font-silkscreen text-lg font-bold text-white">
              Backend Connection Needed
            </h2>
            <p className="mx-auto mt-2 max-w-md text-sm text-slate-300">{error}</p>
            <button
              type="button"
              onClick={() => setReloadNonce((n) => n + 1)}
              className="btn-3d mt-5 rounded-2xl border-b-4 border-[#1899D6] bg-[#1CB0F6] px-6 py-2.5 text-sm font-black uppercase tracking-wider text-[#0B101E] active:border-b-0"
            >
              Retry Connection
            </button>
          </div>
        ) : (
          <div className="space-y-12">
            {modules.map((mod, idx) => (
              <div key={mod.id}>
                <RoadmapWorldSection
                  mod={mod}
                  activeLessonId={activeLessonId}
                  snakeWorldId={activeWorld?.id ?? null}
                  isAuthenticated={isAuthenticated}
                  theoryExplored={exploredModuleIds.includes(mod.id)}
                  onOpenLesson={(moduleId, lessonId) => navigate(`/lesson/${moduleId}/${lessonId}`)}
                  onLockedClick={handleLockedClick}
                  onOpenStudyGuide={(m) => void handleOpenStudyGuide(m)}
                  onOpenChapterQuiz={(m) => setQuizModalModule(m)}
                  sectionRef={(el) => {
                    worldRefs.current[mod.id] = el;
                  }}
                />

                {/* Inter-world transition bridge */}
                {idx < modules.length - 1 && (
                  <div
                    aria-hidden="true"
                    className="mx-auto my-4 flex flex-col items-center gap-1.5"
                  >
                    <span className="h-2.5 w-2.5 rounded-full bg-[#263640]" />
                    <span className="h-2.5 w-2.5 rounded-full bg-[#263640]" />
                    <span className="rounded-full border border-[#263640] bg-[#131F24] px-3 py-0.5 font-pixel text-[8px] uppercase text-slate-400">
                      Portal to World {modules[idx + 1].order_index}
                    </span>
                    <span className="h-2.5 w-2.5 rounded-full bg-[#263640]" />
                  </div>
                )}
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Native <dialog> Auth Gate Modal for Guests */}
      <AuthGateModal
        open={gateOpen}
        moduleTitle={gateModalModule}
        onClose={() => setGateOpen(false)}
      />

      {/* Native <dialog> Daily Streak, Calendar, Freeze & Timezone Controls */}
      {isAuthenticated && (
        <StreakStatusDialog
          open={streakDialogOpen}
          onClose={() => setStreakDialogOpen(false)}
          initialSummary={dashboard?.streak_summary}
          onUpdated={(updatedSummary) => {
            setDashboard((prev) =>
              prev ? { ...prev, streak_summary: updatedSummary } : prev
            );
            setReloadNonce((n) => n + 1);
          }}
        />
      )}

      {/* Multi-Question Dynamic Chapter Quiz Modal */}
      <DynamicChapterQuizModal
        open={quizModalModule !== null}
        module={quizModalModule}
        onClose={() => setQuizModalModule(null)}
        onTheoryExplored={handleMarkExplored}
      />

      {/* Native <dialog> Module Study Material Reader */}
      <dialog
        ref={studyDialogRef}
        {...({ closedby: 'any' } as Record<string, string>)}
        aria-label={studyModalModule ? `Study guide for ${studyModalModule.title}` : 'Module Study Guide'}
        className="m-auto max-h-[92vh] w-[min(96vw,900px)] overflow-y-auto rounded-3xl border-2 border-[#334155] bg-[#0B101E] p-0 text-slate-100 shadow-2xl"
      >
        {studyDialogOpen && (
          <div className="relative p-5 sm:p-7">
            <button
              type="button"
              onClick={() => studyDialogRef.current?.close()}
              aria-label="Close study guide"
              className="absolute top-5 right-5 z-10 rounded-xl border border-slate-700 bg-[#131F24] p-2 text-slate-400 hover:text-white"
            >
              <X className="h-4 w-4" />
            </button>

            {loadingStudy || !studyModalData ? (
              <div className="flex min-h-[260px] items-center justify-center">
                <PixelHourglassLoader size={52} label="Loading Module Study Material..." />
              </div>
            ) : (
              <StudyMaterialReader
                material={studyModalData}
                primaryActionLabel={
                  studyModalModule?.lessons[0] ? 'Start Lesson 1' : 'Take Chapter Quiz'
                }
                onPrimaryAction={() => {
                  const target = studyModalModule;
                  if (target) handleMarkExplored(target.id);
                  studyDialogRef.current?.close();
                  if (target?.lessons[0]) {
                    navigate(`/lesson/${target.id}/${target.lessons[0].id}`);
                  } else if (target) {
                    setQuizModalModule(target);
                  }
                }}
                secondaryActionLabel="Take 5-Question Quiz"
                onSecondaryAction={() => {
                  const target = studyModalModule;
                  if (target) handleMarkExplored(target.id);
                  studyDialogRef.current?.close();
                  if (target) setQuizModalModule(target);
                }}
                onExplored={handleMarkExplored}
              />
            )}
          </div>
        )}
      </dialog>
    </div>
  );
}
