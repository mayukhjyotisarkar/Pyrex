import {
  BookOpen,
  CheckCircle2,
  Lightbulb,
  Play,
  RefreshCw,
  Sparkles,
  Terminal,
  Trophy,
  X,
  XCircle,
} from 'lucide-react';
import { useCallback, useEffect, useId, useRef, useState } from 'react';
import { useAuth } from '../context/useAuth';
import { useMascot } from '../context/useMascot';
import {
  fetchModuleStudyMaterial,
  runPythonCode,
  startDynamicQuiz,
  submitDynamicQuiz,
} from '../services/api';
import type {
  DynamicAnswerPayload,
  DynamicQuizStartResponse,
  DynamicQuizSubmitResponse,
  ModuleItem,
  ModuleStudyMaterial,
} from '../types/pyrex';
import { attachDialogLightDismissFallback } from '../utils/dialogHelpers';
import { hasExploredModuleTheory, markModuleTheoryExplored } from '../utils/theoryProgress';
import { formatQuestionTypeLabel } from '../utils/questionLabels';
import { ActivityRewardPills } from './ActivityRewardPills';
import { PythonCodeEditor } from './PythonCodeEditor';
import { StudyMaterialReader } from './StudyMaterialReader';
import { playFeedbackTone } from '../utils/soundEffects';

interface DynamicChapterQuizModalProps {
  open: boolean;
  module: ModuleItem | null;
  onClose: () => void;
  onTheoryExplored?: (moduleId: number) => void;
}

export function DynamicChapterQuizModal({
  open,
  module,
  onClose,
  onTheoryExplored,
}: DynamicChapterQuizModalProps) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const onCloseRef = useRef(onClose);
  const titleId = useId();
  const { setLessonActive } = useMascot();

  useEffect(() => {
    onCloseRef.current = onClose;
  }, [onClose]);

  // Hide the floating corner mascot while the chapter quiz modal is open
  useEffect(() => {
    if (!open) return;
    setLessonActive(true);
    return () => setLessonActive(false);
  }, [open, setLessonActive]);

  // Keep dialog close event + light-dismiss fallback synced
  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;
    const cleanupFallback = attachDialogLightDismissFallback(dialog);
    const handleClose = () => {
      dialog.returnValue = '';
      onCloseRef.current();
    };
    dialog.addEventListener('close', handleClose);
    return () => {
      cleanupFallback();
      dialog.removeEventListener('close', handleClose);
    };
  }, []);

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;
    if (open && module && !dialog.open) {
      dialog.showModal();
    } else if ((!open || !module) && dialog.open) {
      dialog.close();
    }
  }, [open, module]);

  return (
    <dialog
      ref={dialogRef}
      {...({ closedby: 'any' } as Record<string, string>)}
      aria-labelledby={titleId}
      className="m-auto max-h-[92vh] w-[min(96vw,900px)] overflow-y-auto rounded-3xl border-2 border-[#334155] bg-[#0B101E] p-0 text-slate-100 shadow-2xl"
    >
      {open && module && (
        <DynamicChapterQuizModalInner
          key={module.id}
          module={module}
          titleId={titleId}
          onClose={() => dialogRef.current?.close()}
          onTheoryExplored={onTheoryExplored}
        />
      )}
    </dialog>
  );
}

