import {
  BookOpen,
  CheckCircle2,
  Heart,
  Lightbulb,
  Lock,
  Play,
  RefreshCw,
  RotateCcw,
  Sparkles,
  Terminal,
  Volume2,
  VolumeX,
  X,
  XCircle,
} from 'lucide-react';
import { useCallback, useEffect, useId, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { useAuth } from '../context/useAuth';
import { useMascot } from '../context/useMascot';
import {
  ApiError,
  fetchModuleStudyMaterial,
  runPythonCode,
  startDynamicQuiz,
  submitLesson,
} from '../services/api';
import type {
  DynamicQuestion,
  Lesson,
  LessonSubmitResponse,
  ModuleStudyMaterial,
} from '../types/pyrex';
import { PixelHourglassLoader, RetroCoinAnimation, SlitheringLoaderBar } from './LottieWidgets';
import { MascotSpeechBubble, OwlMascot } from './OwlMascot';
import { PythonCodeEditor } from './PythonCodeEditor';
import { StudyMaterialReader } from './StudyMaterialReader';
import { hasExploredModuleTheory, markModuleTheoryExplored } from '../utils/theoryProgress';

/**
 * Light-dismiss fallback for browsers lacking native <dialog closedby="any">.
 */
function attachDialogLightDismissFallback(dialog: HTMLDialogElement, onClose: () => void) {
  if ('closedBy' in HTMLDialogElement.prototype) {
    return () => {};
  }
  const isOutside = (e: PointerEvent) => {
    const r = dialog.getBoundingClientRect();
    return e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom;
  };
  let pressedOutside = false;
  const onDown = (e: PointerEvent) => {
    pressedOutside = isOutside(e);
  };
  const onUp = (e: PointerEvent) => {
    if (pressedOutside && isOutside(e)) {
      dialog.close();
      onClose();
    }
  };
  dialog.addEventListener('pointerdown', onDown);
  dialog.addEventListener('pointerup', onUp);
  return () => {
    dialog.removeEventListener('pointerdown', onDown);
    dialog.removeEventListener('pointerup', onUp);
  };
}

let sharedAudioCtx: AudioContext | null = null;

function playFeedbackTone(kind: 'success' | 'error') {
  try {
    const AudioCtx =
      window.AudioContext ||
      (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
    if (!AudioCtx) return;
    if (!sharedAudioCtx || sharedAudioCtx.state === 'closed') {
      sharedAudioCtx = new AudioCtx();
    }
    if (sharedAudioCtx.state === 'suspended') {
      void sharedAudioCtx.resume();
    }
    const ctx = sharedAudioCtx;
    const osc = ctx.createOscillator();
    const gain = ctx.createGain();
    osc.connect(gain);
    gain.connect(ctx.destination);
    if (kind === 'success') {
      osc.type = 'triangle';
      osc.frequency.setValueAtTime(523.25, ctx.currentTime);
      osc.frequency.setValueAtTime(659.25, ctx.currentTime + 0.08);
      osc.frequency.setValueAtTime(783.99, ctx.currentTime + 0.16);
      gain.gain.setValueAtTime(0.08, ctx.currentTime);
      gain.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + 0.35);
      osc.start();
      osc.stop(ctx.currentTime + 0.36);
    } else {
      osc.type = 'sawtooth';
      osc.frequency.setValueAtTime(220, ctx.currentTime);
      osc.frequency.setValueAtTime(170, ctx.currentTime + 0.12);
      gain.gain.setValueAtTime(0.06, ctx.currentTime);
      gain.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + 0.28);
      osc.start();
      osc.stop(ctx.currentTime + 0.3);
    }
  } catch {
    // Ignore audio context restrictions
  }
}

export function formatQuestionTypeLabel(qtype: string): string {
  switch (qtype) {
    case 'mcq':
      return 'Multiple Choice';
    case 'fill_blank':
      return 'Fill in the Blank';
    case 'output_prediction':
      return 'Output Prediction';
    case 'debugging':
      return 'Debugging';
    case 'code':
      return 'Code Quest';
    default:
      return qtype.toUpperCase();
  }
}

interface AuthGateModalProps {
  open: boolean;
  moduleTitle?: string;
  onClose: () => void;
}

/**
 * Native <dialog> modal shown when an unauthenticated user clicks Module 2+.
 */
