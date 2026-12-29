import {
  Check,
  Clock,
  Flame,
  Globe,
  Shield,
  Snowflake,
  Trophy,
  X,
} from 'lucide-react';
import { useEffect, useId, useMemo, useRef, useState } from 'react';
import { useAuth } from '../context/useAuth';
import { fetchStreakSummary, updateStreakPreferences } from '../services/api';
import type { StreakSummary } from '../types/pyrex';
import { attachDialogLightDismissFallback } from '../utils/dialogHelpers';

const CURATED_TIMEZONES = [
  'UTC',
  'America/New_York',
  'America/Chicago',
  'America/Denver',
  'America/Los_Angeles',
  'America/Anchorage',
  'Pacific/Honolulu',
  'America/Sao_Paulo',
  'Europe/London',
  'Europe/Paris',
  'Europe/Berlin',
  'Africa/Cairo',
  'Asia/Dubai',
  'Asia/Kolkata',
  'Asia/Singapore',
  'Asia/Tokyo',
  'Australia/Sydney',
  'Pacific/Auckland',
];

function getAvailableTimezones(currentTz: string): string[] {
  let zones: string[] = [];
  try {
    const intlWithSupported = Intl as unknown as {
      supportedValuesOf?: (key: string) => string[];
    };
    if (typeof intlWithSupported.supportedValuesOf === 'function') {
      zones = intlWithSupported.supportedValuesOf('timeZone');
    }
  } catch {
    zones = [];
  }
  const merged = new Set<string>(['UTC', ...CURATED_TIMEZONES, ...zones]);
  if (currentTz) merged.add(currentTz);
  return Array.from(merged);
}

function formatStatusBadge(status: string): { label: string; className: string } {
  switch (status) {
    case 'completed_today':
      return {
        label: 'Completed Today',
        className: 'border-[#58CC02]/50 bg-[#142913] text-[#89E219]',
      };
    case 'active_pending_today':
      return {
        label: 'Practice Today to Extend',
        className: 'border-[#FF9600]/50 bg-[#1F1A14] text-amber-200',
      };
    case 'freeze_protected':
      return {
        label: 'Freeze Protected',
        className: 'border-[#1CB0F6]/60 bg-[#151E28] text-sky-200',
      };
    case 'expired':
      return {
        label: 'Streak Reset — Start Fresh',
        className: 'border-rose-500/50 bg-[#2C1418] text-rose-200',
      };
    default:
      return {
        label: 'Not Started Yet',
        className: 'border-[#37464F] bg-[#131F24] text-slate-200',
      };
  }
}

function formatCooldownTarget(iso: string | null): string {
  if (!iso) return '';
  try {
    const dt = new Date(iso);
    if (Number.isNaN(dt.getTime())) return iso;
    return dt.toLocaleString(undefined, {
      month: 'short',
      day: 'numeric',
      hour: '2-digit',
      minute: '2-digit',
    });
  } catch {
    return iso;
  }
}

interface StreakStatusDialogProps {
  open: boolean;
  onClose: () => void;
  initialSummary?: StreakSummary | null;
  onUpdated?: (summary: StreakSummary) => void;
}

export function StreakStatusDialog({
  open,
  onClose,
  initialSummary,
  onUpdated,
}: StreakStatusDialogProps) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const onCloseRef = useRef(onClose);
  const titleId = useId();

  useEffect(() => {
    onCloseRef.current = onClose;
  }, [onClose]);

  // Native <dialog closedby="any"> + Safari light-dismiss fallback (Modern Web Guidance)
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
    if (open && !dialog.open) {
      dialog.showModal();
    } else if (!open && dialog.open) {
      dialog.close();
    }
  }, [open]);

  return (
    <dialog
      ref={dialogRef}
      {...({ closedby: 'any' } as Record<string, string>)}
      aria-labelledby={titleId}
      data-testid="streak-status-dialog"
      className="m-auto max-h-[90vh] w-[min(94vw,600px)] overflow-y-auto rounded-3xl border-2 border-[#334155] bg-[#0B101E] p-0 text-slate-100 shadow-2xl"
    >
      {open && (
        <StreakStatusDialogInner
          titleId={titleId}
          initialSummary={initialSummary}
          onClose={() => dialogRef.current?.close()}
          onUpdated={onUpdated}
        />
      )}
    </dialog>
  );
}