function DynamicChapterQuizModalInner({
  module,
  titleId,
  onClose,
  onTheoryExplored,
}: {
  module: ModuleItem;
  titleId: string;
  onClose: () => void;
  onTheoryExplored?: (moduleId: number) => void;
}) {
  const { refreshUser, setUserProfile, triggerCourseComplete } = useAuth();
  const initialExplored = hasExploredModuleTheory(module.id);

  const [activeTab, setActiveTab] = useState<'theory' | 'quiz'>(() =>
    initialExplored ? 'quiz' : 'theory'
  );
  const [studyMaterial, setStudyMaterial] = useState<ModuleStudyMaterial | null>(null);
  const [loadingTheory, setLoadingTheory] = useState(true);

  const [session, setSession] = useState<DynamicQuizStartResponse | null>(null);
  const [loading, setLoading] = useState(initialExplored);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [choiceAnswers, setChoiceAnswers] = useState<Record<string, number>>({});
  const [textAnswers, setTextAnswers] = useState<Record<string, string>>({});
  const [codeAnswers, setCodeAnswers] = useState<Record<string, string>>({});
  const [openHints, setOpenHints] = useState<Record<string, boolean>>({});
  const [sandboxOutputs, setSandboxOutputs] = useState<
    Record<string, { stdout: string; error: string | null; running: boolean }>
  >({});
  const [result, setResult] = useState<DynamicQuizSubmitResponse | null>(null);
  const quizReqIdRef = useRef(0);

  const loadQuiz = useCallback(async (modId: number) => {
    const reqId = ++quizReqIdRef.current;
    setLoading(true);
    setError(null);
    setResult(null);
    setChoiceAnswers({});
    setTextAnswers({});
    setOpenHints({});
    setSandboxOutputs({});

    try {
      const res = await startDynamicQuiz({
        module_id: modId,
        difficulty: 'auto',
        count: 5,
      });
      if (quizReqIdRef.current !== reqId) return;
      setSession(res);
      const initialCode: Record<string, string> = {};
      for (const q of res.questions) {
        if (q.question_type === 'code' || q.question_type === 'debugging') {
          initialCode[q.id] = q.starter_code || '';
        }
      }
      setCodeAnswers(initialCode);
    } catch (err) {
      if (quizReqIdRef.current !== reqId) return;
      setError(err instanceof Error ? err.message : 'Unable to generate chapter quiz.');
    } finally {
      if (quizReqIdRef.current === reqId) {
        setLoading(false);
      }
    }
  }, []);

  // Fetch module theory & (if already explored) initial quiz on mount of keyed inner component
  useEffect(() => {
    let active = true;
    fetchModuleStudyMaterial(module.id)
      .then((mat) => {
        if (active) setStudyMaterial(mat);
      })
      .catch(() => {
        if (active) setStudyMaterial(null);
      })
      .finally(() => {
        if (active) setLoadingTheory(false);
      });

    if (initialExplored) {
      const reqId = ++quizReqIdRef.current;
      startDynamicQuiz({
        module_id: module.id,
        difficulty: 'auto',
        count: 5,
      })
        .then((res) => {
          if (!active || quizReqIdRef.current !== reqId) return;
          setSession(res);
          const initialCode: Record<string, string> = {};
          for (const q of res.questions) {
            if (q.question_type === 'code' || q.question_type === 'debugging') {
              initialCode[q.id] = q.starter_code || '';
            }
          }
          setCodeAnswers(initialCode);
        })
        .catch((err) => {
          if (!active || quizReqIdRef.current !== reqId) return;
          setError(err instanceof Error ? err.message : 'Unable to generate chapter quiz.');
        })
        .finally(() => {
          if (active && quizReqIdRef.current === reqId) {
            setLoading(false);
          }
        });
    }

    return () => {
      active = false;
    };
  }, [module.id, initialExplored]);

  const handleEnterQuizTab = () => {
    markModuleTheoryExplored(module.id);
    onTheoryExplored?.(module.id);
    setActiveTab('quiz');
    if (!session || session.module_id !== module.id) {
      void loadQuiz(module.id);
    }
  };

  const handleRunSnippet = async (questionId: string) => {
    const code = codeAnswers[questionId] || '';
    setSandboxOutputs((prev) => ({
      ...prev,
      [questionId]: { stdout: '', error: null, running: true },
    }));
    try {
      const res = await runPythonCode(code);
      setSandboxOutputs((prev) => ({
        ...prev,
        [questionId]: { stdout: res.stdout, error: res.error, running: false },
      }));
    } catch (err) {
      setSandboxOutputs((prev) => ({
        ...prev,
        [questionId]: {
          stdout: '',
          error: err instanceof Error ? err.message : 'Execution failed',
          running: false,
        },
      }));
    }
  };

  const handleSubmit = async () => {
    if (!session) return;
    setSubmitting(true);
    setError(null);

    const answers: DynamicAnswerPayload[] = session.questions.map((q) => ({
      question_id: q.id,
      selected_choice_index: choiceAnswers[q.id],
      text_answer: textAnswers[q.id],
      code: codeAnswers[q.id],
    }));

    try {
      const res = await submitDynamicQuiz(
        {
          session_id: session.session_id,
          answers,
        },
        `quiz-submit-${session.session_id}`
      );
      setResult(res);
      if (res.user) {
        setUserProfile(res.user);
      } else if (res.passed) {
        void refreshUser();
      }
      if (res.passed) {
        playFeedbackTone('success');
      } else {
        playFeedbackTone('error');
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to grade quiz.');
    } finally {
      setSubmitting(false);
    }
  };

  return (
      <div className="p-6 sm:p-8">
        {/* Header */}
        <div className="mb-5 flex flex-wrap items-start justify-between gap-4 border-b border-[#1E293B] pb-4">
          <div>
            <span className="inline-flex items-center gap-1.5 font-pixel text-[9px] uppercase tracking-widest text-[#1CB0F6]">
              <Sparkles className="h-3.5 w-3.5" />
              Module Theory &amp; Dynamic PDF Quiz
            </span>
            <h1 id={titleId} className="font-silkscreen mt-1 text-xl font-bold text-white sm:text-2xl">
              {module?.title ?? 'Chapter Quiz'}
            </h1>
            {session && activeTab === 'quiz' && (
              <p className="mt-1 text-xs font-bold text-slate-400">
                Questions &amp; hints strictly from this uploaded module PDF • Engine:{' '}
                {session.generation_source.includes('gemini') ? 'Gemini AI' : 'PDF Syllabus Engine'}
              </p>
            )}
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {/* Theory / Quiz Switcher */}
            <div className="flex rounded-xl border border-[#37464F] bg-[#131F24] p-1">
              <button
                type="button"
                onClick={() => setActiveTab('theory')}
                className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-extrabold uppercase transition-colors ${
                  activeTab === 'theory'
                    ? 'bg-[#58CC02] text-[#0B101E]'
                    : 'text-slate-300 hover:text-white'
                }`}
              >
                <BookOpen className="h-3.5 w-3.5" />
                Explore Theory
              </button>
              <button
                type="button"
                onClick={handleEnterQuizTab}
                className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-extrabold uppercase transition-colors ${
                  activeTab === 'quiz'
                    ? 'bg-[#1CB0F6] text-[#0B101E]'
                    : 'text-slate-300 hover:text-white'
                }`}
              >
                <Sparkles className="h-3.5 w-3.5" />
                Chapter Quiz
              </button>
            </div>

            <button
              type="button"
              onClick={onClose}
              aria-label="Close quiz modal"
              className="rounded-xl border border-slate-700 bg-[#131F24] p-2 text-slate-400 hover:text-white"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        </div>

        {/* Tab 1: Explore Module Theory First */}
        {activeTab === 'theory' ? (
          loadingTheory ? (
            <div className="flex min-h-[280px] items-center justify-center">
              <p className="text-sm font-bold text-slate-300">Loading Module Theory...</p>
            </div>
          ) : studyMaterial ? (
            <StudyMaterialReader
              material={studyMaterial}
              primaryActionLabel="I've Explored the Theory — Start Quiz!"
              onPrimaryAction={handleEnterQuizTab}
              secondaryActionLabel="Skip to Quiz"
              onSecondaryAction={handleEnterQuizTab}
              onExplored={onTheoryExplored}
            />
          ) : (
            <div className="rounded-2xl border border-[#263640] bg-[#131F24] p-6 text-center">
              <p className="text-sm font-bold text-slate-300">
                Study material could not be loaded for this module.
              </p>
              <button
                type="button"
                onClick={handleEnterQuizTab}
                className="btn-3d mt-4 rounded-xl border-b-4 border-[#1899D6] bg-[#1CB0F6] px-5 py-2.5 text-xs font-black uppercase text-[#0B101E]"
              >
                Continue to Chapter Quiz
              </button>
            </div>
          )
        ) : loading ? (
          <div className="flex min-h-[280px] items-center justify-center">
            <p className="text-sm font-bold text-slate-300">Loading Quiz...</p>
          </div>
        ) : error ? (
          <div className="rounded-2xl border-2 border-rose-500/40 bg-[#2C1418] p-6 text-center">
            <p className="text-sm font-bold text-rose-200">{error}</p>
          </div>
        ) : result && session ? (
          <div className="space-y-6">
            <div className="rounded-3xl border-2 border-[#58CC02]/60 bg-[#131F24] p-6 text-center">
              <Trophy className="mx-auto h-10 w-10 text-[#FACC15]" />
              <h2 className="font-silkscreen mt-2 text-2xl font-bold text-white">
                {result.correct_count}/{result.total_questions} Correct ({result.accuracy_pct}%)
              </h2>
              {result.xp_earned > 0 && (
                <p className="mt-2 inline-flex items-center gap-1 rounded-xl border border-[#FF9600]/40 bg-[#FF9600]/15 px-3 py-1 font-vt text-lg leading-none tracking-wide text-[#FF9600]">
                  +{result.xp_earned} XP Earned
                </p>
              )}
              {result.xp_cap_notice && (
                <p
                  role="status"
                  className="mx-auto mt-3 max-w-xl rounded-xl border border-amber-400/40 bg-amber-500/15 px-3.5 py-2 text-xs font-semibold leading-relaxed text-amber-100"
                >
                  {result.xp_cap_notice}
                </p>
              )}
              <ActivityRewardPills
                streakUpdate={result.streak_update}
                questsUpdated={result.quests_updated}
                className="mt-3 justify-center"
              />
            </div>

            <div className="rounded-2xl border-2 border-[#263640] bg-[#131F24] p-4 text-center">
              <p className="font-silkscreen text-xs font-bold uppercase tracking-wider text-[#38BDF8]">
                Syllabus Verdict
              </p>
              <p className="mt-1.5 text-sm font-semibold leading-relaxed text-slate-200">
                {result.mascot_feedback}
              </p>
            </div>

            <div className="space-y-3">
              {session.questions.map((q, idx) => {
                const g = result.results.find((r) => r.question_id === q.id);
                const ok = Boolean(g?.correct);
                return (
                  <div
                    key={q.id}
                    className={`rounded-2xl border-2 p-4 ${
                      ok
                        ? 'border-[#58CC02]/50 bg-[#142913]/60'
                        : 'border-rose-500/40 bg-[#2C1418]/60'
                    }`}
                  >
                    <div className="flex items-start gap-3">
                      {ok ? (
                        <CheckCircle2 className="mt-0.5 h-5 w-5 shrink-0 text-[#58CC02]" />
                      ) : (
                        <XCircle className="mt-0.5 h-5 w-5 shrink-0 text-rose-400" />
                      )}
                      <div className="min-w-0 flex-1">
                        <p className="text-xs font-extrabold uppercase text-slate-400">
                          Q{idx + 1} • {formatQuestionTypeLabel(q.question_type)}
                        </p>
                        <p className="mt-1 text-sm font-bold text-white">{q.prompt}</p>
                        <p className="mt-1.5 text-xs font-semibold text-slate-200">
                          {g?.feedback}
                        </p>
                        {g?.explanation && (
                          <p className="mt-1 text-xs text-slate-300">{g.explanation}</p>
                        )}
                      </div>
                    </div>
                  </div>
                );
              })}
            </div>

            <div className="flex flex-wrap justify-end gap-3">
              <button
                type="button"
                onClick={() => setActiveTab('theory')}
                className="btn-3d inline-flex items-center gap-1.5 rounded-xl border-2 border-[#37464F] border-b-4 bg-[#202F36] px-4 py-2.5 text-xs font-extrabold uppercase text-[#58CC02]"
              >
                <BookOpen className="h-3.5 w-3.5" />
                Review Theory
              </button>
              {module && (
                <button
                  type="button"
                  onClick={() => void loadQuiz(module.id)}
                  className="btn-3d inline-flex items-center gap-1.5 rounded-xl border-2 border-[#37464F] border-b-4 bg-[#202F36] px-4 py-2.5 text-xs font-extrabold uppercase text-[#1CB0F6]"
                >
                  <RefreshCw className="h-3.5 w-3.5" />
                  New Non-Repeating Quiz
                </button>
              )}
              <button
                type="button"
                onClick={() => {
                  const passed = result.passed;
                  onClose();
                  if (passed) {
                    triggerCourseComplete(module.title);
                  }
                }}
                className="btn-3d rounded-xl border-b-4 border-[#46A302] bg-[#58CC02] px-5 py-2.5 text-xs font-black uppercase text-[#0B101E]"
              >
                Done
              </button>
            </div>
          </div>
        ) : session ? (
          <div className="space-y-5">
            {session.questions.map((q, qIdx) => {
              const usesChoices =
                q.question_type === 'mcq' ||
                (q.question_type === 'output_prediction' && q.choices.length > 0);
              const usesText =
                q.question_type === 'fill_blank' ||
                (q.question_type === 'output_prediction' && q.choices.length === 0);
              const usesCode = q.question_type === 'code' || q.question_type === 'debugging';
              const sb = sandboxOutputs[q.id];
              const hintVisible = Boolean(openHints[q.id]);

              return (
                <div
                  key={q.id}
                  className="rounded-2xl border-2 border-[#263640] bg-[#131F24] p-5"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2 text-xs font-extrabold">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="text-slate-400">Q{qIdx + 1}</span>
                      <span className="rounded-md bg-[#1CB0F6]/15 px-2 py-0.5 uppercase text-[#1CB0F6]">
                        {formatQuestionTypeLabel(q.question_type)}
                      </span>
                    </div>
                    <span className="text-slate-400">{q.topic}</span>
                  </div>

                  <p className="mt-2 whitespace-pre-line font-bold text-white">{q.prompt}</p>

                  {q.code_snippet && (
                    <pre className="font-code mt-3 overflow-x-auto rounded-xl border border-[#1E293B] bg-[#090D16] p-3 text-xs text-emerald-300">
                      {q.code_snippet}
                    </pre>
                  )}

                  {usesChoices && (
                    <div className="mt-3 grid gap-2 sm:grid-cols-2">
                      {q.choices.map((ch, cIdx) => {
                        const selected = choiceAnswers[q.id] === cIdx;
                        return (
                          <button
                            key={`${cIdx}-${ch}`}
                            type="button"
                            onClick={() =>
                              setChoiceAnswers((prev) => ({ ...prev, [q.id]: cIdx }))
                            }
                            className={`rounded-xl border-2 px-3.5 py-2.5 text-left font-code text-xs font-bold transition-colors ${
                              selected
                                ? 'border-[#1CB0F6] bg-[#1CB0F6]/20 text-white'
                                : 'border-[#263640] bg-[#0B101E] text-slate-300 hover:border-slate-500'
                            }`}
                          >
                            {ch}
                          </button>
                        );
                      })}
                    </div>
                  )}

                  {usesText && (
                    <textarea
                      rows={3}
                      value={textAnswers[q.id] ?? ''}
                      onChange={(e) =>
                        setTextAnswers((prev) => ({ ...prev, [q.id]: e.target.value }))
                      }
                      placeholder={
                        q.question_type === 'output_prediction'
                          ? 'Type exact printed output...'
                          : 'Fill in the blank...'
                      }
                      className="font-code mt-3 w-full resize-y rounded-xl border-2 border-[#37464F] bg-[#0B101E] px-3.5 py-2.5 text-sm text-white placeholder:text-slate-500 focus:border-[#1CB0F6] focus:outline-none"
                    />
                  )}

                  {usesCode && (
                    <div
                      data-surface="dark-code"
                      className="mt-3 overflow-hidden rounded-xl border border-[#334155] bg-[#0B101E]"
                    >
                      <div className="flex items-center justify-between border-b border-[#1E293B] bg-[#0F172A] px-3 py-1.5">
                        <span className="font-code text-[11px] text-slate-400">
                          {q.question_type === 'debugging' ? 'fix_bug.py' : 'solution.py'}
                        </span>
                        <button
                          type="button"
                          disabled={sb?.running}
                          onClick={() => void handleRunSnippet(q.id)}
                          className="inline-flex items-center gap-1 rounded-lg bg-[#1CB0F6] px-2.5 py-1 text-[11px] font-black uppercase text-[#0B101E]"
                        >
                          <Play className="h-3 w-3 fill-current" />
                          {sb?.running ? 'Running...' : 'Run'}
                        </button>
                      </div>
                      <PythonCodeEditor
                        ariaLabel={`Python code editor for question ${qIdx + 1}`}
                        value={codeAnswers[q.id] ?? ''}
                        onChange={(next) =>
                          setCodeAnswers((prev) => ({ ...prev, [q.id]: next }))
                        }
                        onRun={() => void handleRunSnippet(q.id)}
                        compact
                        minHeight="140px"
                        maxHeight="280px"
                      />
                      {sb && (sb.stdout || sb.error) && (
                        <div className="border-t border-[#1E293B] bg-[#090D16] px-3 py-2">
                          <p className="mb-1 flex items-center gap-1 text-[10px] font-bold uppercase text-slate-400">
                            <Terminal className="h-3 w-3 text-[#FF9600]" />
                            Output
                          </p>
                          <pre
                            className={`font-code whitespace-pre-wrap text-xs ${
                              sb.error ? 'text-rose-400' : 'text-slate-100'
                            }`}
                          >
                            {sb.error || sb.stdout}
                          </pre>
                        </div>
                      )}
                    </div>
                  )}

                  {/* PDF-Sourced Hint Toggle */}
                  {q.hint && (
                    <div className="mt-3 border-t border-[#263640] pt-3">
                      <button
                        type="button"
                        onClick={() =>
                          setOpenHints((prev) => ({ ...prev, [q.id]: !prev[q.id] }))
                        }
                        className="inline-flex items-center gap-1.5 text-xs font-extrabold uppercase tracking-wider text-[#FF9600] hover:underline"
                      >
                        <Lightbulb className="h-3.5 w-3.5" />
                        {hintVisible ? 'HIDE HINT' : 'SHOW HINT'}
                      </button>
                      {hintVisible && (
                        <p className="mt-2 rounded-xl border border-[#FF9600]/30 bg-[#0B101E] px-3.5 py-2.5 text-xs font-semibold leading-relaxed text-amber-100">
                          {q.hint}
                        </p>
                      )}
                    </div>
                  )}
                </div>
              );
            })}

            <div className="flex items-center justify-end gap-3 pt-2">
              {(() => {
                const answeredCount = session.questions.filter((q) => {
                  if (choiceAnswers[q.id] !== undefined) return true;
                  if ((textAnswers[q.id] ?? '').trim().length > 0) return true;
                  const c = (codeAnswers[q.id] ?? '').trim();
                  return c.length > 0 && c !== (q.starter_code ?? '').trim();
                }).length;
                return (
                  <button
                    type="button"
                    disabled={submitting || answeredCount === 0}
                    onClick={() => void handleSubmit()}
                    title={answeredCount === 0 ? 'Answer at least one question before submitting' : undefined}
                    className="btn-3d inline-flex items-center gap-2 rounded-2xl border-b-4 border-[#46A302] bg-[#58CC02] px-6 py-3 font-silkscreen text-xs font-bold uppercase text-[#0B101E] disabled:cursor-not-allowed disabled:border-[#263640] disabled:bg-[#202F36] disabled:text-slate-500 active:border-b-0"
                  >
                    <CheckCircle2 className="h-4 w-4" />
                    {submitting ? 'Grading Quiz...' : 'Submit Dynamic Quiz'}
                  </button>
                );
              })()}
            </div>
          </div>
        ) : null}
      </div>
  );
}