export function AuthGateModal({ open, moduleTitle, onClose }: AuthGateModalProps) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  const navigate = useNavigate();

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;

    if (open && !dialog.open) {
      dialog.showModal();
    } else if (!open && dialog.open) {
      dialog.close();
    }

    const cleanupFallback = attachDialogLightDismissFallback(dialog, onClose);
    const handleClose = () => {
      dialog.returnValue = '';
      onClose();
    };
    dialog.addEventListener('close', handleClose);
    return () => {
      cleanupFallback();
      dialog.removeEventListener('close', handleClose);
    };
  }, [open, onClose]);

  return (
    <dialog
      ref={dialogRef}
      {...({ closedby: 'any' } as Record<string, string>)}
      aria-labelledby={titleId}
      className="m-auto w-[min(92vw,480px)] rounded-3xl border-2 border-[#334155] bg-[#131F24] p-0 text-slate-100 shadow-2xl"
    >
      <div className="relative p-6 sm:p-8">
        <button
          type="button"
          onClick={() => dialogRef.current?.close()}
          aria-label="Close modal"
          className="absolute top-4 right-4 rounded-xl border border-slate-700 bg-[#0B101E] p-2 text-slate-400 hover:text-white"
        >
          <X className="h-4 w-4" />
        </button>

        <div className="mb-5 flex flex-col items-center text-center">
          <div className="mb-3 flex h-12 w-12 items-center justify-center rounded-2xl border-2 border-[#FF9600]/40 bg-[#FF9600]/15 text-[#FF9600]">
            <Lock className="h-6 w-6" />
          </div>
          <h1 id={titleId} className="font-silkscreen text-xl font-bold text-white">
            {moduleTitle ? `Unlock ${moduleTitle}` : 'Unlock the Full Adventure'}
          </h1>
        </div>

        <MascotSpeechBubble mood="wink" owlSize={74} className="mb-6">
          <p className="font-bold text-white">
            &ldquo;Create a free account to save your XP and unlock the rest of the adventure!&rdquo;
          </p>
        </MascotSpeechBubble>

        <div className="flex flex-col gap-3">
          <button
            type="button"
            autoFocus
            onClick={() => {
              dialogRef.current?.close();
              navigate('/login?mode=signup');
            }}
            className="btn-3d w-full rounded-2xl border-b-4 border-[#CC7700] bg-[#FF9600] px-5 py-3.5 text-center text-sm font-black uppercase tracking-wider text-[#0B101E] hover:brightness-105 active:border-b-0"
          >
            Create Free Account
          </button>
          <button
            type="button"
            onClick={() => {
              dialogRef.current?.close();
              navigate('/login');
            }}
            className="btn-3d w-full rounded-2xl border-2 border-[#37464F] border-b-4 bg-[#202F36] px-5 py-3 text-center text-sm font-extrabold uppercase tracking-wider text-[#1CB0F6] hover:bg-[#263840] active:border-b-2"
          >
            I Already Have an Account
          </button>
          <button
            type="button"
            onClick={() => dialogRef.current?.close()}
            className="mt-1 py-2 text-xs font-bold uppercase tracking-wider text-slate-400 hover:text-slate-200"
          >
            Keep Exploring Module 1
          </button>
        </div>
      </div>
    </dialog>
  );
}

interface LessonWorkspaceProps {
  lesson: Lesson;
  moduleTitle: string;
  lessonIndex: number;
  totalLessons: number;
  hasNextLesson: boolean;
  onCompleteSuccess?: () => void;
  onNextLesson: () => void;
  onExit: () => void;
}

/**
 * Shared Duolingo-style interactive lesson experience powered by dynamically
 * generated curriculum questions (MCQ, fill-in-the-blank, output prediction,
 * debugging, and Python coding).
 */
