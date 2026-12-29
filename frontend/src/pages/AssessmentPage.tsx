import { motion } from 'framer-motion';
import {
  ArrowLeft,
  ArrowRight,
  CheckCircle2,
  Clock,
  Compass,
  Flame,
  Lightbulb,
  ShieldCheck,
  Sparkles,
  Swords,
  Trophy,
} from 'lucide-react';
import { useCallback, useEffect, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { formatQuestionTypeLabel } from '../utils/questionLabels';
import { ActivityRewardPills } from '../components/ActivityRewardPills';
import { PixelHourglassLoader, RetroCoinAnimation } from '../components/LottieWidgets';
import { MascotGuideCard } from '../components/MascotStages';
import { FloatingCloudPair } from '../components/PixelCloudDecor';
import { StudyMaterialReader } from '../components/StudyMaterialReader';
import { useAuth } from '../context/useAuth';
import { useMascot } from '../context/useMascot';
import { useTheme } from '../context/useTheme';
import {
  fetchCurriculum,
  fetchModuleStudyMaterial,
  startAssessment,
  submitAssessment,
} from '../services/api';
import type {
  AssessmentStartResponse,
  AssessmentSubmitResponse,
  ModuleStudyMaterial,
} from '../types/pyrex';

const SKILL_TIERS = [
  {
    id: 'new' as const,
    label: 'New',
    subtitle: 'Learn Module 1 first, then quiz!',
    description:
      'Study Module 1 from the curriculum PDF step-by-step first, then answer beginner questions strictly from what you just learned.',
    color: '#58CC02',
    lightColor: '#156800',
    icon: Compass,
  },
  {
    id: 'skilled' as const,
    label: 'Skilled',
    subtitle: 'Skip straight to a balanced quiz',
    description:
      'Balanced timed trial drawing fresh questions from the uploaded curriculum modules to calibrate your level.',
    color: '#1CB0F6',
    lightColor: '#064E80',
    icon: Swords,
  },
  {
    id: 'master' as const,
    label: 'Master',
    subtitle: 'Challenge yourself immediately',
    description:
      'Higher-difficulty trial from the active syllabus modules—prove your mastery to unlock levels right away!',
    color: '#A855F7',
    lightColor: '#5B21B6',
    icon: Flame,
  },
];

function formatTimer(seconds: number): string {
  const safe = Math.max(0, seconds);
  const mins = Math.floor(safe / 60);
  const secs = safe % 60;
  return `${mins}:${secs.toString().padStart(2, '0')}`;
}

export function AssessmentPage() {
  const { user, isAuthenticated, isLoading, setUserProfile } = useAuth();
  const { triggerCelebrate } = useMascot();
  const { isLight } = useTheme();
  const deadlineMsRef = useRef<number>(0);
  const [timeAnnounce, setTimeAnnounce] = useState('');
  const navigate = useNavigate();

  const [studyMaterial, setStudyMaterial] = useState<ModuleStudyMaterial | null>(null);
  const [session, setSession] = useState<AssessmentStartResponse | null>(null);
  const [currentIdx, setCurrentIdx] = useState(0);
  const [answers, setAnswers] = useState<Record<string, number | string>>({});
  const [showHint, setShowHint] = useState(false);
  const [secondsLeft, setSecondsLeft] = useState(0);
  const [starting, setStarting] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [result, setResult] = useState<AssessmentSubmitResponse | null>(null);
  const [error, setError] = useState<string | null>(null);

  const answersRef = useRef(answers);
  const submittedRef = useRef(false);

  useEffect(() => {
    answersRef.current = answers;
  }, [answers]);

  useEffect(() => {
    if (!isLoading && !isAuthenticated) {
      navigate('/login?mode=signup', { replace: true });
    }
  }, [isAuthenticated, isLoading, navigate]);

  const handleSubmitTrial = useCallback(
    async (activeSession: AssessmentStartResponse) => {
      if (submittedRef.current) return;
      submittedRef.current = true;
      setSubmitting(true);
      setError(null);
      try {
        const res = await submitAssessment(
          {
            assessment_id: activeSession.assessment_id,
            answers: answersRef.current,
          },
          `assessment-submit-${activeSession.assessment_id}`
        );
        setResult(res);
        setUserProfile(res.user);
        triggerCelebrate();
      } catch (err) {
        submittedRef.current = false;
        setError(err instanceof Error ? err.message : 'Unable to submit skill trial.');
      } finally {
        setSubmitting(false);
      }
    },
    [setUserProfile, triggerCelebrate]
  );

  // Wall-clock deadline countdown so background tab throttling never drifts behind server UTC timer
  useEffect(() => {
    if (!session || result) return;

    const syncClock = () => {
      const rem = Math.max(0, Math.ceil((deadlineMsRef.current - Date.now()) / 1000));
      setSecondsLeft(rem);
      if (rem === 60 || rem === 30 || rem === 10) {
        setTimeAnnounce(`${rem} seconds remaining`);
      }
    };
    syncClock();
    const id = window.setInterval(syncClock, 250);
    document.addEventListener('visibilitychange', syncClock);
    return () => {
      window.clearInterval(id);
      document.removeEventListener('visibilitychange', syncClock);
    };
  }, [session, result]);

  // Auto-submit cleanly from an effect (never inside a setState updater) when deadline expires
  useEffect(() => {
    if (session && !result && secondsLeft === 0 && !submittedRef.current) {
      void handleSubmitTrial(session);
    }
  }, [session, result, secondsLeft, handleSubmitTrial]);

  const launchTimedQuiz = async (tier: 'new' | 'skilled' | 'master') => {
    setStarting(true);
    setError(null);
    setTimeAnnounce('');
    submittedRef.current = false;
    try {
      const data = await startAssessment(tier);
      setStudyMaterial(null);
      deadlineMsRef.current = Date.now() + data.time_limit_seconds * 1000;
      setSession(data);
      setCurrentIdx(0);
      setAnswers({});
      setShowHint(false);
      setResult(null);
      setSecondsLeft(data.time_limit_seconds);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not start skill assessment.');
    } finally {
      setStarting(false);
    }
  };

  const handleStart = async (tier: 'new' | 'skilled' | 'master') => {
    if (tier === 'new') {
      // Beginners learn Module 1's PDF study material FIRST before taking the quiz!
      setStarting(true);
      setError(null);
      try {
        const curr = await fetchCurriculum();
        const firstMod =
          curr.modules.find((m) => m.order_index === 1) ?? curr.modules[0];
        if (!firstMod) {
          throw new Error('No curriculum modules are loaded yet.');
        }
        const material = await fetchModuleStudyMaterial(firstMod.id);
        setStudyMaterial(material);
      } catch (err) {
        setError(err instanceof Error ? err.message : 'Could not load Module 1 study material.');
      } finally {
        setStarting(false);
      }
      return;
    }
    await launchTimedQuiz(tier);
  };

  // Keyboard 1-4 selection during active quiz (only on choice questions)
  useEffect(() => {
    if (!session || result) return;
    const q = session.questions[currentIdx];
    if (!q || q.choices.length === 0) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.ctrlKey || e.metaKey || e.altKey) return;
      if (
        e.target instanceof HTMLInputElement ||
        e.target instanceof HTMLTextAreaElement
      ) {
        return;
      }
      const idx = Number(e.key) - 1;
      if (idx >= 0 && idx < q.choices.length) {
        setAnswers((prev) => ({ ...prev, [q.id]: idx }));
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [session, result, currentIdx]);

  if (isLoading || starting) {
    return (
      <div className="bg-pixel-grid flex min-h-[80vh] items-center justify-center bg-[#0B101E]">
        <PixelHourglassLoader size={56} label="Preparing Curriculum & Trial..." />
      </div>
    );
  }

  // Stage A.5: Learn First Study Guide for "New" Learners
  if (studyMaterial && !session && !result) {
    return (
      <div className="bg-pixel-grid min-h-screen bg-[#0B101E] px-4 py-10 text-slate-100 sm:px-6">
        <div className="mx-auto max-w-4xl space-y-6">
          {error && (
            <div
              role="alert"
              className="rounded-2xl border-2 border-rose-500/50 bg-[#2C1418] px-4 py-3 text-sm font-bold text-rose-200"
            >
              {error}
            </div>
          )}

          <StudyMaterialReader
            material={studyMaterial}
            primaryActionLabel="I've Learned This — Start Quiz!"
            onPrimaryAction={() => void launchTimedQuiz('new')}
            secondaryActionLabel="Back to Skill Tiers"
            onSecondaryAction={() => setStudyMaterial(null)}
          />

          <MascotGuideCard stage={user?.mascot_stage ?? 1} title="Pip — Study Companion">
            Take your time reading through <strong>{studyMaterial.title}</strong>! Once you click{' '}
            <strong>I&apos;ve Learned This — Start Quiz!</strong>, every question will come
            strictly from this module&apos;s study PDF.
          </MascotGuideCard>
        </div>
      </div>
    );
  }

  // Stage C: Assessment Result & Proficiency Verdict
  if (result) {
    return (
      <div className="bg-pixel-grid min-h-screen bg-[#0B101E] px-4 py-12 text-slate-100 sm:px-6">
        <div className="mx-auto max-w-2xl">
          <motion.div
            initial={{ opacity: 0, y: 16 }}
            animate={{ opacity: 1, y: 0 }}
            className="rounded-3xl border-2 border-[#58CC02]/60 bg-[#131F24] p-6 shadow-2xl sm:p-8"
          >
            <div className="text-center">
              <div className="mx-auto mb-4 flex h-16 w-16 items-center justify-center rounded-2xl border-2 border-[#FF9600]/50 bg-[#FF9600]/15 text-[#FF9600]">
                <Trophy className="h-8 w-8" />
              </div>
              <span className="font-pixel text-[10px] uppercase tracking-widest text-[#58CC02]">
                {result.passed ? 'Skill Trial Complete' : 'Trial Recorded'}
              </span>
              <h1 className="font-silkscreen mt-2 text-2xl font-bold text-white sm:text-3xl">
                {result.proficiency_label}
              </h1>
              <p className="mt-2 text-xs font-bold text-slate-400">
                Self-selected: <span className="uppercase text-slate-200">{result.self_rating}</span>{' '}
                • Verified Placement:{' '}
                <span className="text-[#1CB0F6]">Level {result.recommended_level}</span>
              </p>
            </div>

            <div className="mt-6 grid grid-cols-3 gap-3">
              <div className="rounded-2xl border border-[#263640] bg-[#0B101E] p-4 text-center">
                <p className="font-pixel text-[9px] uppercase text-slate-400">Score</p>
                <p className="font-silkscreen mt-1 text-xl font-bold text-white">
                  {result.score}/{result.total_questions}
                </p>
              </div>
              <div className="rounded-2xl border border-[#263640] bg-[#0B101E] p-4 text-center">
                <p className="font-pixel text-[9px] uppercase text-slate-400">Accuracy</p>
                <p className="font-silkscreen mt-1 text-xl font-bold text-[#1CB0F6]">
                  {result.accuracy_pct}%
                </p>
              </div>
              <div className="rounded-2xl border border-[#263640] bg-[#0B101E] p-4 text-center">
                <p className="font-pixel text-[9px] uppercase text-slate-400">XP Earned</p>
                <p className="font-silkscreen mt-1 flex items-center justify-center gap-1 text-xl font-bold text-[#FF9600]">
                  <RetroCoinAnimation size={20} />+{result.xp_awarded}
                </p>
              </div>
            </div>

            <MascotGuideCard
              stage={result.user.mascot_stage}
              title="Pip's Proficiency Verdict"
              className="mt-6"
            >
              {result.mascot_message}
            </MascotGuideCard>

            {result.xp_cap_notice && (
              <p
                role="status"
                className="mt-4 rounded-2xl border border-amber-400/40 bg-amber-500/15 px-4 py-2.5 text-xs font-semibold leading-relaxed text-amber-100"
              >
                {result.xp_cap_notice}
              </p>
            )}

            <ActivityRewardPills
              streakUpdate={result.streak_update}
              questsUpdated={result.quests_updated}
              className="mt-4 justify-center"
            />

            {result.new_achievements.length > 0 && (
              <div className="mt-5 rounded-2xl border border-[#FF9600]/40 bg-[#FF9600]/10 p-4">
                <p className="font-silkscreen text-xs font-bold uppercase text-[#FF9600]">
                  Achievements &amp; Loot Unlocked
                </p>
                <div className="mt-2 flex flex-wrap gap-2">
                  {result.new_achievements.map((a) => (
                    <span
                      key={a.id}
                      className="inline-flex items-center gap-1.5 rounded-xl border border-[#FF9600]/40 bg-[#0B101E] px-3 py-1 text-xs font-bold text-white"
                    >
                      <Sparkles className="h-3.5 w-3.5 text-[#FF9600]" />
                      {a.title}
                    </span>
                  ))}
                  {result.passed && (
                    <span className="inline-flex items-center gap-1.5 rounded-xl border border-[#22C55E]/50 bg-[#0B101E] px-3 py-1 text-xs font-bold text-[#4ADE80]">
                      <ShieldCheck className="h-3.5 w-3.5" />
                      Wayfarer Scarf Unlocked
                    </span>
                  )}
                </div>
              </div>
            )}

            <div className="mt-7 flex flex-col gap-3 sm:flex-row">
              <button
                type="button"
                onClick={() => navigate('/dashboard')}
                className="btn-3d flex flex-1 items-center justify-center gap-2 rounded-2xl border-b-4 border-[#46A302] bg-[#58CC02] px-6 py-3.5 font-silkscreen text-sm font-bold uppercase text-[#0B101E] active:border-b-0"
              >
                Enter Quest Dashboard
                <ArrowRight className="h-4 w-4" />
              </button>
              <button
                type="button"
                onClick={() => {
                  setSession(null);
                  setResult(null);
                }}
                className="btn-3d rounded-2xl border-2 border-[#37464F] border-b-4 bg-[#202F36] px-5 py-3.5 text-xs font-extrabold uppercase text-slate-200 active:border-b-2"
              >
                Retake Trial
              </button>
            </div>
          </motion.div>
        </div>
      </div>
    );
  }

  // Stage B: Active Timed Skill Quiz ("Let's Take a Look at Your Skills!!")
  if (session) {
    const q = session.questions[currentIdx];
    const answeredCount = Object.values(answers).filter((v) =>
      typeof v === 'number' ? true : String(v).trim().length > 0
    ).length;
    const progressPct = Math.round(((currentIdx + 1) / session.questions.length) * 100);
    const lowTime = secondsLeft <= 30;
    const canSubmit = answeredCount >= session.min_answers_required || secondsLeft === 0;
    const usesChoices = q.choices.length > 0;

    return (
      <div className="bg-pixel-grid min-h-screen bg-[#0B101E] px-4 py-8 text-slate-100 sm:px-6">
        <span role="status" aria-live="polite" className="sr-only">
          {timeAnnounce}
        </span>
        <div className="mx-auto max-w-4xl">
          {/* Top Timer & Progress Bar */}
          <div className="mb-6 rounded-3xl border-2 border-[#263640] bg-[#131F24] p-5 shadow-xl">
            <div className="flex flex-wrap items-center justify-between gap-4">
              <div>
                <span className="font-pixel text-[9px] uppercase tracking-widest text-[#1CB0F6]">
                  Let&apos;s Take a Look at Your Skills!!
                </span>
                <p className="font-silkscreen mt-1 text-lg font-bold text-white">
                  Question {currentIdx + 1} of {session.questions.length}
                </p>
              </div>

              <div className="flex items-center gap-3">
                <div className="rounded-xl border border-[#263640] bg-[#0B101E] px-3 py-2 text-xs font-bold">
                  <span className="text-slate-400">Answered: </span>
                  <span className={canSubmit ? 'text-[#58CC02]' : 'text-[#FF9600]'}>
                    {answeredCount}/{session.min_answers_required} min
                  </span>
                </div>

                <div
                  className={`flex items-center gap-2 rounded-xl border-2 px-3.5 py-2 font-pixel text-xs ${
                    lowTime
                      ? 'animate-pulse border-rose-500 bg-rose-500/15 text-rose-300'
                      : 'border-[#334155] bg-[#0B101E] text-[#FF9600]'
                  }`}
                >
                  <Clock className="h-4 w-4" />
                  <span>{formatTimer(secondsLeft)}</span>
                </div>
              </div>
            </div>

            {/* Progress Bar + Question Dots */}
            <div className="mt-4 h-2.5 w-full overflow-hidden rounded-full bg-[#0B101E]">
              <div
                className="h-full rounded-full bg-gradient-to-r from-[#1CB0F6] to-[#58CC02] transition-all duration-300"
                style={{ width: `${progressPct}%` }}
              />
            </div>

            <div className="mt-3 flex flex-wrap gap-2">
              {session.questions.map((item, idx) => {
                const rawAns = answers[item.id];
                const isDone =
                  typeof rawAns === 'number'
                    ? true
                    : typeof rawAns === 'string' && rawAns.trim().length > 0;
                const isCurrent = idx === currentIdx;
                return (
                  <button
                    key={item.id}
                    type="button"
                    onClick={() => {
                      setCurrentIdx(idx);
                      setShowHint(false);
                    }}
                    className={`flex h-8 w-8 items-center justify-center rounded-lg border-2 font-silkscreen text-xs font-bold transition-colors ${
                      isCurrent
                        ? 'border-[#1CB0F6] bg-[#1CB0F6] text-[#0B101E]'
                        : isDone
                          ? 'border-[#58CC02]/60 bg-[#58CC02]/20 text-[#89E219]'
                          : 'border-[#263640] bg-[#0B101E] text-slate-400 hover:border-slate-500'
                    }`}
                  >
                    {idx + 1}
                  </button>
                );
              })}
            </div>
          </div>

          {error && (
            <div
              role="alert"
              className="mb-4 rounded-2xl border-2 border-rose-500/50 bg-[#2C1418] px-4 py-3 text-sm font-bold text-rose-200"
            >
              {error}
            </div>
          )}

          {/* Question Card + Mascot Guide */}
          <div className="grid gap-6 lg:grid-cols-12">
            <div className="rounded-3xl border-2 border-[#263640] bg-[#131F24] p-6 shadow-xl lg:col-span-8">
              <div className="mb-3 flex flex-wrap items-center gap-2">
                <span className="rounded-lg border border-[#1CB0F6]/40 bg-[#1CB0F6]/15 px-2.5 py-0.5 text-[11px] font-extrabold uppercase text-[#1CB0F6]">
                  {q.topic}
                </span>
                <span className="rounded-lg border border-purple-500/40 bg-purple-500/15 px-2.5 py-0.5 text-[11px] font-extrabold uppercase text-purple-200">
                  {formatQuestionTypeLabel(q.question_type)}
                </span>
                <span className="rounded-lg border border-slate-700 bg-[#0B101E] px-2.5 py-0.5 text-[11px] font-bold uppercase text-slate-300">
                  {q.difficulty}
                </span>
              </div>

              <h2 className="whitespace-pre-line text-lg font-extrabold text-white sm:text-xl">
                {q.prompt}
              </h2>

              {q.code_snippet && (
                <pre className="font-code mt-4 overflow-x-auto rounded-2xl border-2 border-[#1E293B] bg-[#090D16] p-4 text-sm text-emerald-300">
                  {q.code_snippet}
                </pre>
              )}

              {usesChoices ? (
                <div className="mt-5 space-y-3">
                  {q.choices.map((choice, idx) => {
                    const selected = answers[q.id] === idx;
                    return (
                      <button
                        key={`${idx}-${choice}`}
                        type="button"
                        onClick={() => setAnswers((prev) => ({ ...prev, [q.id]: idx }))}
                        className={`btn-3d flex w-full items-center gap-4 rounded-2xl border-2 border-b-4 px-4 py-3.5 text-left transition-colors active:border-b-2 ${
                          selected
                            ? 'border-[#1CB0F6] bg-[#1CB0F6]/15 text-white'
                            : 'border-[#37464F] bg-[#0B101E] text-slate-200 hover:border-slate-500'
                        }`}
                      >
                        <span
                          className={`flex h-8 w-8 shrink-0 items-center justify-center rounded-xl border-2 font-silkscreen text-xs font-bold ${
                            selected
                              ? 'border-[#1CB0F6] bg-[#1CB0F6] text-[#0B101E]'
                              : 'border-[#37464F] bg-[#131F24] text-slate-400'
                          }`}
                        >
                          {idx + 1}
                        </span>
                        <code className="font-code text-sm">{choice}</code>
                      </button>
                    );
                  })}
                </div>
              ) : (
                <div className="mt-5">
                  <label
                    htmlFor={`assessment-input-${q.id}`}
                    className="mb-2 block text-xs font-extrabold uppercase tracking-wider text-[#1CB0F6]"
                  >
                    {q.question_type === 'output_prediction'
                      ? 'Type Exact Predicted Output'
                      : 'Fill in the Blank Answer'}
                  </label>
                  {q.question_type === 'output_prediction' ? (
                    <textarea
                      id={`assessment-input-${q.id}`}
                      rows={3}
                      value={typeof answers[q.id] === 'string' ? String(answers[q.id]) : ''}
                      onChange={(e) =>
                        setAnswers((prev) => ({ ...prev, [q.id]: e.target.value }))
                      }
                      placeholder="Enter exact stdout (multiple lines supported)..."
                      className="font-code w-full rounded-2xl border-2 border-[#37464F] bg-[#0B101E] px-4 py-3 text-base text-white placeholder:text-slate-500 focus:border-[#1CB0F6] focus:outline-none"
                    />
                  ) : (
                    <input
                      id={`assessment-input-${q.id}`}
                      type="text"
                      value={typeof answers[q.id] === 'string' ? String(answers[q.id]) : ''}
                      onChange={(e) =>
                        setAnswers((prev) => ({ ...prev, [q.id]: e.target.value }))
                      }
                      placeholder="Enter the missing keyword/value..."
                      className="font-code w-full rounded-2xl border-2 border-[#37464F] bg-[#0B101E] px-4 py-3 text-base text-white placeholder:text-slate-500 focus:border-[#1CB0F6] focus:outline-none"
                    />
                  )}
                </div>
              )}

              {/* Navigation & Submit Bar */}
              <div className="mt-6 flex flex-wrap items-center justify-between gap-3 border-t border-[#263640] pt-5">
                <button
                  type="button"
                  disabled={currentIdx === 0}
                  onClick={() => {
                    setCurrentIdx((i) => Math.max(0, i - 1));
                    setShowHint(false);
                  }}
                  className="btn-3d inline-flex items-center gap-1.5 rounded-xl border-2 border-[#37464F] border-b-4 bg-[#202F36] px-4 py-2.5 text-xs font-extrabold uppercase text-slate-200 disabled:opacity-40"
                >
                  <ArrowLeft className="h-4 w-4" />
                  Previous
                </button>

                <div className="flex items-center gap-3">
                  {currentIdx < session.questions.length - 1 && (
                    <button
                      type="button"
                      onClick={() => {
                        setCurrentIdx((i) => Math.min(session.questions.length - 1, i + 1));
                        setShowHint(false);
                      }}
                      className="btn-3d inline-flex items-center gap-1.5 rounded-xl border-b-4 border-[#1899D6] bg-[#1CB0F6] px-5 py-2.5 text-xs font-black uppercase text-[#0B101E] active:border-b-0"
                    >
                      Next
                      <ArrowRight className="h-4 w-4" />
                    </button>
                  )}

                  <button
                    type="button"
                    disabled={!canSubmit || submitting}
                    onClick={() => void handleSubmitTrial(session)}
                    className="btn-3d inline-flex items-center gap-1.5 rounded-xl border-b-4 border-[#46A302] bg-[#58CC02] px-6 py-2.5 text-xs font-black uppercase text-[#0B101E] disabled:cursor-not-allowed disabled:border-[#263640] disabled:bg-[#202F36] disabled:text-slate-500 active:border-b-0"
                  >
                    <CheckCircle2 className="h-4 w-4" />
                    {submitting ? 'Evaluating...' : 'Submit Trial'}
                  </button>
                </div>
              </div>
            </div>

            {/* Right Mascot Guide Column */}
            <div className="space-y-4 lg:col-span-4">
              <MascotGuideCard stage={user?.mascot_stage ?? 1} title="Pip — Trial Guide">
                Answer at least <strong>{session.min_answers_required} questions</strong> before the
                timer hits zero. Your real accuracy decides which Python chapters unlock!
              </MascotGuideCard>

              <div className="rounded-2xl border-2 border-[#263640] bg-[#131F24] p-4">
                <button
                  type="button"
                  onClick={() => setShowHint((h) => !h)}
                  className="flex w-full items-center justify-between text-xs font-extrabold uppercase tracking-wider text-[#FF9600]"
                >
                  <span className="inline-flex items-center gap-1.5">
                    <Lightbulb className="h-4 w-4" />
                    {showHint ? 'Hide Mascot Hint' : 'Ask Pip for a Hint'}
                  </span>
                  <span>{showHint ? '−' : '+'}</span>
                </button>
                {showHint && (
                  <p className="mt-3 text-xs font-semibold leading-relaxed text-slate-300">
                    {q.hint}
                  </p>
                )}
              </div>
            </div>
          </div>
        </div>
      </div>
    );
  }

  // Stage A: Self-Selected Skill Level ("How Strong Are You?")
  return (
    <div className="bg-pixel-grid min-h-screen bg-[#0B101E] px-4 py-12 text-slate-100 sm:px-6">
      <div className="mx-auto max-w-4xl">
        <div className="relative mb-10 text-center">
          <FloatingCloudPair className="-top-4 h-28 opacity-75" />
          <span className="relative z-10 inline-flex items-center gap-2 rounded-full border border-[#1CB0F6]/40 bg-[#131F24] px-4 py-1 font-pixel text-[10px] uppercase tracking-widest text-[#1CB0F6]">
            Step 2 of 2 • Skill Calibration
          </span>
          <h1 className="font-silkscreen mt-3 text-3xl font-bold text-white sm:text-4xl">
            How Strong Are You in Python?
          </h1>
          <p className="mx-auto mt-2 max-w-xl text-sm font-semibold text-slate-300">
            Choose your starting tier to generate a 3-minute timed assessment (answer at least 5 of 7
            questions). Your actual score determines your true starting level!
          </p>
        </div>

        {error && (
          <div
            role="alert"
            className="mb-6 rounded-2xl border-2 border-rose-500/50 bg-[#2C1418] px-4 py-3 text-center text-sm font-bold text-rose-200"
          >
            {error}
          </div>
        )}

        <div className="grid gap-5 md:grid-cols-3">
          {SKILL_TIERS.map((tier) => {
            const Icon = tier.icon;
            const accent = isLight ? tier.lightColor : tier.color;
            return (
              <motion.button
                key={tier.id}
                type="button"
                whileHover={{ y: -5 }}
                whileTap={{ scale: 0.98 }}
                onClick={() => void handleStart(tier.id)}
                className="btn-3d group flex flex-col justify-between rounded-3xl border-2 border-[#263640] border-b-4 bg-[#131F24] p-6 text-left transition-colors hover:border-slate-400 active:border-b-2"
              >
                <div>
                  <div
                    className="mb-4 flex h-14 w-14 items-center justify-center rounded-2xl border-2 bg-[#0B101E]"
                    style={{ borderColor: `${accent}66`, color: accent }}
                  >
                    <Icon className="h-7 w-7" />
                  </div>
                  <h2 className="font-silkscreen text-2xl font-bold text-white">{tier.label}</h2>
                  <p className="mt-1 text-xs font-extrabold uppercase tracking-wider" style={{ color: accent }}>
                    {tier.subtitle}
                  </p>
                  <p className="mt-3 text-sm leading-relaxed text-slate-300">{tier.description}</p>
                </div>

                <div
                  className="mt-6 inline-flex items-center gap-1.5 font-silkscreen text-xs font-bold uppercase tracking-wider"
                  style={{ color: accent }}
                >
                  Start {tier.label} Trial
                  <ArrowRight className="h-4 w-4 transition-transform group-hover:translate-x-1" />
                </div>
              </motion.button>
            );
          })}
        </div>

        <MascotGuideCard
          stage={user?.mascot_stage ?? 1}
          title="Pip — Spiritual Guide"
          className="mt-8"
        >
          Don&apos;t worry about picking the &ldquo;perfect&rdquo; tier! I calibrate your actual
          quest path from how you perform in the trial—and you&apos;ll earn bonus XP and a Wayfarer
          Scarf for completing it.
        </MascotGuideCard>
      </div>
    </div>
  );
}