function StreakStatusDialogInner({
  titleId,
  initialSummary,
  onClose,
  onUpdated,
}: {
  titleId: string;
  initialSummary?: StreakSummary | null;
  onClose: () => void;
  onUpdated?: (summary: StreakSummary) => void;
}) {
  const tzSelectId = useId();
  const autoFreezeId = useId();

  const { setUserProfile } = useAuth();
  const [summary, setSummary] = useState<StreakSummary | null>(initialSummary ?? null);
  const [loading, setLoading] = useState<boolean>(() => !initialSummary);
  const [savingPref, setSavingPref] = useState(false);
  const [selectedTz, setSelectedTz] = useState<string>(initialSummary?.timezone ?? 'UTC');
  const [notice, setNotice] = useState<{ kind: 'ok' | 'error'; text: string } | null>(null);

  // Refresh live streak status from the server on mount (each time the dialog opens)
  useEffect(() => {
    let active = true;
    fetchStreakSummary()
      .then((data) => {
        if (!active) return;
        setSummary(data);
        setSelectedTz(data.timezone);
      })
      .catch((err) => {
        if (!active) return;
        setNotice({
          kind: 'error',
          text: err instanceof Error ? err.message : 'Unable to load streak status.',
        });
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, []);

  const timezoneOptions = useMemo(
    () => getAvailableTimezones(summary?.timezone ?? selectedTz),
    [summary?.timezone, selectedTz]
  );

  const handleToggleAutoFreeze = async (nextVal: boolean) => {
    setSavingPref(true);
    setNotice(null);
    try {
      const res = await updateStreakPreferences({ auto_freeze_enabled: nextVal });
      setSummary(res.streak_summary);
      setUserProfile(res.user);
      onUpdated?.(res.streak_summary);
      setNotice({
        kind: 'ok',
        text: nextVal
          ? 'Automatic streak freeze protection enabled.'
          : 'Automatic streak freeze protection paused.',
      });
    } catch (err) {
      setNotice({
        kind: 'error',
        text: err instanceof Error ? err.message : 'Could not update freeze preference.',
      });
    } finally {
      setSavingPref(false);
    }
  };

  const handleSaveTimezone = async () => {
    if (!summary || selectedTz === summary.timezone) return;
    setSavingPref(true);
    setNotice(null);
    try {
      const res = await updateStreakPreferences({
        timezone: selectedTz,
        auto_detected: false,
      });
      setSummary(res.streak_summary);
      setSelectedTz(res.streak_summary.timezone);
      setUserProfile(res.user);
      onUpdated?.(res.streak_summary);
      setNotice({
        kind: 'ok',
        text: `Timezone updated to ${res.streak_summary.timezone}.`,
      });
    } catch (err) {
      setNotice({
        kind: 'error',
        text: err instanceof Error ? err.message : 'Could not update timezone.',
      });
    } finally {
      setSavingPref(false);
    }
  };

  const badge = formatStatusBadge(summary?.status ?? 'not_started');
  const cooldownActive = Boolean(summary?.timezone_can_change_at);

  return (
    <div className="p-5 sm:p-6">
      {/* Header */}
      <div className="mb-5 flex items-start justify-between gap-4 border-b border-[#1E293B] pb-4">
        <div>
          <span className="inline-flex items-center gap-1.5 font-pixel text-[9px] uppercase tracking-widest text-[#FF9600]">
            <Flame className="h-3.5 w-3.5 fill-current" />
            Daily Learning Streak
          </span>
          <h2
            id={titleId}
            className="font-silkscreen mt-1 text-xl font-bold text-white sm:text-2xl"
          >
            Streak &amp; Freeze Vault
          </h2>
        </div>
        <button
          type="button"
          onClick={onClose}
          aria-label="Close streak dialog"
          className="rounded-xl border border-[#37464F] bg-[#131F24] p-2 text-slate-300 hover:text-white"
        >
          <X className="h-4 w-4" />
        </button>
      </div>

      {loading && !summary ? (
        <div className="py-12 text-center text-sm font-bold text-slate-300">
          Loading your verified streak history...
        </div>
      ) : summary ? (
        <div className="space-y-5">
          {/* Top Stats & Live Status */}
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span
              className={`inline-flex items-center gap-1.5 rounded-xl border px-3 py-1 text-xs font-black uppercase tracking-wide ${badge.className}`}
            >
              {summary.status === 'freeze_protected' ? (
                <Snowflake className="h-3.5 w-3.5" />
              ) : (
                <Flame className="h-3.5 w-3.5" />
              )}
              {badge.label}
            </span>
            <span className="text-xs font-bold text-slate-400">
              Next +1 Freeze Refill: Day {summary.next_freeze_refill_at_streak}
            </span>
          </div>

          <div className="grid grid-cols-3 gap-2.5 sm:gap-3">
            <div className="rounded-2xl border border-[#263640] bg-[#131F24] p-3.5 text-center">
              <p className="text-[10px] font-extrabold uppercase tracking-wider text-slate-400">
                Current
              </p>
              <p className="font-silkscreen mt-1 flex items-center justify-center gap-1 text-2xl font-bold text-[#FF9600]">
                <Flame className="h-5 w-5 fill-current" />
                {summary.current_streak}
              </p>
              <p className="text-[11px] font-semibold text-slate-400">days</p>
            </div>

            <div className="rounded-2xl border border-[#263640] bg-[#131F24] p-3.5 text-center">
              <p className="text-[10px] font-extrabold uppercase tracking-wider text-slate-400">
                Longest
              </p>
              <p className="font-silkscreen mt-1 flex items-center justify-center gap-1 text-2xl font-bold text-white">
                <Trophy className="h-5 w-5 text-[#1CB0F6]" />
                {summary.longest_streak}
              </p>
              <p className="text-[11px] font-semibold text-slate-400">record</p>
            </div>

            <div className="rounded-2xl border border-[#263640] bg-[#131F24] p-3.5 text-center">
              <p className="text-[10px] font-extrabold uppercase tracking-wider text-slate-400">
                Freezes
              </p>
              <p className="font-silkscreen mt-1 flex items-center justify-center gap-1 text-2xl font-bold text-[#1CB0F6]">
                <Snowflake className="h-5 w-5" />
                {summary.streak_freezes}/{summary.max_streak_freezes}
              </p>
              <p className="text-[11px] font-semibold text-slate-400">in vault</p>
            </div>
          </div>

          {/* Pending Freeze Notice */}
          {summary.status === 'freeze_protected' && summary.pending_freeze_date && (
            <div
              role="status"
              className="flex items-start gap-2.5 rounded-2xl border border-[#1CB0F6]/50 bg-[#151E28] px-4 py-3 text-xs font-semibold text-sky-200"
            >
              <Snowflake className="mt-0.5 h-4 w-4 shrink-0 text-[#1CB0F6]" />
              <p>
                Complete a qualifying lesson, quiz, or arena challenge today to protect{' '}
                <strong>{summary.pending_freeze_date}</strong>
                {summary.pending_freeze_timezone ? ` (${summary.pending_freeze_timezone})` : ''}{' '}
                using 1 Streak Freeze.
              </p>
            </div>
          )}

          {/* Seven-Day Activity Calendar */}
          <div className="rounded-2xl border border-[#263640] bg-[#131F24] p-4">
            <div className="mb-3 flex items-center justify-between gap-2">
              <h3 className="font-silkscreen text-xs font-bold uppercase tracking-wider text-white">
                7-Day Activity Calendar
              </h3>
              <span className="text-[11px] font-bold text-slate-400">{summary.timezone}</span>
            </div>
            <div className="grid grid-cols-7 gap-1.5 sm:gap-2">
              {summary.recent_days.map((day) => {
                const dayNum = day.date.slice(8, 10);
                const stateStyle =
                  day.state === 'completed'
                    ? 'border-[#58CC02]/60 bg-[#142913] text-[#89E219]'
                    : day.state === 'frozen'
                      ? 'border-[#1CB0F6]/60 bg-[#151E28] text-sky-200'
                      : day.state === 'freeze_pending'
                        ? 'border-dashed border-[#1CB0F6]/70 bg-[#151E28] text-sky-200'
                        : day.state === 'today_pending'
                          ? 'border-[#FF9600]/60 bg-[#1F1A14] text-amber-200'
                          : 'border-[#263640] bg-[#0B101E] text-slate-400';

                const stateLabel =
                  day.state === 'completed'
                    ? 'Completed'
                    : day.state === 'frozen'
                      ? 'Frozen'
                      : day.state === 'freeze_pending'
                        ? 'Freeze Pending'
                        : day.state === 'today_pending'
                          ? 'Today Pending'
                          : 'Missed';

                return (
                  <div
                    key={day.date}
                    title={`${day.date}: ${stateLabel}`}
                    aria-label={`${day.weekday} ${day.date}: ${stateLabel}`}
                    className={`flex flex-col items-center justify-center rounded-xl border px-1 py-2 text-center ${stateStyle}`}
                  >
                    <span className="text-[10px] font-extrabold uppercase">{day.weekday}</span>
                    <span className="mt-1 flex h-6 w-6 items-center justify-center">
                      {day.state === 'completed' ? (
                        <Check className="h-4 w-4 stroke-[3]" />
                      ) : day.state === 'frozen' || day.state === 'freeze_pending' ? (
                        <Snowflake className="h-4 w-4" />
                      ) : day.state === 'today_pending' ? (
                        <Flame className="h-4 w-4" />
                      ) : (
                        <span className="text-xs font-black">—</span>
                      )}
                    </span>
                    <span className="mt-0.5 text-[10px] font-bold tabular-nums">{dayNum}</span>
                  </div>
                );
              })}
            </div>
          </div>

          {/* Freeze Protection Toggle */}
          <div className="rounded-2xl border border-[#263640] bg-[#131F24] p-4">
            <div className="flex items-start justify-between gap-4">
              <div className="min-w-0">
                <label
                  htmlFor={autoFreezeId}
                  className="flex cursor-pointer items-center gap-2 text-sm font-extrabold text-white"
                >
                  <Shield className="h-4 w-4 shrink-0 text-[#1CB0F6]" />
                  Auto-Freeze Protection
                </label>
                <p className="mt-1 text-xs font-semibold leading-relaxed text-slate-400">
                  Automatically protects 1 missed local day (never consecutive missed days) when you
                  return. Earns +1 freeze every 7 active days (max {summary.max_streak_freezes}).
                </p>
              </div>
              <input
                id={autoFreezeId}
                type="checkbox"
                role="switch"
                {...({ switch: '' } as Record<string, string>)}
                checked={summary.auto_freeze_enabled}
                disabled={savingPref}
                onChange={(e) => void handleToggleAutoFreeze(e.target.checked)}
                className="mt-1 h-5 w-9 shrink-0 rounded-full"
              />
            </div>
          </div>

          {/* IANA Timezone Preference & Cooldown */}
          <div className="rounded-2xl border border-[#263640] bg-[#131F24] p-4">
            <label
              htmlFor={tzSelectId}
              className="flex items-center gap-2 text-sm font-extrabold text-white"
            >
              <Globe className="h-4 w-4 shrink-0 text-[#1CB0F6]" />
              Streak &amp; Daily Quest Timezone (IANA)
            </label>
            <p className="mt-1 text-xs font-semibold text-slate-400">
              Daily streaks and quest resets follow midnight in your selected timezone. Manual
              changes have a 24-hour cooldown.
            </p>

            <div className="mt-3 flex flex-col gap-2.5 sm:flex-row">
              <select
                id={tzSelectId}
                value={selectedTz}
                disabled={savingPref || cooldownActive}
                onChange={(e) => setSelectedTz(e.target.value)}
                className="min-w-0 flex-1 rounded-xl border-2 border-[#37464F] bg-[#0B101E] px-3 py-2 text-xs font-bold text-white focus:border-[#1CB0F6] focus:outline-none disabled:opacity-60"
              >
                {timezoneOptions.map((tz) => (
                  <option key={tz} value={tz}>
                    {tz}
                  </option>
                ))}
              </select>

              <button
                type="button"
                disabled={savingPref || cooldownActive || selectedTz === summary.timezone}
                onClick={() => void handleSaveTimezone()}
                className="btn-3d shrink-0 rounded-xl border-b-4 border-[#1899D6] bg-[#1CB0F6] px-4 py-2 text-xs font-black uppercase text-[#0B101E] disabled:cursor-not-allowed disabled:border-[#263640] disabled:bg-[#202F36] disabled:text-slate-400 active:border-b-0"
              >
                {savingPref ? 'Saving...' : 'Save Timezone'}
              </button>
            </div>

            {cooldownActive && (
              <p className="mt-2.5 inline-flex items-center gap-1.5 text-xs font-bold text-amber-200">
                <Clock className="h-3.5 w-3.5 shrink-0" />
                Manual timezone change available after{' '}
                {formatCooldownTarget(summary.timezone_can_change_at)}.
              </p>
            )}
          </div>

          {notice && (
            <p
              role={notice.kind === 'error' ? 'alert' : 'status'}
              className={`rounded-xl border px-3.5 py-2.5 text-xs font-bold ${
                notice.kind === 'error'
                  ? 'border-rose-500/50 bg-[#2C1418] text-rose-200'
                  : 'border-[#58CC02]/50 bg-[#142913] text-emerald-200'
              }`}
            >
              {notice.text}
            </p>
          )}
        </div>
      ) : null}
    </div>
  );
}