export function LessonWorkspace({
  lesson,
  moduleTitle,
  lessonIndex,
  totalLessons,
  hasNextLesson,
  onCompleteSuccess,
  onNextLesson,
  onExit,
}: LessonWorkspaceProps) {
  const { applyXpUpdate, refreshUser } = useAuth();
  const { triggerCelebrate } = useMascot();

  const [sessionId, setSessionId] = useState<number | null>(null);
  const [question, setQuestion] = useState<DynamicQuestion | null>(null);
  const [generationSource, setGenerationSource] = useState<string>('curriculum_engine');
  const [difficultyPref, setDifficultyPref] = useState<'auto' | 'easy' | 'medium' | 'hard'>('auto');
  const [loadingQuestion, setLoadingQuestion] = useState<boolean>(true);
  const [loadError, setLoadError] = useState<string | null>(null);

  const [code, setCode] = useState('');
  const [selectedChoice, setSelectedChoice] = useState<number | null>(null);
  const [textAnswer, setTextAnswer] = useState('');
  const [stdout, setStdout] = useState('');
  const [runError, setRunError] = useState<string | null>(null);
  const [isRunning, setIsRunning] = useState(false);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [submitResult, setSubmitResult] = useState<LessonSubmitResponse | null>(null);
  const [hearts, setHearts] = useState(5);
  const [soundEnabled, setSoundEnabled] = useState(true);
  const [authError, setAuthError] = useState(false);
  const [showStudyPanel, setShowStudyPanel] = useState(
    () => lessonIndex === 0 && !hasExploredModuleTheory(lesson.module_id)
  );
  const [showHint, setShowHint] = useState(false);
  const [studyMaterial, setStudyMaterial] = useState<ModuleStudyMaterial | null>(null);
  const [loadingStudy, setLoadingStudy] = useState(true);

  useEffect(() => {
    let active = true;
    setLoadingStudy(true);
    fetchModuleStudyMaterial(lesson.module_id)
      .then((mat) => {
        if (active) setStudyMaterial(mat);
      })
      .catch(() => {
        if (active) setShowStudyPanel(false);
      })
      .finally(() => {
        if (active) setLoadingStudy(false);
      });
    return () => {
      active = false;
    };
  }, [lesson.module_id]);

  const loadFreshQuestion = useCallback(
    async (diff: 'auto' | 'easy' | 'medium' | 'hard') => {
      setLoadingQuestion(true);
      setLoadError(null);
      setAuthError(false);
      setSubmitResult(null);
      setSelectedChoice(null);
      setTextAnswer('');
      setShowHint(false);
      setStdout('');
      setRunError(null);

      try {
        const res = await startDynamicQuiz({
          module_id: lesson.module_id,
          lesson_id: lesson.id,
          difficulty: diff,
          count: 1,
        });
        const first = res.questions[0] ?? null;
        setSessionId(res.session_id);
        setQuestion(first);
        setGenerationSource(res.generation_source);
        setCode(first?.starter_code || '');
      } catch (err) {
        if (err instanceof ApiError && err.status === 401) {
          setAuthError(true);
        } else {
          setLoadError(err instanceof Error ? err.message : 'Unable to generate question.');
        }
      } finally {
        setLoadingQuestion(false);
      }
    },
    [lesson.id, lesson.module_id]
  );

  useEffect(() => {
    void loadFreshQuestion(difficultyPref);
  }, [loadFreshQuestion, difficultyPref]);

  const progressPercent = Math.round(
    ((lessonIndex + (submitResult?.correct ? 1 : 0)) / Math.max(totalLessons, 1)) * 100
  );

  const qType = question?.question_type ?? 'mcq';
  const usesChoiceCards =
    qType === 'mcq' || (qType === 'output_prediction' && (question?.choices.length ?? 0) > 0);
  const usesTextInput =
    qType === 'fill_blank' ||
    (qType === 'output_prediction' && (question?.choices.length ?? 0) === 0);
  const usesCodeEditor = qType === 'code' || qType === 'debugging';

  const handleRunCode = async () => {
    setIsRunning(true);
    setRunError(null);
    try {
      const res = await runPythonCode(code);
      setStdout(res.stdout);
      setRunError(res.error);
    } catch (err) {
      setRunError(err instanceof Error ? err.message : 'Unable to reach Python runner.');
    } finally {
      setIsRunning(false);
    }
  };

  const handleCheck = async () => {
    if (!question || sessionId === null) return;
    setIsSubmitting(true);
    setAuthError(false);
    try {
      const res = await submitLesson({
        module_id: lesson.module_id,
        lesson_id: lesson.id,
        session_id: sessionId,
        question_id: question.id,
        code: usesCodeEditor ? code : undefined,
        selected_choice_index: usesChoiceCards ? selectedChoice ?? undefined : undefined,
        text_answer: usesTextInput ? textAnswer : undefined,
      });
      setSubmitResult(res);
      if (usesCodeEditor) {
        setStdout(res.stdout);
        setRunError(res.error);
      }
      if (res.correct) {
        triggerCelebrate();
        if (soundEnabled) playFeedbackTone('success');
        if (typeof res.total_xp === 'number') {
          applyXpUpdate(res.total_xp, lesson.id);
          void refreshUser();
        }
        onCompleteSuccess?.();
      } else {
        if (soundEnabled) playFeedbackTone('error');
        setShowHint(true);
        setHearts((h) => Math.max(1, h - 1));
      }
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        setAuthError(true);
      } else {
        setSubmitResult({
          correct: false,
          xp_earned: 0,
          total_xp: null,
          mascot_feedback: err instanceof Error ? err.message : 'Could not verify answer.',
          stdout: '',
          error: null,
          leveled_up: false,
          new_level: null,
          evolved: false,
          evolution_stage: null,
          mascot_stage: null,
          unlocked_next_module: null,
          new_achievements: [],
        });
      }
    } finally {
      setIsSubmitting(false);
    }
  };

  // Support number key selection 1-4 on choice-based questions
  useEffect(() => {
    if (!usesChoiceCards || !question || submitResult?.correct) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.ctrlKey || e.metaKey || e.altKey) return;
      const target = e.target as HTMLElement | null;
      if (
        target &&
        (target.tagName === 'INPUT' ||
          target.tagName === 'TEXTAREA' ||
          target.tagName === 'SELECT' ||
          target.isContentEditable)
      ) {
        return;
      }
      const idx = Number(e.key) - 1;
      if (idx >= 0 && idx < question.choices.length) {
        setSelectedChoice(idx);
        setSubmitResult(null);
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [usesChoiceCards, question, submitResult?.correct]);

  const canCheck =
    !loadingQuestion &&
    question !== null &&
    (usesChoiceCards
      ? selectedChoice !== null
      : usesTextInput
        ? textAnswer.trim().length > 0
        : code.trim().length > 0);

  return (
    <div className="bg-pixel-grid flex min-h-[82vh] flex-col justify-between bg-[#0B101E] text-slate-100">
      {/* Top Progress + Hearts Bar */}
      <div className="border-b-2 border-[#1E293B] bg-[#0B101E]/95 px-4 py-4 sm:px-8">
        <div className="mx-auto flex max-w-5xl items-center gap-4">
          <button
            type="button"
            onClick={onExit}
            aria-label="Exit lesson"
            className="rounded-xl border border-slate-700 bg-[#131F24] p-2 text-slate-300 hover:text-white"
          >
            <X className="h-5 w-5" />
          </button>

          <div className="flex-1">
            <div className="mb-1 flex items-center justify-between text-xs font-bold text-slate-400">
              <span className="truncate">{moduleTitle}</span>
              <span className="font-silkscreen text-[#1CB0F6]">
                {lessonIndex + 1} / {totalLessons}
              </span>
            </div>
            <div className="h-3.5 w-full overflow-hidden rounded-full bg-[#1E293B]">
              <div
                className="h-full rounded-full bg-gradient-to-r from-[#58CC02] to-[#89E219] transition-all duration-300"
                style={{ width: `${Math.max(8, progressPercent)}%` }}
              />
            </div>
          </div>

          <button
            type="button"
            onClick={() => setSoundEnabled((s) => !s)}
            aria-label={soundEnabled ? 'Mute sound effects' : 'Enable sound effects'}
            className="rounded-xl border border-slate-700 bg-[#131F24] p-2 text-slate-300 hover:text-white"
          >
            {soundEnabled ? (
              <Volume2 className="h-4 w-4 text-[#1CB0F6]" />
            ) : (
              <VolumeX className="h-4 w-4" />
            )}
          </button>

          <div className="flex items-center gap-1.5 rounded-xl border-2 border-[#37464F] bg-[#131F24] px-3 py-1.5 text-sm font-black text-rose-400">
            <Heart className="h-4 w-4 fill-rose-500 text-rose-500" />
            <span>{hearts}</span>
          </div>
        </div>
      </div>

      {/* Main Challenge Body (or Learn-First Theory Explorer before starting module) */}
      <div className="mx-auto w-full max-w-5xl flex-1 px-4 py-6 sm:px-8 sm:py-8">
        {showStudyPanel ? (
          loadingStudy ? (
            <div className="flex min-h-[340px] items-center justify-center">
              <PixelHourglassLoader size={56} label="Loading Module Theory from PDF..." />
            </div>
          ) : studyMaterial ? (
            <StudyMaterialReader
              material={studyMaterial}
              primaryActionLabel="I've Explored the Theory — Start Challenge!"
              onPrimaryAction={() => {
                markModuleTheoryExplored(lesson.module_id);
                setShowStudyPanel(false);
              }}
              secondaryActionLabel="Skip to Challenge"
              onSecondaryAction={() => {
                markModuleTheoryExplored(lesson.module_id);
                setShowStudyPanel(false);
              }}
            />
          ) : null
        ) : loadingQuestion ? (
          <div className="flex min-h-[340px] items-center justify-center">
            <PixelHourglassLoader size={56} label="Generating Fresh Syllabus Question..." />
          </div>
        ) : authError ? (
          <div className="mx-auto max-w-lg rounded-3xl border-2 border-[#FF9600]/40 bg-[#131F24] p-8 text-center">
            <OwlMascot size={78} mood="wink" className="mx-auto mb-3" />
            <h2 className="font-silkscreen text-lg font-bold text-white">
              Sign in to access this chapter
            </h2>
            <p className="mt-2 text-sm text-slate-300">
              Level 1 is open to everyone, while higher chapters unlock with a free Pyrex account.
            </p>
          </div>
        ) : loadError || !question ? (
          <div className="mx-auto max-w-lg rounded-3xl border-2 border-rose-500/40 bg-[#131F24] p-8 text-center">
            <p className="font-silkscreen text-lg text-white">Could Not Generate Question</p>
            <p className="mt-2 text-sm text-slate-300">{loadError ?? 'No question returned.'}</p>
            <button
              type="button"
              onClick={() => void loadFreshQuestion(difficultyPref)}
              className="btn-3d mt-5 rounded-2xl border-b-4 border-[#1899D6] bg-[#1CB0F6] px-5 py-2.5 text-xs font-black uppercase text-[#0B101E]"
            >
              Try Again
            </button>
          </div>
        ) : (
          <div className="grid gap-6 lg:grid-cols-12">
            {/* Left Column: Mascot, Syllabus Context & Controls */}
            <div className="space-y-5 lg:col-span-5">
              <div className="flex flex-wrap items-center gap-2">
                <span className="rounded-lg border border-[#FF9600]/40 bg-[#FF9600]/15 px-2.5 py-1 font-pixel text-[10px] text-[#FF9600]">
                  +{lesson.xp_reward} XP
                </span>
                <span className="rounded-lg border border-[#1CB0F6]/40 bg-[#1CB0F6]/15 px-2.5 py-1 text-xs font-extrabold uppercase text-[#1CB0F6]">
                  {formatQuestionTypeLabel(question.question_type)}
                </span>
                <span className="rounded-lg border border-slate-700 bg-[#131F24] px-2.5 py-1 text-[11px] font-extrabold uppercase text-slate-300">
                  {question.difficulty}
                </span>
                <span className="inline-flex items-center gap-1 rounded-lg border border-purple-500/40 bg-purple-500/15 px-2 py-1 text-[10px] font-bold uppercase text-purple-200">
                  <Sparkles className="h-3 w-3" />
                  {generationSource.includes('gemini') ? 'Gemini AI' : 'Dynamic Syllabus'}
                </span>
              </div>

              <h1 className="font-silkscreen text-2xl font-bold text-white">
                {question.title || lesson.title}
              </h1>

              {/* Difficulty Selector + Fresh Question Regenerate */}
              <div className="flex flex-wrap items-center gap-2">
                <select
                  aria-label="Question difficulty"
                  value={difficultyPref}
                  onChange={(e) =>
                    setDifficultyPref(e.target.value as 'auto' | 'easy' | 'medium' | 'hard')
                  }
                  className="rounded-xl border border-[#37464F] bg-[#131F24] px-3 py-1.5 text-xs font-bold text-slate-200 focus:border-[#1CB0F6] focus:outline-none"
                >
                  <option value="auto">Difficulty: Auto</option>
                  <option value="easy">Easy</option>
                  <option value="medium">Medium</option>
                  <option value="hard">Hard</option>
                </select>
                <button
                  type="button"
                  onClick={() => void loadFreshQuestion(difficultyPref)}
                  className="inline-flex items-center gap-1.5 rounded-xl border border-[#37464F] bg-[#131F24] px-3 py-1.5 text-xs font-extrabold text-[#1CB0F6] hover:border-[#1CB0F6]"
                >
                  <RefreshCw className="h-3.5 w-3.5" />
                  Fresh Question
                </button>
                {studyMaterial && (
                  <button
                    type="button"
                    onClick={() => setShowStudyPanel(true)}
                    className="inline-flex items-center gap-1.5 rounded-xl border border-[#37464F] bg-[#131F24] px-3 py-1.5 text-xs font-extrabold text-[#58CC02] transition-colors hover:border-[#58CC02]"
                  >
                    <BookOpen className="h-3.5 w-3.5" />
                    Explore Theory
                  </button>
                )}
              </div>

              <MascotSpeechBubble
                mood={
                  submitResult?.correct
                    ? 'celebrating'
                    : submitResult && !submitResult.correct
                      ? 'thinking'
                      : 'happy'
                }
                owlSize={70}
              >
                <p className="text-xs font-extrabold uppercase tracking-wider text-[#FF9600]">
                  Curriculum Concept • {question.topic}
                </p>
                <p className="mt-1 text-sm text-slate-200">
                  {question.concept_intro || lesson.concept_intro}
                </p>
              </MascotSpeechBubble>

              <div className="rounded-2xl border-2 border-[#263640] bg-[#131F24] p-4">
                <p className="text-xs font-extrabold uppercase tracking-wider text-[#1CB0F6]">
                  Your Mission
                </p>
                <p className="mt-1.5 whitespace-pre-line text-base font-bold text-white">
                  {question.prompt}
                </p>
                <div className="mt-3 border-t border-[#263640] pt-3">
                  <button
                    type="button"
                    onClick={() => setShowHint((h) => !h)}
                    className="inline-flex items-center gap-1.5 text-xs font-extrabold uppercase tracking-wider text-[#FF9600] hover:underline"
                  >
                    <Lightbulb className="h-3.5 w-3.5" />
                    {showHint ? 'Hide Module PDF Hint' : 'Show Hint (from Module PDF)'}
                  </button>
                  {showHint && (
                    <p className="mt-2 rounded-xl border border-[#FF9600]/30 bg-[#0B101E] px-3 py-2 text-xs font-semibold leading-relaxed text-amber-100">
                      {question.hint || lesson.mascot_tip}
                    </p>
                  )}
                </div>
              </div>
            </div>

            {/* Right Column: Dynamic Question Interactive Workspace */}
            <div className="lg:col-span-7">
              {usesChoiceCards ? (
                <div className="space-y-4">
                  {question.code_snippet && (
                    <pre className="font-code overflow-x-auto rounded-2xl border-2 border-[#1E293B] bg-[#090D16] p-4 text-sm text-emerald-300">
                      {question.code_snippet}
                    </pre>
                  )}
                  <div className="space-y-3">
                    {question.choices.map((choice, idx) => {
                      const isSelected = selectedChoice === idx;
                      return (
                        <button
                          key={`${idx}-${choice}`}
                          type="button"
                          onClick={() => {
                            setSelectedChoice(idx);
                            setSubmitResult(null);
                          }}
                          className={`btn-3d flex w-full items-center gap-4 rounded-2xl border-2 border-b-4 px-5 py-4 text-left transition-colors active:border-b-2 ${
                            isSelected
                              ? 'border-[#1CB0F6] bg-[#1CB0F6]/15 text-white'
                              : 'border-[#37464F] bg-[#131F24] text-slate-200 hover:border-slate-500 hover:bg-[#19272E]'
                          }`}
                        >
                          <span
                            className={`flex h-8 w-8 shrink-0 items-center justify-center rounded-xl border-2 font-silkscreen text-xs font-bold ${
                              isSelected
                                ? 'border-[#1CB0F6] bg-[#1CB0F6] text-[#0B101E]'
                                : 'border-[#37464F] bg-[#0B101E] text-slate-400'
                            }`}
                          >
                            {idx + 1}
                          </span>
                          <code className="font-code text-sm sm:text-base">{choice}</code>
                        </button>
                      );
                    })}
                  </div>
                </div>
              ) : usesTextInput ? (
                <div className="space-y-4 rounded-2xl border-2 border-[#334155] bg-[#131F24] p-5 shadow-xl">
                  {question.code_snippet && (
                    <div>
                      <p className="mb-2 text-xs font-extrabold uppercase tracking-wider text-slate-400">
                        {qType === 'output_prediction'
                          ? 'Trace This Python Code'
                          : 'Complete the Blank (____)'}
                      </p>
                      <pre className="font-code overflow-x-auto rounded-xl border-2 border-[#1E293B] bg-[#090D16] p-4 text-sm text-emerald-300">
                        {question.code_snippet}
                      </pre>
                    </div>
                  )}

                  <div>
                    <label
                      htmlFor="pyrex-text-answer"
                      className="mb-2 block text-xs font-extrabold uppercase tracking-wider text-[#1CB0F6]"
                    >
                      {qType === 'output_prediction'
                        ? 'Predicted Console Output'
                        : 'Your Fill-in-the-Blank Answer'}
                    </label>
                    <input
                      id="pyrex-text-answer"
                      type="text"
                      value={textAnswer}
                      onChange={(e) => {
                        setTextAnswer(e.target.value);
                        if (submitResult) setSubmitResult(null);
                      }}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter' && canCheck && !isSubmitting) {
                          void handleCheck();
                        }
                      }}
                      placeholder={
                        qType === 'output_prediction'
                          ? 'Type exact printed output...'
                          : 'Type the missing token/term...'
                      }
                      className="font-code w-full rounded-xl border-2 border-[#37464F] bg-[#0B101E] px-4 py-3 text-base text-white placeholder:text-slate-500 focus:border-[#1CB0F6] focus:outline-none"
                    />
                  </div>
                </div>
              ) : (
                <div
                  data-surface="dark-code"
                  className="overflow-hidden rounded-2xl border-2 border-[#334155] bg-[#131F24] shadow-xl"
                >
                  {/* Editor Top Chrome */}
                  <div className="flex items-center justify-between border-b-2 border-[#1E293B] bg-[#0F172A] px-4 py-2.5">
                    <div className="flex items-center gap-2">
                      <span className="h-3 w-3 rounded-full bg-rose-500/80" />
                      <span className="h-3 w-3 rounded-full bg-amber-400/80" />
                      <span className="h-3 w-3 rounded-full bg-emerald-500/80" />
                      <span className="ml-2 font-code text-xs font-semibold text-slate-400">
                        {qType === 'debugging' ? 'debug_quest.py' : 'quest.py'}
                      </span>
                    </div>
                    <div className="flex items-center gap-2">
                      <button
                        type="button"
                        onClick={() => {
                          setCode(question.starter_code || '');
                          setStdout('');
                          setRunError(null);
                          setSubmitResult(null);
                        }}
                        className="inline-flex items-center gap-1 rounded-lg border border-slate-700 bg-[#131F24] px-2.5 py-1 text-xs font-bold text-slate-300 hover:text-white"
                      >
                        <RotateCcw className="h-3 w-3" />
                        Reset
                      </button>
                      <button
                        type="button"
                        onClick={handleRunCode}
                        disabled={isRunning}
                        className="btn-3d inline-flex items-center gap-1.5 rounded-xl border-b-4 border-[#1899D6] bg-[#1CB0F6] px-3.5 py-1.5 text-xs font-black uppercase tracking-wider text-[#0B101E] hover:brightness-105 disabled:opacity-60 active:border-b-0"
                      >
                        <Play className="h-3.5 w-3.5 fill-current" />
                        {isRunning ? 'Running...' : 'Run Code'}
                      </button>
                    </div>
                  </div>

                  {/* Modern Python Code Editor */}
                  <PythonCodeEditor
                    id="pyrex-lesson-editor"
                    ariaLabel="Python Code Editor"
                    value={code}
                    onChange={(next) => {
                      setCode(next);
                      if (submitResult) setSubmitResult(null);
                    }}
                    onRun={() => void handleRunCode()}
                    minHeight="210px"
                    maxHeight="380px"
                    placeholder="# Write or fix your Python code here..."
                  />

                  {/* Output Console */}
                  <div className="border-t-2 border-[#1E293B] bg-[#090D16] p-4">
                    <div className="mb-1.5 flex items-center justify-between text-xs font-extrabold uppercase tracking-wider text-slate-400">
                      <span className="inline-flex items-center gap-2">
                        <Terminal className="h-3.5 w-3.5 text-[#FF9600]" />
                        Console Output
                      </span>
                      {(isRunning || isSubmitting) && <SlitheringLoaderBar width={110} />}
                    </div>
                    {runError ? (
                      <pre className="font-code whitespace-pre-wrap text-xs text-rose-400">
                        {runError}
                      </pre>
                    ) : stdout ? (
                      <pre className="font-code whitespace-pre-wrap text-xs text-slate-100">
                        {stdout}
                      </pre>
                    ) : (
                      <p className="font-code text-xs text-slate-500">
                        Click &ldquo;Run Code&rdquo; to preview your output, or &ldquo;Check&rdquo;
                        to submit.
                      </p>
                    )}
                  </div>
                </div>
              )}
            </div>
          </div>
        )}
      </div>

      {/* Bottom Sticky Check / Feedback Bar (hidden while exploring theory) */}
      {!showStudyPanel && (
      <div
        className={`sticky bottom-0 border-t-2 px-4 py-4 transition-colors sm:px-8 ${
          submitResult?.correct
            ? 'border-[#58CC02]/50 bg-[#142913]'
            : submitResult && !submitResult.correct
              ? 'border-[#FF4B4B]/50 bg-[#2C1418]'
              : 'border-[#1E293B] bg-[#131F24]'
        }`}
      >
        <div className="mx-auto flex max-w-5xl flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <div className="flex items-center gap-3">
            {submitResult ? (
              submitResult.correct ? (
                <>
                  <CheckCircle2 className="h-8 w-8 shrink-0 text-[#58CC02]" />
                  <div>
                    <p className="flex items-center gap-2 font-silkscreen text-sm font-bold text-[#89E219]">
                      Quest Complete!
                      {submitResult.xp_earned > 0 && (
                        <span className="inline-flex items-center gap-1 rounded-lg bg-[#58CC02]/20 px-2 py-0.5 text-xs">
                          <RetroCoinAnimation size={18} />+{submitResult.xp_earned} XP
                        </span>
                      )}
                    </p>
                    <p className="text-sm font-semibold text-emerald-100">
                      {submitResult.mascot_feedback}
                    </p>
                    {submitResult.explanation && (
                      <p className="mt-1 text-xs text-emerald-200/80">{submitResult.explanation}</p>
                    )}
                    {(submitResult.leveled_up ||
                      submitResult.evolved ||
                      submitResult.new_achievements.length > 0) && (
                      <div className="mt-1.5 flex flex-wrap gap-1.5" aria-live="polite">
                        {submitResult.leveled_up && submitResult.new_level && (
                          <span className="rounded-lg border border-[#1CB0F6]/50 bg-[#1CB0F6]/20 px-2 py-0.5 text-[11px] font-black text-[#1CB0F6]">
                            Level Up → Lv.{submitResult.new_level}!
                          </span>
                        )}
                        {submitResult.evolved && submitResult.evolution_stage && (
                          <span className="rounded-lg border border-[#FF9600]/50 bg-[#FF9600]/20 px-2 py-0.5 text-[11px] font-black text-[#FF9600]">
                            Hero Evolved → Stage {submitResult.evolution_stage}!
                          </span>
                        )}
                        {submitResult.new_achievements.map((a) => (
                          <span
                            key={a.id}
                            className="rounded-lg border border-amber-400/50 bg-amber-500/20 px-2 py-0.5 text-[11px] font-black text-amber-200"
                          >
                            ★ {a.title}
                          </span>
                        ))}
                      </div>
                    )}
                  </div>
                </>
              ) : (
                <>
                  <XCircle className="h-8 w-8 shrink-0 text-[#FF4B4B]" />
                  <div>
                    <p className="font-silkscreen text-sm font-bold text-[#FF6B6B]">
                      Not quite right
                    </p>
                    <p className="text-sm font-semibold text-rose-100">
                      {submitResult.mascot_feedback}
                    </p>
                  </div>
                </>
              )
            ) : (
              <p className="text-sm font-bold text-slate-400">
                Ready to test your answer? Press <span className="text-white">Check</span>!
              </p>
            )}
          </div>

          <div className="flex items-center gap-3">
            {submitResult?.correct ? (
              <button
                type="button"
                onClick={onNextLesson}
                className="btn-3d w-full rounded-2xl border-b-4 border-[#46A302] bg-[#58CC02] px-7 py-3 text-sm font-black uppercase tracking-wider text-[#0B101E] hover:brightness-105 sm:w-auto active:border-b-0"
              >
                {hasNextLesson ? 'Continue' : 'Finish Chapter'}
              </button>
            ) : (
              <button
                type="button"
                disabled={!canCheck || isSubmitting}
                onClick={handleCheck}
                className="btn-3d w-full rounded-2xl border-b-4 border-[#46A302] bg-[#58CC02] px-8 py-3 text-sm font-black uppercase tracking-wider text-[#0B101E] hover:brightness-105 disabled:cursor-not-allowed disabled:border-[#263640] disabled:bg-[#202F36] disabled:text-slate-500 sm:w-auto active:border-b-0"
              >
                {isSubmitting ? 'Checking...' : 'Check'}
              </button>
            )}
          </div>
        </div>
      </div>
      )}
    </div>
  );
}

