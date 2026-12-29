import {
  CheckCircle2,
  Clock,
  Gift,
  Lightbulb,
  Play,
  Sparkles,
  Swords,
  Terminal,
  Trophy,
  Users,
  X,
} from 'lucide-react';
import { useCallback, useEffect, useId, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { formatQuestionTypeLabel } from '../utils/questionLabels';
import { ActivityRewardPills } from '../components/ActivityRewardPills';
import { PixelHourglassLoader, RetroCoinAnimation } from '../components/LottieWidgets';
import { MascotGuideCard } from '../components/MascotStages';
import { FloatingCloudPair } from '../components/PixelCloudDecor';
import { PythonCodeEditor } from '../components/PythonCodeEditor';
import { useAuth } from '../context/useAuth';
import { useMascot } from '../context/useMascot';
import {
  fetchEventDetail,
  fetchEvents,
  runPythonCode,
  startEventSession,
  submitEventEntry,
} from '../services/api';
import type { EventDetail, EventSubmitResponse, EventSummary } from '../types/pyrex';

function formatClock(sec: number): string {
  const s = Math.max(0, sec);
  return `${Math.floor(s / 60)}:${(s % 60).toString().padStart(2, '0')}`;
}

export function EventsPage() {
  const { isAuthenticated, user, setUserProfile } = useAuth();
  const { triggerCelebrate } = useMascot();

  const [events, setEvents] = useState<EventSummary[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  // Active Event Arena Dialog State
  const dialogRef = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  const [activeEvent, setActiveEvent] = useState<EventDetail | null>(null);
  const [loadingDetail, setLoadingDetail] = useState(false);
  const [competing, setCompeting] = useState(false);
  const [answers, setAnswers] = useState<Record<string, number | string>>({});
  const [openHints, setOpenHints] = useState<Record<string, boolean>>({});
  const [sandboxOutputs, setSandboxOutputs] = useState<
    Record<string, { stdout: string; error: string | null; running: boolean }>
  >({});
  const [secondsLeft, setSecondsLeft] = useState(0);
  const [timeAnnounce, setTimeAnnounce] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [submitResult, setSubmitResult] = useState<EventSubmitResponse | null>(null);
  const [arenaError, setArenaError] = useState<string | null>(null);

  const answersRef = useRef(answers);
  const startTimeRef = useRef<number>(0);
  const deadlineMsRef = useRef<number>(0);
  const openReqIdRef = useRef(0);
  const submittedRef = useRef(false);

  useEffect(() => {
    answersRef.current = answers;
  }, [answers]);

  // Sync native <dialog> close (Escape key or button) so background countdown never auto-submits silently
  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;
    const handleClose = () => {
      dialog.returnValue = '';
      openReqIdRef.current += 1;
      setCompeting(false);
      setTimeAnnounce('');
    };
    dialog.addEventListener('close', handleClose);
    return () => dialog.removeEventListener('close', handleClose);
  }, []);

  const reloadEvents = useCallback(async () => {
    try {
      const list = await fetchEvents();
      setEvents(list);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to load events.');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    let active = true;
    fetchEvents()
      .then((list) => {
        if (!active) return;
        setEvents(list);
        setError(null);
      })
      .catch((err) => {
        if (!active) return;
        setError(err instanceof Error ? err.message : 'Unable to load competitive events.');
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [isAuthenticated]);

  const openEventArena = async (eventId: number) => {
    const reqId = ++openReqIdRef.current;
    setLoadingDetail(true);
    setCompeting(false);
    setAnswers({});
    setOpenHints({});
    setSubmitResult(null);
    setArenaError(null);
    setTimeAnnounce('');
    submittedRef.current = false;
    if (dialogRef.current && !dialogRef.current.open) {
      dialogRef.current.showModal();
    }

    try {
      // Read-only briefing & leaderboard (does not generate a timed session until Start is clicked)
      const detail = await fetchEventDetail(eventId);
      if (openReqIdRef.current !== reqId) return;
      setActiveEvent(detail);
      setSecondsLeft(detail.time_limit_seconds);
    } catch (err) {
      if (openReqIdRef.current !== reqId) return;
      setArenaError(err instanceof Error ? err.message : 'Could not load event.');
    } finally {
      if (openReqIdRef.current === reqId) {
        setLoadingDetail(false);
      }
    }
  };

  const closeArena = () => {
    setCompeting(false);
    dialogRef.current?.close();
  };

  const handleFinishEvent = useCallback(
    async (ev: EventDetail) => {
      if (submittedRef.current || ev.session_id == null) return;
      submittedRef.current = true;
      setSubmitting(true);
      setArenaError(null);

      const elapsed = Math.max(
        1,
        Math.round((Date.now() - startTimeRef.current) / 1000)
      );
      try {
        const res = await submitEventEntry(
          ev.id,
          {
            session_id: ev.session_id,
            answers: answersRef.current,
            time_taken_seconds: Math.min(elapsed, ev.time_limit_seconds),
          },
          `event-submit-${ev.id}-${ev.session_id}`
        );
        setSubmitResult(res);
        setCompeting(false);
        setUserProfile(res.user);
        setActiveEvent((prev) => (prev ? { ...prev, leaderboard: res.leaderboard } : prev));
        triggerCelebrate();
        void reloadEvents();
      } catch (err) {
        submittedRef.current = false;
        setArenaError(err instanceof Error ? err.message : 'Failed to submit competition entry.');
      } finally {
        setSubmitting(false);
      }
    },
    [reloadEvents, setUserProfile, triggerCelebrate]
  );

  // Wall-clock deadline countdown so background tab throttling never drifts behind server UTC timer
  useEffect(() => {
    if (!competing || !activeEvent || submitResult) return;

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
  }, [competing, activeEvent, submitResult]);

  // Auto-submit cleanly from an effect (never inside a setState updater) when deadline expires
  useEffect(() => {
    if (competing && activeEvent && !submitResult && secondsLeft === 0 && !submittedRef.current) {
      void handleFinishEvent(activeEvent);
    }
  }, [competing, activeEvent, submitResult, secondsLeft, handleFinishEvent]);

  const handleBeginCompetition = async () => {
    if (!activeEvent) return;
    setLoadingDetail(true);
    setArenaError(null);
    let targetEvent: EventDetail;
    try {
      targetEvent = await startEventSession(activeEvent.id);
      setActiveEvent(targetEvent);
    } catch (err) {
      setArenaError(err instanceof Error ? err.message : 'Could not start event challenge.');
      setLoadingDetail(false);
      return;
    } finally {
      setLoadingDetail(false);
    }

    const initAnswers: Record<string, number | string> = {};
    for (const q of targetEvent.questions) {
      if ((q.question_type === 'code' || q.question_type === 'debugging') && q.starter_code) {
        initAnswers[q.id] = q.starter_code;
      }
    }
    setAnswers(initAnswers);
    setOpenHints({});
    setSandboxOutputs({});
    setSubmitResult(null);
    setArenaError(null);
    setTimeAnnounce('');
    submittedRef.current = false;
    const nowMs = Date.now();
    startTimeRef.current = nowMs;
    deadlineMsRef.current = nowMs + targetEvent.time_limit_seconds * 1000;
    setSecondsLeft(targetEvent.time_limit_seconds);
    setCompeting(true);
  };

  const handleRunArenaCode = async (qId: string) => {
    const code = typeof answers[qId] === 'string' ? String(answers[qId]) : '';
    setSandboxOutputs((prev) => ({
      ...prev,
      [qId]: { stdout: '', error: null, running: true },
    }));
    try {
      const res = await runPythonCode(code);
      setSandboxOutputs((prev) => ({
        ...prev,
        [qId]: { stdout: res.stdout, error: res.error, running: false },
      }));
    } catch (err) {
      setSandboxOutputs((prev) => ({
        ...prev,
        [qId]: {
          stdout: '',
          error: err instanceof Error ? err.message : 'Sandbox error',
          running: false,
        },
      }));
    }
  };

  return (
    <div className="bg-pixel-grid min-h-screen bg-[#0B101E] pb-20 pt-8 text-slate-100">
      <div className="mx-auto max-w-6xl px-4 sm:px-6">
        {/* Events Header */}
        <div className="relative mb-8 overflow-hidden rounded-3xl border-2 border-[#263640] bg-[#131F24] p-6 shadow-xl sm:p-8">
          <FloatingCloudPair className="h-24 opacity-50" />
          <div className="relative z-10 grid items-center gap-6 lg:grid-cols-12">
            <div className="lg:col-span-7">
              <span className="inline-flex items-center gap-1.5 font-pixel text-[10px] uppercase tracking-widest text-[#FF9600]">
                <Swords className="h-3.5 w-3.5" />
                Competitive Arena &amp; Rewards
              </span>
              <h1 className="font-silkscreen mt-2 text-3xl font-bold text-white">
                Events &amp; Coding Competitions
              </h1>
              <p className="mt-2 text-sm font-semibold leading-relaxed text-slate-300">
                Compete against other Python adventurers by solving as many challenges as possible
                before the clock runs out. Earn bonus XP, achievements, outfits, and rare gadgets to
                style your character!
              </p>
            </div>
            <div className="grid grid-cols-2 gap-3 lg:col-span-5">
              <div className="rounded-2xl border border-[#263640] bg-[#0B101E] p-4">
                <Gift className="h-5 w-5 text-[#A855F7]" />
                <p className="font-silkscreen mt-2 text-xs font-bold text-white">
                  Clothes &amp; Gadgets
                </p>
                <p className="mt-1 text-xs text-slate-400">
                  Score 50%+ in any event to unlock its exclusive cosmetic gear!
                </p>
              </div>
              <div className="rounded-2xl border border-[#263640] bg-[#0B101E] p-4">
                <Trophy className="h-5 w-5 text-[#FF9600]" />
                <p className="font-silkscreen mt-2 text-xs font-bold text-white">Live Rankings</p>
                <p className="mt-1 text-xs text-slate-400">
                  Ranked by highest score first, with fastest solve time breaking ties.
                </p>
              </div>
            </div>
          </div>
        </div>

        {loading ? (
          <div className="flex min-h-[300px] items-center justify-center rounded-3xl border-2 border-[#1E293B] bg-[#131F24]/70">
            <PixelHourglassLoader size={54} label="Opening Event Arenas..." />
          </div>
        ) : error ? (
          <div className="rounded-3xl border-2 border-rose-500/40 bg-[#131F24] p-8 text-center">
            <p className="font-silkscreen text-lg text-white">Could Not Load Events</p>
            <p className="mt-2 text-sm text-slate-300">{error}</p>
          </div>
        ) : (
          <div className="grid gap-6 md:grid-cols-2">
            {events.map((ev) => (
              <article
                key={ev.id}
                className="flex flex-col justify-between rounded-3xl border-2 border-b-4 bg-[#131F24] p-6 shadow-xl"
                style={{ borderColor: `${ev.theme_color}80` }}
              >
                <div>
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span
                      className="rounded-lg px-2.5 py-0.5 font-pixel text-[9px] uppercase"
                      style={{
                        backgroundColor:
                          ev.theme_color.toLowerCase() === '#6366f1'
                            ? '#4F46E5'
                            : ev.theme_color.toLowerCase() === '#a855f7'
                              ? '#7E22CE'
                              : ev.theme_color,
                        color:
                          ev.theme_color.toLowerCase() === '#6366f1' ||
                          ev.theme_color.toLowerCase() === '#a855f7'
                            ? '#FFFFFF'
                            : '#0B101E',
                      }}
                    >
                      {ev.category}
                    </span>
                    <span className="inline-flex items-center gap-1 rounded-lg border border-emerald-500/40 bg-emerald-500/15 px-2.5 py-0.5 text-[11px] font-black uppercase text-emerald-300">
                      ● {ev.status}
                    </span>
                  </div>

                  <h2 className="font-silkscreen mt-3 text-xl font-bold text-white">{ev.title}</h2>
                  <p className="mt-2 text-sm leading-relaxed text-slate-300">{ev.description}</p>

                  {/* Event Metadata */}
                  <div className="mt-4 flex flex-wrap gap-2.5 text-xs font-bold">
                    <span className="inline-flex items-center gap-1 rounded-xl border border-[#263640] bg-[#0B101E] px-3 py-1.5 text-slate-200">
                      <Clock className="h-3.5 w-3.5 text-[#1CB0F6]" />
                      {formatClock(ev.time_limit_seconds)} • {ev.question_count} Qs
                    </span>
                    <span className="inline-flex items-center gap-1 rounded-xl border border-[#263640] bg-[#0B101E] px-3 py-1.5 text-[#FF9600]">
                      <RetroCoinAnimation size={16} />+{ev.xp_reward} XP
                    </span>
                    <span className="inline-flex items-center gap-1 rounded-xl border border-[#263640] bg-[#0B101E] px-3 py-1.5 text-slate-300">
                      <Users className="h-3.5 w-3.5 text-slate-400" />
                      {ev.participant_count} Competitors
                    </span>
                  </div>

                  {/* Cosmetic Loot Box */}
                  {ev.reward_cosmetic && (
                    <div className="mt-4 flex items-center justify-between gap-3 rounded-2xl border border-[#263640] bg-[#0B101E] px-4 py-3">
                      <div className="flex items-center gap-2.5">
                        <Gift className="h-5 w-5 shrink-0" style={{ color: ev.reward_cosmetic.color }} />
                        <div>
                          <p className="text-xs font-extrabold text-white">
                            Reward: {ev.reward_cosmetic.name}
                          </p>
                          <p className="text-[11px] text-slate-400">
                            {ev.reward_cosmetic.rarity} {ev.reward_cosmetic.slot}
                          </p>
                        </div>
                      </div>
                      {ev.reward_cosmetic.unlocked && (
                        <span className="rounded-lg bg-[#58CC02]/20 px-2 py-0.5 text-[10px] font-black uppercase text-[#89E219]">
                          Owned
                        </span>
                      )}
                    </div>
                  )}
                </div>

                <div className="mt-6 flex items-center justify-between gap-3 border-t border-[#263640] pt-4">
                  <div className="text-xs font-bold text-slate-400">
                    {ev.user_best_score !== null ? (
                      <span className="text-[#58CC02]">
                        Your Best: {ev.user_best_score} pts (Rank #{ev.user_rank})
                      </span>
                    ) : (
                      <span>Difficulty: {ev.difficulty}</span>
                    )}
                  </div>

                  <button
                    type="button"
                    onClick={() => void openEventArena(ev.id)}
                    className="btn-3d inline-flex items-center gap-2 rounded-2xl border-b-4 border-[#CC7700] bg-[#FF9600] px-5 py-2.5 font-silkscreen text-xs font-bold uppercase text-[#0B101E] hover:brightness-105 active:border-b-0"
                  >
                    <Play className="h-3.5 w-3.5 fill-current" />
                    Enter Arena
                  </button>
                </div>
              </article>
            ))}
          </div>
        )}
      </div>

      {/* Native <dialog> Timed Competition Arena */}
      <dialog
        ref={dialogRef}
        aria-labelledby={titleId}
        className="m-auto max-h-[92vh] w-[min(96vw,860px)] overflow-y-auto rounded-3xl border-2 border-[#334155] bg-[#0B101E] p-0 text-slate-100 shadow-2xl"
      >
        <div className="p-6 sm:p-8">
          <div className="mb-5 flex items-start justify-between gap-4 border-b border-[#1E293B] pb-4">
            <div>
              <span className="font-pixel text-[9px] uppercase tracking-widest text-[#FF9600]">
                {activeEvent?.category ?? 'Pyrex Arena'}
              </span>
              <h1 id={titleId} className="font-silkscreen mt-1 text-xl font-bold text-white sm:text-2xl">
                {activeEvent?.title ?? 'Loading Arena...'}
              </h1>
            </div>
            <button
              type="button"
              onClick={closeArena}
              aria-label="Close arena dialog"
              className="rounded-xl border border-slate-700 bg-[#131F24] p-2 text-slate-400 hover:text-white"
            >
              <X className="h-4 w-4" />
            </button>
          </div>

          {loadingDetail || !activeEvent ? (
            <div className="flex min-h-[240px] items-center justify-center">
              <PixelHourglassLoader size={48} label="Preparing Arena Questions..." />
            </div>
          ) : (
            <div className="space-y-6">
              {arenaError && (
                <div
                  role="alert"
                  className="rounded-2xl border-2 border-rose-500/50 bg-[#2C1418] px-4 py-3 text-sm font-bold text-rose-200"
                >
                  {arenaError}
                </div>
              )}

              {/* Results View */}
              {submitResult ? (
                <div className="space-y-5">
                  <div className="rounded-3xl border-2 border-[#58CC02]/60 bg-[#131F24] p-6 text-center">
                    <Trophy className="mx-auto h-10 w-10 text-[#FACC15]" />
                    <h2 className="font-silkscreen mt-2 text-2xl font-bold text-white">
                      Rank #{submitResult.rank} • {submitResult.score} Points
                    </h2>
                    <p className="mt-1 text-sm font-bold text-slate-300">
                      {submitResult.correct_count}/{submitResult.total_questions} solved in{' '}
                      {submitResult.time_taken_seconds}s
                    </p>

                    <div className="mt-4 flex flex-wrap justify-center gap-2.5">
                      {submitResult.xp_awarded > 0 && (
                        <span className="inline-flex items-center gap-1 rounded-xl border border-[#FF9600]/40 bg-[#FF9600]/15 px-3 py-1.5 font-silkscreen text-xs font-bold text-[#FF9600]">
                          <RetroCoinAnimation size={16} />+{submitResult.xp_awarded} XP
                        </span>
                      )}
                      {submitResult.unlocked_cosmetic && (
                        <Link
                          to="/evolution"
                          onClick={closeArena}
                          className="inline-flex items-center gap-1.5 rounded-xl border border-[#A855F7]/50 bg-[#A855F7]/20 px-3 py-1.5 text-xs font-black text-purple-200 hover:brightness-110"
                        >
                          <Sparkles className="h-3.5 w-3.5" />
                          Unlocked {submitResult.unlocked_cosmetic.name} — Equip Now →
                        </Link>
                      )}
                    </div>
                    {submitResult.xp_cap_notice && (
                      <p
                        role="status"
                        className="mx-auto mt-3 max-w-xl rounded-xl border border-amber-400/40 bg-amber-500/15 px-3.5 py-2 text-xs font-semibold leading-relaxed text-amber-100"
                      >
                        {submitResult.xp_cap_notice}
                      </p>
                    )}
                    <ActivityRewardPills
                      streakUpdate={submitResult.streak_update}
                      questsUpdated={submitResult.quests_updated}
                      className="mt-3 justify-center"
                    />
                  </div>

                  <MascotGuideCard stage={submitResult.user.mascot_stage} title="Pip — Arena Judge">
                    {submitResult.mascot_feedback}
                  </MascotGuideCard>

                  <div className="flex justify-end gap-3">
                    <button
                      type="button"
                      onClick={() => void handleBeginCompetition()}
                      className="btn-3d rounded-xl border-2 border-[#37464F] border-b-4 bg-[#202F36] px-4 py-2.5 text-xs font-extrabold uppercase text-slate-200"
                    >
                      Try Again (Fresh Questions)
                    </button>
                    <button
                      type="button"
                      onClick={closeArena}
                      className="btn-3d rounded-xl border-b-4 border-[#46A302] bg-[#58CC02] px-5 py-2.5 text-xs font-black uppercase text-[#0B101E]"
                    >
                      Done
                    </button>
                  </div>
                </div>
              ) : competing ? (
                /* Live Timed Quiz View */
                <div className="space-y-5">
                  <span role="status" aria-live="polite" className="sr-only">
                    {timeAnnounce}
                  </span>
                  <div className="sticky top-0 z-10 flex items-center justify-between rounded-2xl border-2 border-[#334155] bg-[#131F24] px-4 py-3">
                    <span className="text-xs font-extrabold text-slate-300">
                      Answered{' '}
                      {
                        activeEvent.questions.filter((q) => {
                          const v = answers[q.id];
                          if (typeof v === 'number') return true;
                          if (typeof v !== 'string') return false;
                          const trimmed = v.trim();
                          if (!trimmed) return false;
                          if (
                            (q.question_type === 'code' || q.question_type === 'debugging') &&
                            q.starter_code &&
                            trimmed === q.starter_code.trim()
                          ) {
                            return false;
                          }
                          return true;
                        }).length
                      }{' '}
                      / {activeEvent.questions.length}
                    </span>
                    <span
                      className={`inline-flex items-center gap-1.5 font-pixel text-xs ${
                        secondsLeft <= 20 ? 'animate-pulse text-rose-400' : 'text-[#FF9600]'
                      }`}
                    >
                      <Clock className="h-4 w-4" />
                      {formatClock(secondsLeft)}
                    </span>
                  </div>

                  <div className="space-y-5">
                    {activeEvent.questions.map((q, qIdx) => {
                      const usesChoices =
                        q.question_type === 'mcq' ||
                        (q.question_type === 'output_prediction' && q.choices.length > 0);
                      const usesCode =
                        q.question_type === 'code' || q.question_type === 'debugging';
                      const sb = sandboxOutputs[q.id];

                      return (
                        <div
                          key={q.id}
                          className="rounded-2xl border-2 border-[#263640] bg-[#131F24] p-5"
                        >
                          <div className="flex flex-wrap items-center justify-between gap-2 text-xs font-extrabold text-slate-400">
                            <div className="flex flex-wrap items-center gap-2">
                              <span>Question {qIdx + 1}</span>
                              <span className="rounded bg-[#1CB0F6]/15 px-2 py-0.5 uppercase text-[#1CB0F6]">
                                {formatQuestionTypeLabel(q.question_type)}
                              </span>
                              <span className="rounded bg-[#0B101E] px-2 py-0.5 uppercase text-slate-300">
                                {q.difficulty}
                              </span>
                            </div>
                            <span className="text-[#FF9600]">+{q.points} pts</span>
                          </div>
                          <p className="mt-1.5 whitespace-pre-line font-bold text-white">
                            {q.prompt}
                          </p>
                          {q.code_snippet && (
                            <pre className="font-code mt-3 overflow-x-auto rounded-xl border border-[#1E293B] bg-[#090D16] p-3 text-xs text-emerald-300">
                              {q.code_snippet}
                            </pre>
                          )}

                          {usesChoices ? (
                            <div className="mt-3 grid gap-2 sm:grid-cols-2">
                              {q.choices.map((ch, cIdx) => {
                                const selected = answers[q.id] === cIdx;
                                return (
                                  <button
                                    key={`${cIdx}-${ch}`}
                                    type="button"
                                    onClick={() =>
                                      setAnswers((prev) => ({ ...prev, [q.id]: cIdx }))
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
                          ) : usesCode ? (
                            <div
                              data-surface="dark-code"
                              className="mt-3 overflow-hidden rounded-xl border border-[#334155] bg-[#0B101E]"
                            >
                              <div className="flex items-center justify-between border-b border-[#1E293B] bg-[#0F172A] px-3 py-1.5">
                                <span className="font-code text-[11px] text-slate-400">
                                  {q.question_type === 'debugging' ? 'debug.py' : 'arena.py'}
                                </span>
                                <button
                                  type="button"
                                  disabled={sb?.running}
                                  onClick={() => void handleRunArenaCode(q.id)}
                                  className="inline-flex items-center gap-1 rounded-lg bg-[#1CB0F6] px-2.5 py-1 text-[11px] font-black uppercase text-[#0B101E]"
                                >
                                  <Play className="h-3 w-3 fill-current" />
                                  {sb?.running ? 'Running...' : 'Run'}
                                </button>
                              </div>
                              <PythonCodeEditor
                                ariaLabel={`Arena Python editor for question ${qIdx + 1}`}
                                value={typeof answers[q.id] === 'string' ? String(answers[q.id]) : ''}
                                onChange={(next) =>
                                  setAnswers((prev) => ({ ...prev, [q.id]: next }))
                                }
                                onRun={() => void handleRunArenaCode(q.id)}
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
                          ) : q.question_type === 'output_prediction' ? (
                            <textarea
                              rows={3}
                              value={typeof answers[q.id] === 'string' ? String(answers[q.id]) : ''}
                              onChange={(e) =>
                                setAnswers((prev) => ({ ...prev, [q.id]: e.target.value }))
                              }
                              placeholder="Type exact console output (multiple lines supported)..."
                              className="font-code mt-3 w-full rounded-xl border-2 border-[#37464F] bg-[#0B101E] px-3.5 py-2.5 text-sm text-white placeholder:text-slate-500 focus:border-[#1CB0F6] focus:outline-none"
                            />
                          ) : (
                            <input
                              type="text"
                              value={typeof answers[q.id] === 'string' ? String(answers[q.id]) : ''}
                              onChange={(e) =>
                                setAnswers((prev) => ({ ...prev, [q.id]: e.target.value }))
                              }
                              placeholder="Fill in the blank..."
                              className="font-code mt-3 w-full rounded-xl border-2 border-[#37464F] bg-[#0B101E] px-3.5 py-2.5 text-sm text-white placeholder:text-slate-500 focus:border-[#1CB0F6] focus:outline-none"
                            />
                          )}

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
                                {openHints[q.id]
                                  ? 'Hide Module PDF Hint'
                                  : 'Show Hint (from Module PDF)'}
                              </button>
                              {openHints[q.id] && (
                                <p className="mt-2 rounded-xl border border-[#FF9600]/30 bg-[#0B101E] px-3.5 py-2.5 text-xs font-semibold leading-relaxed text-amber-100">
                                  {q.hint}
                                </p>
                              )}
                            </div>
                          )}
                        </div>
                      );
                    })}
                  </div>

                  <div className="flex flex-wrap justify-end gap-3 pt-2">
                    {secondsLeft === 0 && arenaError && (
                      <button
                        type="button"
                        onClick={() => void handleBeginCompetition()}
                        className="btn-3d rounded-2xl border-2 border-[#37464F] border-b-4 bg-[#202F36] px-5 py-3 text-xs font-extrabold uppercase text-slate-200"
                      >
                        Start Fresh Run
                      </button>
                    )}
                    <button
                      type="button"
                      disabled={submitting}
                      onClick={() => void handleFinishEvent(activeEvent)}
                      className="btn-3d inline-flex items-center gap-2 rounded-2xl border-b-4 border-[#46A302] bg-[#58CC02] px-6 py-3 font-silkscreen text-xs font-bold uppercase text-[#0B101E] disabled:opacity-60 active:border-b-0"
                    >
                      <CheckCircle2 className="h-4 w-4" />
                      {submitting ? 'Scoring...' : 'Submit Arena Run'}
                    </button>
                  </div>
                </div>
              ) : (
                /* Event Briefing + Live Event Leaderboard */
                <div className="grid gap-6 md:grid-cols-12">
                  <div className="space-y-4 md:col-span-6">
                    <p className="text-sm leading-relaxed text-slate-300">
                      {activeEvent.description}
                    </p>
                    <MascotGuideCard stage={user?.mascot_stage ?? 1} title="Arena Briefing">
                      You have <strong>{formatClock(activeEvent.time_limit_seconds)}</strong> to
                      solve <strong>{activeEvent.question_count} Python challenges</strong>. Score
                      50%+ to unlock the exclusive cosmetic reward!
                    </MascotGuideCard>

                    {isAuthenticated ? (
                      <button
                        type="button"
                        onClick={() => void handleBeginCompetition()}
                        className="btn-3d flex w-full items-center justify-center gap-2 rounded-2xl border-b-4 border-[#46A302] bg-[#58CC02] px-6 py-3.5 font-silkscreen text-xs font-bold uppercase text-[#0B101E] active:border-b-0"
                      >
                        <Swords className="h-4 w-4" />
                        Start Timed Challenge
                      </button>
                    ) : (
                      <Link
                        to="/login?mode=signup"
                        onClick={closeArena}
                        className="btn-3d flex w-full items-center justify-center gap-2 rounded-2xl border-b-4 border-[#CC7700] bg-[#FF9600] px-6 py-3.5 font-silkscreen text-xs font-bold uppercase text-[#0B101E] active:border-b-0"
                      >
                        Sign In to Compete &amp; Win Gear
                      </Link>
                    )}
                  </div>

                  <div className="rounded-2xl border-2 border-[#263640] bg-[#131F24] p-4 md:col-span-6">
                    <h2 className="font-silkscreen mb-3 flex items-center gap-2 text-xs font-bold uppercase tracking-wider text-[#FF9600]">
                      <Trophy className="h-4 w-4" />
                      Event Leaderboard
                    </h2>
                    {activeEvent.leaderboard.length === 0 ? (
                      <p className="text-xs text-slate-400">
                        No entries yet—be the first champion of this arena!
                      </p>
                    ) : (
                      <ul className="space-y-2">
                        {activeEvent.leaderboard.slice(0, 8).map((row) => (
                          <li
                            key={row.user_id}
                            className="flex items-center justify-between rounded-xl border border-[#263640] bg-[#0B101E] px-3 py-2 text-xs"
                          >
                            <div className="flex items-center gap-2.5">
                              <span className="font-pixel text-[10px] text-[#FF9600]">
                                #{row.rank}
                              </span>
                              <span className="font-bold text-white">{row.username}</span>
                            </div>
                            <span className="font-silkscreen text-[#58CC02]">
                              {row.score} pts • {row.time_taken_seconds}s
                            </span>
                          </li>
                        ))}
                      </ul>
                    )}
                  </div>
                </div>
              )}
            </div>
          )}
        </div>
      </dialog>
    </div>
  );
}