interface LessonModalProps {
  open: boolean;
  lesson: Lesson | null;
  moduleTitle: string;
  lessonIndex: number;
  totalLessons: number;
  hasNextLesson: boolean;
  onClose: () => void;
  onCompleteSuccess?: () => void;
  onNextLesson: () => void;
}

/**
 * Native <dialog> wrapper for rendering LessonWorkspace as an interactive modal.
 */
export function LessonModal({
  open,
  lesson,
  moduleTitle,
  lessonIndex,
  totalLessons,
  hasNextLesson,
  onClose,
  onCompleteSuccess,
  onNextLesson,
}: LessonModalProps) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const titleId = useId();

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;

    if (open && lesson && !dialog.open) {
      dialog.showModal();
    } else if ((!open || !lesson) && dialog.open) {
      dialog.close();
    }

    const cleanupFallback = attachDialogLightDismissFallback(dialog, onClose);
    const handleClose = () => {
      dialog.returnValue = '';
      onClose();
    };
    dialog.addEventListener('close', handleClose);
    return () => {
      cleanupFallback();
      dialog.removeEventListener('close', handleClose);
    };
  }, [open, lesson, onClose]);

  return (
    <dialog
      ref={dialogRef}
      {...({ closedby: 'any' } as Record<string, string>)}
      aria-labelledby={titleId}
      className="m-auto w-[min(96vw,960px)] max-h-[92vh] overflow-y-auto rounded-3xl border-2 border-[#334155] bg-[#0B101E] p-0 text-slate-100 shadow-2xl"
    >
      <span id={titleId} className="sr-only">
        {lesson ? `${moduleTitle}: ${lesson.title}` : 'Interactive Lesson'}
      </span>
      {lesson && (
        <LessonWorkspace
          key={lesson.id}
          lesson={lesson}
          moduleTitle={moduleTitle}
          lessonIndex={lessonIndex}
          totalLessons={totalLessons}
          hasNextLesson={hasNextLesson}
          onCompleteSuccess={onCompleteSuccess}
          onNextLesson={onNextLesson}
          onExit={() => dialogRef.current?.close()}
        />
      )}
    </dialog>
  );
}
