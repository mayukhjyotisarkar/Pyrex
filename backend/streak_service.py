"""Server-authoritative daily streak engine and streak freeze service (Phase 2B).

Design invariants:
1. Current active streaks are computed strictly from verified qualifying activity rows
   in `daily_activity_log` (`qualified=True`) bridged by at most one single freeze row
   (`freeze_applied=True`) per gap. Cached `users.streak` and `users.last_xp_at` are
   NEVER treated as proof of an active streak.
2. Historical `longest_streak` is always preserved (`max(existing_longest, existing_streak, new_streak)`).
3. New users start at `streak = 0`, `longest_streak = 0`, `streak_freezes = 1`,
   `max_streak_freezes = 2`, `auto_freeze_enabled = True`. Their first verified
   qualifying activity establishes `streak = 1`.
4. One streak freeze protects EXACTLY ONE missed local calendar day (`gap == 2`).
   Consecutive missed days (`gap >= 3`) are NEVER protected, even if the user holds 2 freezes,
   and no freezes are consumed when a streak cannot be saved.
5. Every freeze-protected missed date is persisted explicitly in `daily_activity_log`
   with `qualified=False, freeze_applied=True`.
6. Reaching each 7-day active streak milestone (7, 14, 21, ...) refills +1 freeze up to
   `max_streak_freezes` (default 2), guarded by `last_freeze_refill_streak` and
   `streak_incremented` inside a MongoDB snapshot transaction so duplicate refills cannot occur.
7. All date boundaries derive strictly from server UTC converted via validated IANA
   `zoneinfo.ZoneInfo` (with `tzdata`), handling 23h/25h DST transitions and preventing
   westward timezone hopping from minting extra streak days or resurrecting expired streaks.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError, available_timezones

from pymongo import DESCENDING
from pymongo.client_session import ClientSession
from pymongo.database import Database
from pymongo.errors import DuplicateKeyError

from models import DailyActivityDoc, UserDoc
from schemas import AchievementOut
from xp_service import ensure_utc, grant_achievement_in_session, run_in_transaction

# ---------------------------------------------------------------------------
# Policy Constants
# ---------------------------------------------------------------------------

DEFAULT_STARTING_FREEZES = 1
DEFAULT_MAX_FREEZES = 2
FREEZE_REFILL_INTERVAL_DAYS = 7
TIMEZONE_CHANGE_COOLDOWN_HOURS = 24
EXPIRED_TZ_BOUNDARY_REF = "streak_expired_tz_boundary"
STREAK_CHAIN_START_REF = "streak_chain_start"
STREAK_FREEZE_REF = "streak_freeze"
PENDING_FREEZE_REF = "streak_freeze_pending"

QUALIFYING_ACTIVITY_TYPES: frozenset[str] = frozenset(
    {"lesson", "quiz", "assessment", "event", "code_practice"}
)
HANDS_ON_PRACTICE_TYPES: frozenset[str] = frozenset({"code", "debugging"})

STREAK_ACHIEVEMENT_MILESTONES: tuple[tuple[int, str], ...] = (
    (3, "streak_3"),
    (7, "streak_7"),
    (30, "streak_30"),
)

_AVAILABLE_IANA_TIMEZONES: frozenset[str] = frozenset(available_timezones())


# ---------------------------------------------------------------------------
# Domain Exceptions
# ---------------------------------------------------------------------------


class InvalidTimezoneError(ValueError):
    """Raised when a supplied timezone is not a valid IANA timezone identifier."""


class TimezoneCooldownError(PermissionError):
    """Raised when a user attempts to manually change timezone within the 24h cooldown."""

    def __init__(self, message: str, can_change_at: datetime):
        super().__init__(message)
        self.can_change_at = can_change_at


# ---------------------------------------------------------------------------
# Result Data Structures
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class RecentDayStatus:
    date: str  # YYYY-MM-DD
    weekday: str  # Mon..Sun
    state: str  # completed | frozen | freeze_pending | today_pending | missed


@dataclass
class StreakStatus:
    current_streak: int
    longest_streak: int
    status: str  # completed_today | active_pending_today | freeze_protected | expired | not_started
    at_risk: bool
    qualified_today: bool
    last_qualifying_date: str | None
    timezone: str
    timezone_manually_set: bool
    timezone_can_change_at: datetime | None
    streak_freezes: int
    max_streak_freezes: int
    auto_freeze_enabled: bool
    freezes_needed_to_save: int
    pending_freeze_date: str | None
    pending_freeze_timezone: str | None
    next_freeze_refill_at_streak: int
    recent_days: list[RecentDayStatus] = field(default_factory=list)


@dataclass
class StreakActivityOutcome:
    user: UserDoc
    local_date: str
    timezone: str
    current_streak: int
    longest_streak: int
    previous_streak: int
    streak_incremented: bool
    streak_reset: bool
    qualified_today: bool
    already_recorded_ref: bool
    freeze_used: bool
    freeze_protected_date: str | None
    freeze_protected_timezone: str | None
    freeze_refilled: bool
    streak_freezes: int
    max_streak_freezes: int
    auto_freeze_enabled: bool
    qualifying_actions_today: int
    new_achievements: list[AchievementOut] = field(default_factory=list)


# ---------------------------------------------------------------------------
# IANA Timezone & DST-Safe Civil Date Helpers
# ---------------------------------------------------------------------------


def validate_iana_timezone(tz_name: str | None) -> str:
    """Validate and return a canonical IANA timezone string (rejecting offsets/garbage)."""
    clean = (tz_name or "").strip()
    if not clean:
        raise InvalidTimezoneError("Timezone must be a non-empty IANA timezone identifier.")
    if clean not in _AVAILABLE_IANA_TIMEZONES:
        raise InvalidTimezoneError(f"Unsupported or invalid IANA timezone: {clean!r}")
    try:
        ZoneInfo(clean)
    except ZoneInfoNotFoundError as exc:
        raise InvalidTimezoneError(f"Timezone database entry not found: {clean!r}") from exc
    return clean


def resolve_user_timezone(tz_name: str | None) -> tuple[str, ZoneInfo]:
    """Resolve stored user timezone safely, falling back to UTC only if corrupted."""
    candidate = (tz_name or "UTC").strip() or "UTC"
    try:
        return candidate, ZoneInfo(candidate)
    except ZoneInfoNotFoundError:
        return "UTC", ZoneInfo("UTC")


def local_date_for(now_utc: datetime, tz_name: str) -> date:
    """Convert a server UTC instant to the civil calendar date in `tz_name`."""
    _, tz = resolve_user_timezone(tz_name)
    return ensure_utc(now_utc).astimezone(tz).date()


def next_local_midnight_utc(local_day: date, tz_name: str) -> datetime:
    """Return the exact UTC instant of the next civil midnight after `local_day` in `tz_name`.

    Correctly handles 23-hour spring-forward days, 25-hour fall-back days, and rare
    timezones where midnight itself falls inside a DST spring-forward gap (e.g., America/Havana).
    """
    _, tz = resolve_user_timezone(tz_name)
    next_day = local_day + timedelta(days=1)
    candidate = datetime(next_day.year, next_day.month, next_day.day, 0, 0, 0, fold=0, tzinfo=tz)
    utc_dt = candidate.astimezone(timezone.utc)
    # Verify round-trip: if 00:00 fell in a spring-forward gap and rolled back onto `local_day`,
    # advance to the first valid instant on `next_day`.
    if utc_dt.astimezone(tz).date() < next_day:
        candidate = datetime(next_day.year, next_day.month, next_day.day, 1, 0, 0, fold=0, tzinfo=tz)
        utc_dt = candidate.astimezone(timezone.utc)
    return utc_dt


def is_qualifying_activity(
    activity_type: str,
    *,
    passed: bool = True,
    first_completion: bool = False,
    question_type: str | None = None,
    total_questions: int = 0,
    correct_count: int = 0,
    score: int = 0,
    timed_out: bool = False,
) -> bool:
    """Return True strictly for meaningful verified learning activities."""
    if not passed:
        return False
    if activity_type == "lesson":
        if first_completion:
            return True
        return (question_type or "").strip().lower() in HANDS_ON_PRACTICE_TYPES
    if activity_type == "quiz":
        return total_questions >= 3
    if activity_type == "assessment":
        return score >= 1
    if activity_type == "event":
        if timed_out or total_questions <= 0:
            return False
        return (correct_count / total_questions) >= 0.5
    if activity_type == "code_practice":
        return (question_type or "").strip().lower() in HANDS_ON_PRACTICE_TYPES
    return False


# ---------------------------------------------------------------------------
# Pure Log-Derived Streak Calculation (Never Trusts Cached `users.streak`)
# ---------------------------------------------------------------------------


def _parse_iso_date(raw: str | None) -> date | None:
    if not raw:
        return None
    try:
        return date.fromisoformat(raw)
    except ValueError:
        return None


def _has_expired_boundary(row: dict[str, Any]) -> bool:
    refs = row.get("activity_refs") or []
    return EXPIRED_TZ_BOUNDARY_REF in refs


def _has_chain_start(row: dict[str, Any]) -> bool:
    refs = row.get("activity_refs") or []
    return STREAK_CHAIN_START_REF in refs


def _has_pending_freeze(row: dict[str, Any]) -> bool:
    if bool(row.get("qualified")) or bool(row.get("freeze_applied")):
        return False
    refs = row.get("activity_refs") or []
    return PENDING_FREEZE_REF in refs


def _find_pending_freeze_for_chain(
    by_date: dict[date, dict[str, Any]],
    last_verified_date: date | None,
) -> tuple[date, str] | None:
    """Return `(missed_date, original_timezone)` if `last_verified_date + 1 day` holds
    a persisted pending-freeze context from an earlier timezone.
    """
    if last_verified_date is None:
        return None
    expected_missed = last_verified_date + timedelta(days=1)
    row = by_date.get(expected_missed)
    if row is not None and _has_pending_freeze(row):
        orig_tz, _ = resolve_user_timezone(row.get("timezone"))
        return expected_missed, orig_tz
    return None


def _index_activity_logs(logs: list[dict[str, Any]]) -> dict[date, dict[str, Any]]:
    by_date: dict[date, dict[str, Any]] = {}
    for row in logs:
        d = _parse_iso_date(row.get("local_date"))
        if d is not None:
            by_date[d] = row
    return by_date


def _latest_verified_qualifying_date(by_date: dict[date, dict[str, Any]]) -> date | None:
    qualified_dates = [d for d, row in by_date.items() if bool(row.get("qualified"))]
    return max(qualified_dates) if qualified_dates else None


def compute_verified_streak_ending_at(
    by_date: dict[date, dict[str, Any]],
    anchor_date: date,
) -> int:
    """Count consecutive verified qualifying days ending at `anchor_date`.

    Rules enforced:
    - `anchor_date` itself must be a `qualified=True` day; otherwise returns 0.
    - Each `qualified=True` day adds +1 to the active streak.
    - A `freeze_applied=True` (non-qualified) day bridges across 1 missed day (+0 days),
      NEVER bridging two consecutive missed days (`consecutive_freezes <= 1`) and NEVER
      contributing without an earlier `qualified=True` day.
    - Walking stops immediately if an earlier day carries `EXPIRED_TZ_BOUNDARY_REF`
      (which marks a chain that had already expired prior to a westward timezone switch).
    """
    anchor = by_date.get(anchor_date)
    if anchor is None or not bool(anchor.get("qualified")):
        return 0

    active_days = 0
    consecutive_freezes = 0
    cursor = anchor_date

    while True:
        entry = by_date.get(cursor)
        if entry is None:
            break

        is_qualified = bool(entry.get("qualified"))
        is_frozen = bool(entry.get("freeze_applied"))

        if cursor < anchor_date and _has_expired_boundary(entry):
            # Previous chain was already closed/expired before a timezone change; do not bridge!
            break

        if is_qualified:
            active_days += 1
            consecutive_freezes = 0
            # If the anchor itself was marked expired before a tz change, it represents a dead chain.
            if cursor == anchor_date and _has_expired_boundary(entry):
                return 0
            # If this day explicitly started a fresh streak after an expired boundary, do not walk earlier.
            if _has_chain_start(entry):
                break
            cursor -= timedelta(days=1)
        elif is_frozen:
            if consecutive_freezes >= 1:
                # Never allow consecutive freeze-protected days
                break
            consecutive_freezes += 1
            cursor -= timedelta(days=1)
        else:
            break

    return active_days


def _load_user_activity_logs(
    db: Database[dict[str, Any]],
    user_id: int,
    *,
    session: ClientSession | None = None,
) -> list[dict[str, Any]]:
    return list(
        db["daily_activity_log"]
        .find({"user_id": user_id}, {"_id": 0}, session=session)
        .sort("local_date", DESCENDING)
    )


def _compute_next_refill_milestone(current_streak: int) -> int:
    if current_streak <= 0:
        return FREEZE_REFILL_INTERVAL_DAYS
    return ((current_streak // FREEZE_REFILL_INTERVAL_DAYS) + 1) * FREEZE_REFILL_INTERVAL_DAYS


def evaluate_streak_status(
    user: UserDoc,
    activity_logs: list[dict[str, Any]],
    *,
    now_utc: datetime | None = None,
) -> StreakStatus:
    """Pure read-time evaluation of a user's live streak status (zero DB side effects).

    Derives `current_streak` strictly from verified `daily_activity_log` records — never
    treating historical `user.streak` or `user.last_xp_at` as proof of an active streak —
    while always preserving `longest_streak`.
    """
    now = ensure_utc(now_utc)
    tz_name, _ = resolve_user_timezone(user.timezone)
    today_local = local_date_for(now, tz_name)

    preserved_longest = max(0, int(user.longest_streak or 0), int(user.streak or 0))
    freezes = max(0, int(user.streak_freezes))
    max_freezes = max(1, int(user.max_streak_freezes or DEFAULT_MAX_FREEZES))
    auto_freeze = bool(user.auto_freeze_enabled)

    can_change_at: datetime | None = None
    if user.timezone_updated_at is not None:
        cooldown_until = ensure_utc(user.timezone_updated_at) + timedelta(
            hours=TIMEZONE_CHANGE_COOLDOWN_HOURS
        )
        if cooldown_until > now:
            can_change_at = cooldown_until

    by_date = _index_activity_logs(activity_logs)
    last_verified_date = _latest_verified_qualifying_date(by_date)
    pending_ctx = _find_pending_freeze_for_chain(by_date, last_verified_date)

    # When a missed date already became freeze-eligible under an earlier timezone,
    # evaluate against the later of the user's current local date and the original
    # pending timezone's local date so a westward timezone shift cannot make that
    # missed date appear to be "only yesterday" or extend its recovery window.
    effective_eval_date = today_local
    if pending_ctx is not None:
        _, pending_orig_tz = pending_ctx
        today_in_pending_tz = local_date_for(now, pending_orig_tz)
        effective_eval_date = max(today_local, today_in_pending_tz)

    current_streak = 0
    status = "not_started"
    at_risk = False
    qualified_today = False
    freezes_needed = 0
    pending_freeze_date: str | None = None
    pending_freeze_timezone: str | None = None

    if last_verified_date is None:
        status = "expired" if preserved_longest > 0 else "not_started"
    else:
        verified_chain = compute_verified_streak_ending_at(by_date, last_verified_date)
        if verified_chain <= 0:
            # Chain was explicitly terminated by an expired timezone boundary
            current_streak = 0
            status = "expired"
        else:
            gap = (effective_eval_date - last_verified_date).days
            if gap <= 0:
                current_streak = verified_chain
                status = "completed_today"
                qualified_today = True
                at_risk = False
            elif gap == 1:
                current_streak = verified_chain
                status = "active_pending_today"
                at_risk = True
            elif gap == 2:
                # Exactly 1 missed local calendar day: eligible for auto-freeze if enabled & in stock
                if auto_freeze and freezes >= 1:
                    current_streak = verified_chain
                    status = "freeze_protected"
                    at_risk = True
                    freezes_needed = 1
                    if pending_ctx is not None:
                        pending_freeze_date = pending_ctx[0].isoformat()
                        pending_freeze_timezone = pending_ctx[1]
                    else:
                        pending_freeze_date = (last_verified_date + timedelta(days=1)).isoformat()
                        pending_freeze_timezone = tz_name
                else:
                    current_streak = 0
                    status = "expired"
            else:
                # gap >= 3 -> 2+ consecutive missed days: NEVER freeze-protected
                current_streak = 0
                status = "expired"

    # Build 7-day calendar strip ending on `max(effective_eval_date, last_verified_date)` so
    # westward switches render pending freeze dates and the current recovery day accurately.
    strip_end = (
        max(effective_eval_date, last_verified_date)
        if last_verified_date
        else effective_eval_date
    )
    recent_days: list[RecentDayStatus] = []
    for offset in range(6, -1, -1):
        d = strip_end - timedelta(days=offset)
        d_iso = d.isoformat()
        row = by_date.get(d)
        if row is not None and bool(row.get("qualified")):
            d_state = "completed"
        elif row is not None and bool(row.get("freeze_applied")):
            d_state = "frozen"
        elif pending_freeze_date is not None and d_iso == pending_freeze_date:
            d_state = "freeze_pending"
        elif d == effective_eval_date:
            d_state = "today_pending"
        else:
            d_state = "missed"
        recent_days.append(
            RecentDayStatus(date=d_iso, weekday=d.strftime("%a"), state=d_state)
        )

    return StreakStatus(
        current_streak=current_streak,
        longest_streak=max(preserved_longest, current_streak),
        status=status,
        at_risk=at_risk,
        qualified_today=qualified_today,
        last_qualifying_date=last_verified_date.isoformat() if last_verified_date else None,
        timezone=tz_name,
        timezone_manually_set=bool(user.timezone_manually_set),
        timezone_can_change_at=can_change_at,
        streak_freezes=freezes,
        max_streak_freezes=max_freezes,
        auto_freeze_enabled=auto_freeze,
        freezes_needed_to_save=freezes_needed,
        pending_freeze_date=pending_freeze_date,
        pending_freeze_timezone=pending_freeze_timezone,
        next_freeze_refill_at_streak=_compute_next_refill_milestone(current_streak),
        recent_days=recent_days,
    )


def get_streak_status(
    db: Database[dict[str, Any]],
    user_id: int,
    *,
    now_utc: datetime | None = None,
    session: ClientSession | None = None,
) -> StreakStatus:
    """Read-only fetch and live evaluation of `user_id`'s streak state."""
    user_raw = db["users"].find_one({"id": user_id}, session=session)
    if user_raw is None:
        raise ValueError(f"User {user_id} not found while loading streak status.")
    user = UserDoc.model_validate(user_raw)
    logs = _load_user_activity_logs(db, user_id, session=session)
    return evaluate_streak_status(user, logs, now_utc=now_utc)


# ---------------------------------------------------------------------------
# Transactional Qualifying Activity, Freeze Consumption & Refill Engine
# ---------------------------------------------------------------------------


def record_qualifying_activity_in_session(
    db: Database[dict[str, Any]],
    session: ClientSession,
    *,
    user_id: int,
    activity_type: str,
    activity_ref: str,
    now_utc: datetime | None = None,
) -> StreakActivityOutcome:
    """Atomically record a verified qualifying learning activity inside a MongoDB transaction.

    Must be invoked inside an active `ClientSession` transaction (e.g., via `run_in_transaction`
    or `execute_submit_transaction`). Guarantees:
    - Streak is calculated strictly from verified `daily_activity_log` records.
    - Historical `longest_streak` is always preserved.
    - Exactly 1 missed day (`gap == 2`) consumes 1 freeze (when enabled & available) and
      persists that exact missed date in `daily_activity_log` with `freeze_applied=True`.
    - Multiple missed days (`gap >= 3`) reset cleanly to `1` without consuming freezes.
    - Reaching each 7-day active streak milestone refills +1 freeze (capped at `max_streak_freezes`)
      without duplicate refills under same-day retries or concurrent requests.
    - Updates `users` FIRST before inserting new `daily_activity_log` rows so concurrent
      transactions serialize on WiredTiger's document lock (`WriteConflict` retry).
    """
    if activity_type not in QUALIFYING_ACTIVITY_TYPES:
        raise ValueError(f"Unsupported qualifying activity type: {activity_type!r}")
    clean_ref = (activity_ref or "").strip()
    if not clean_ref:
        raise ValueError("activity_ref must be a non-empty string.")

    user_raw = db["users"].find_one({"id": user_id}, session=session)
    if user_raw is None:
        raise ValueError(f"User {user_id} not found while recording streak activity.")
    user = UserDoc.model_validate(user_raw)

    now = ensure_utc(now_utc)
    tz_name, _ = resolve_user_timezone(user.timezone)
    computed_today = local_date_for(now, tz_name)

    logs = _load_user_activity_logs(db, user_id, session=session)
    by_date = _index_activity_logs(logs)
    last_verified_date = _latest_verified_qualifying_date(by_date)
    pending_ctx = _find_pending_freeze_for_chain(by_date, last_verified_date)

    # Preserve historical longest_streak unconditionally
    preserved_longest = max(0, int(user.longest_streak or 0), int(user.streak or 0))
    freezes = max(0, int(user.streak_freezes))
    max_freezes = max(1, int(user.max_streak_freezes or DEFAULT_MAX_FREEZES))
    auto_freeze = bool(user.auto_freeze_enabled)
    last_refill_streak = max(0, int(user.last_freeze_refill_streak or 0))
    last_freeze_used_date = user.last_freeze_used_date

    # Clamp westward timezone shifts against both `last_verified_date` and any persisted
    # pending-freeze timezone's current local date so westward switching can neither mint
    # phantom streak days nor overwrite/dodge a pending missed date.
    effective_today = (
        max(computed_today, last_verified_date)
        if last_verified_date is not None
        else computed_today
    )
    if pending_ctx is not None:
        _, pending_orig_tz = pending_ctx
        effective_today = max(effective_today, local_date_for(now, pending_orig_tz))
    effective_today_iso = effective_today.isoformat()

    # Check prior verified active chain (strictly from daily_activity_log, NEVER from users.streak!)
    prev_chain = (
        compute_verified_streak_ending_at(by_date, last_verified_date)
        if last_verified_date is not None
        else 0
    )

    existing_today_row = by_date.get(effective_today)

    # ------------------------------------------------------------------
    # Path 1: Same-day repeated qualifying activity (already qualified today)
    # ------------------------------------------------------------------
    if (
        existing_today_row is not None
        and bool(existing_today_row.get("qualified"))
        and not _has_expired_boundary(existing_today_row)
    ):
        existing_refs: list[str] = list(existing_today_row.get("activity_refs") or [])
        existing_types: list[str] = list(existing_today_row.get("activity_types") or [])
        already_recorded_ref = clean_ref in existing_refs
        actions_count = int(existing_today_row.get("qualifying_actions_count", len(existing_refs)))

        if not already_recorded_ref:
            existing_refs.append(clean_ref)
            if activity_type not in existing_types:
                existing_types.append(activity_type)
            actions_count += 1
            db["daily_activity_log"].update_one(
                {"user_id": user_id, "local_date": effective_today_iso},
                {
                    "$set": {
                        "timezone": tz_name,
                        "activity_types": sorted(existing_types),
                        "activity_refs": existing_refs,
                        "qualifying_actions_count": actions_count,
                        "last_activity_at": now,
                        "streak_after_day": prev_chain,
                    }
                },
                session=session,
            )

        # Keep cached users.streak / longest_streak / last_qualifying_date synchronized
        synced_longest = max(preserved_longest, prev_chain)
        user_patch: dict[str, Any] = {}
        if user.streak != prev_chain:
            user_patch["streak"] = prev_chain
        if user.longest_streak != synced_longest:
            user_patch["longest_streak"] = synced_longest
        if user.last_qualifying_date != effective_today_iso:
            user_patch["last_qualifying_date"] = effective_today_iso
        if user_patch:
            db["users"].update_one({"id": user_id}, {"$set": user_patch}, session=session)
            user = user.model_copy(update=user_patch)

        return StreakActivityOutcome(
            user=user,
            local_date=effective_today_iso,
            timezone=tz_name,
            current_streak=prev_chain,
            longest_streak=synced_longest,
            previous_streak=prev_chain,
            streak_incremented=False,
            streak_reset=False,
            qualified_today=True,
            already_recorded_ref=already_recorded_ref,
            freeze_used=False,
            freeze_protected_date=None,
            freeze_protected_timezone=None,
            freeze_refilled=False,
            streak_freezes=freezes,
            max_streak_freezes=max_freezes,
            auto_freeze_enabled=auto_freeze,
            qualifying_actions_today=actions_count,
            new_achievements=[],
        )

    # ------------------------------------------------------------------
    # Path 2: First qualifying activity for `effective_today`
    # ------------------------------------------------------------------
    freeze_used = False
    freeze_protected_date: str | None = None
    freeze_protected_timezone: str | None = None
    freeze_doc_to_insert: DailyActivityDoc | None = None
    freeze_doc_to_settle_pending: DailyActivityDoc | None = None
    stale_pending_date_to_delete: str | None = None
    streak_reset = False

    if last_verified_date is None or prev_chain <= 0:
        # First-ever verified qualifying activity (or starting fresh after an expired tz boundary)
        streak_reset = preserved_longest > 0 and prev_chain <= 0
        if streak_reset:
            last_refill_streak = 0
        if pending_ctx is not None:
            stale_pending_date_to_delete = pending_ctx[0].isoformat()
            by_date.pop(pending_ctx[0], None)
    else:
        gap = (effective_today - last_verified_date).days
        if gap == 1:
            # Consecutive local calendar day -> extends verified chain cleanly
            pass
        elif gap == 2:
            # Exactly 1 missed local calendar day: protect ONLY if auto_freeze enabled & freeze in stock
            missed_day = pending_ctx[0] if pending_ctx is not None else (last_verified_date + timedelta(days=1))
            missed_iso = missed_day.isoformat()
            missed_tz = pending_ctx[1] if pending_ctx is not None else tz_name
            existing_missed = by_date.get(missed_day)
            if (
                auto_freeze
                and freezes >= 1
                and (existing_missed is None or not bool(existing_missed.get("freeze_applied")))
            ):
                freeze_used = True
                freezes -= 1
                freeze_protected_date = missed_iso
                freeze_protected_timezone = missed_tz
                last_freeze_used_date = missed_iso
                settled_doc = DailyActivityDoc(
                    user_id=user_id,
                    local_date=missed_iso,
                    timezone=missed_tz,
                    qualified=False,
                    freeze_applied=True,
                    qualifying_actions_count=0,
                    activity_types=[],
                    activity_refs=[STREAK_FREEZE_REF],
                    streak_after_day=prev_chain,
                    first_activity_at=(
                        ensure_utc(existing_missed["first_activity_at"])
                        if existing_missed is not None and existing_missed.get("first_activity_at")
                        else now
                    ),
                    last_activity_at=now,
                )
                if existing_missed is not None and _has_pending_freeze(existing_missed):
                    freeze_doc_to_settle_pending = settled_doc
                else:
                    freeze_doc_to_insert = settled_doc
                by_date[missed_day] = settled_doc.model_dump()
            else:
                streak_reset = True
                last_refill_streak = 0
                if pending_ctx is not None:
                    stale_pending_date_to_delete = pending_ctx[0].isoformat()
                    by_date.pop(pending_ctx[0], None)
        else:
            # gap >= 3 (2+ consecutive missed days): NEVER protect with freezes; reset cleanly
            streak_reset = True
            last_refill_streak = 0
            if pending_ctx is not None:
                stale_pending_date_to_delete = pending_ctx[0].isoformat()
                by_date.pop(pending_ctx[0], None)

    # Add today's verified activity into our in-memory projection to compute authoritative new_streak.
    # If `existing_today_row` held an expired-timezone boundary (extreme UTC+14 -> UTC-11 swing),
    # mark `STREAK_CHAIN_START_REF` so today starts a clean streak=1 without re-linking prior dates.
    today_refs = [clean_ref]
    if existing_today_row is not None and _has_expired_boundary(existing_today_row):
        today_refs.append(STREAK_CHAIN_START_REF)

    today_doc = DailyActivityDoc(
        user_id=user_id,
        local_date=effective_today_iso,
        timezone=tz_name,
        qualified=True,
        freeze_applied=False,
        qualifying_actions_count=1,
        activity_types=[activity_type],
        activity_refs=today_refs,
        streak_after_day=0,  # filled right below
        first_activity_at=now,
        last_activity_at=now,
    )
    by_date[effective_today] = today_doc.model_dump()

    new_streak = compute_verified_streak_ending_at(by_date, effective_today)
    today_doc.streak_after_day = new_streak

    new_longest = max(preserved_longest, new_streak)
    streak_incremented = new_streak > (0 if streak_reset else prev_chain)

    # 7-day active streak milestone freeze refill (capped at max_streak_freezes, no duplicates)
    freeze_refilled = False
    if (
        streak_incremented
        and new_streak > 0
        and new_streak % FREEZE_REFILL_INTERVAL_DAYS == 0
        and new_streak > last_refill_streak
    ):
        last_refill_streak = new_streak
        if freezes < max_freezes:
            freezes = min(max_freezes, freezes + 1)
            freeze_refilled = True

    # Write `users` FIRST inside the ACID transaction so concurrent transactions for the same
    # user immediately contend on WiredTiger's user document lock and retry via WriteConflict.
    user_updates: dict[str, Any] = {
        "streak": new_streak,
        "longest_streak": new_longest,
        "last_qualifying_date": effective_today_iso,
        "streak_freezes": freezes,
        "max_streak_freezes": max_freezes,
        "auto_freeze_enabled": auto_freeze,
        "last_freeze_used_date": last_freeze_used_date,
        "last_freeze_refill_streak": last_refill_streak,
    }
    db["users"].update_one({"id": user_id}, {"$set": user_updates}, session=session)

    if freeze_doc_to_settle_pending is not None:
        settled = db["daily_activity_log"].update_one(
            {
                "user_id": user_id,
                "local_date": freeze_doc_to_settle_pending.local_date,
                "freeze_applied": False,
                "qualified": False,
            },
            {"$set": freeze_doc_to_settle_pending.model_dump()},
            session=session,
        )
        if settled.matched_count == 0:
            raise DuplicateKeyError(
                f"Pending freeze for {freeze_doc_to_settle_pending.local_date} was already settled."
            )
    elif freeze_doc_to_insert is not None:
        db["daily_activity_log"].insert_one(freeze_doc_to_insert.model_dump(), session=session)

    if stale_pending_date_to_delete is not None:
        db["daily_activity_log"].delete_one(
            {
                "user_id": user_id,
                "local_date": stale_pending_date_to_delete,
                "qualified": False,
                "freeze_applied": False,
            },
            session=session,
        )

    if existing_today_row is not None:
        # Edge case: today previously held a non-qualified / expired-boundary row
        db["daily_activity_log"].update_one(
            {"user_id": user_id, "local_date": effective_today_iso},
            {"$set": today_doc.model_dump()},
            session=session,
        )
    else:
        db["daily_activity_log"].insert_one(today_doc.model_dump(), session=session)

    # Grant streak milestone achievements atomically inside the SAME transaction
    new_achievements: list[AchievementOut] = []
    for threshold, ach_id in STREAK_ACHIEVEMENT_MILESTONES:
        if new_streak >= threshold:
            ach = grant_achievement_in_session(db, session, user_id, ach_id)
            if ach is not None:
                new_achievements.append(ach)

    updated_user = user.model_copy(update=user_updates)
    return StreakActivityOutcome(
        user=updated_user,
        local_date=effective_today_iso,
        timezone=tz_name,
        current_streak=new_streak,
        longest_streak=new_longest,
        previous_streak=0 if streak_reset else prev_chain,
        streak_incremented=streak_incremented,
        streak_reset=streak_reset,
        qualified_today=True,
        already_recorded_ref=False,
        freeze_used=freeze_used,
        freeze_protected_date=freeze_protected_date,
        freeze_protected_timezone=freeze_protected_timezone,
        freeze_refilled=freeze_refilled,
        streak_freezes=freezes,
        max_streak_freezes=max_freezes,
        auto_freeze_enabled=auto_freeze,
        qualifying_actions_today=1,
        new_achievements=new_achievements,
    )


def record_qualifying_activity(
    db: Database[dict[str, Any]],
    *,
    user_id: int,
    activity_type: str,
    activity_ref: str,
    now_utc: datetime | None = None,
    max_duplicate_retries: int = 10,
) -> StreakActivityOutcome:
    """Standalone concurrency-safe transactional wrapper around `record_qualifying_activity_in_session`."""
    for attempt in range(max_duplicate_retries + 1):
        try:
            return run_in_transaction(
                db,
                lambda sess: record_qualifying_activity_in_session(
                    db,
                    sess,
                    user_id=user_id,
                    activity_type=activity_type,
                    activity_ref=activity_ref,
                    now_utc=now_utc,
                ),
            )
        except DuplicateKeyError:
            if attempt >= max_duplicate_retries:
                raise
    raise RuntimeError("Unreachable retry loop exit in record_qualifying_activity.")


# ---------------------------------------------------------------------------
# Transactional Timezone & Auto-Freeze Preference Updates
# ---------------------------------------------------------------------------


def update_user_streak_preferences_in_session(
    db: Database[dict[str, Any]],
    session: ClientSession,
    *,
    user_id: int,
    timezone_name: str | None = None,
    auto_detected: bool = False,
    auto_freeze_enabled: bool | None = None,
    now_utc: datetime | None = None,
) -> StreakStatus:
    """Atomically update a user's IANA timezone and/or auto-freeze preference inside a transaction.

    Enforces:
    - Strict IANA timezone validation via `zoneinfo`.
    - One-time silent browser `auto_detected=True` sync when `timezone_manually_set=False`
      (never overwrites a manual choice and does not consume the 24h manual cooldown).
    - 24-hour cooldown on manual timezone changes.
    - Anti-resurrection guard: if a user's streak is ALREADY expired in their old timezone,
      switching westward cannot resurrect that expired chain.
    """
    user_raw = db["users"].find_one({"id": user_id}, session=session)
    if user_raw is None:
        raise ValueError(f"User {user_id} not found while updating streak preferences.")
    user = UserDoc.model_validate(user_raw)
    now = ensure_utc(now_utc)

    logs = _load_user_activity_logs(db, user_id, session=session)
    patch: dict[str, Any] = {}
    expired_boundary_date: str | None = None
    stale_pending_date: str | None = None
    pending_doc_to_insert: DailyActivityDoc | None = None

    if timezone_name is not None:
        validated_tz = validate_iana_timezone(timezone_name)
        should_apply_tz = True
        if auto_detected and user.timezone_manually_set:
            should_apply_tz = False

        if should_apply_tz and validated_tz != user.timezone:
            if not auto_detected:
                if user.timezone_updated_at is not None:
                    can_change_at = ensure_utc(user.timezone_updated_at) + timedelta(
                        hours=TIMEZONE_CHANGE_COOLDOWN_HOURS
                    )
                    if now < can_change_at:
                        raise TimezoneCooldownError(
                            f"Timezone can only be changed once every {TIMEZONE_CHANGE_COOLDOWN_HOURS} hours.",
                            can_change_at=can_change_at,
                        )
                patch["timezone_updated_at"] = now
                patch["timezone_manually_set"] = True

            # Evaluate streak in OLD timezone BEFORE switching:
            # 1) If already expired -> close the chain so westward switching cannot resurrect it.
            # 2) If freeze_protected -> preserve the original missed date & timezone context
            #    without consuming a freeze yet, UNLESS the new timezone itself crosses into
            #    a 2+ missed-day gap (in which case close the expired chain without burning a freeze).
            old_status = evaluate_streak_status(user, logs, now_utc=now)
            by_date_before = _index_activity_logs(logs)
            existing_pending_before = _find_pending_freeze_for_chain(
                by_date_before,
                _latest_verified_qualifying_date(by_date_before),
            )

            if old_status.status == "expired" and old_status.last_qualifying_date is not None:
                expired_boundary_date = old_status.last_qualifying_date
                if existing_pending_before is not None:
                    stale_pending_date = existing_pending_before[0].isoformat()
                patch["streak"] = 0
                patch["longest_streak"] = old_status.longest_streak
                patch["last_freeze_refill_streak"] = 0
            elif (
                old_status.status == "freeze_protected"
                and old_status.pending_freeze_date is not None
                and old_status.last_qualifying_date is not None
            ):
                pending_date_str = old_status.pending_freeze_date
                pending_tz_str = old_status.pending_freeze_timezone or old_status.timezone
                last_q_date = _parse_iso_date(old_status.last_qualifying_date)
                new_tz_today = local_date_for(now, validated_tz)

                # If moving eastward advances past the recovery day (gap >= 3 -> 2+ missed days),
                # 1 freeze cannot bridge 2 missed calendar days: expire cleanly without burning a freeze.
                if last_q_date is not None and (new_tz_today - last_q_date).days >= 3:
                    expired_boundary_date = old_status.last_qualifying_date
                    if existing_pending_before is not None:
                        stale_pending_date = existing_pending_before[0].isoformat()
                    patch["streak"] = 0
                    patch["longest_streak"] = old_status.longest_streak
                    patch["last_freeze_refill_streak"] = 0
                elif existing_pending_before is None:
                    # Preserve original missed date & timezone context WITHOUT consuming a freeze!
                    pending_doc_to_insert = DailyActivityDoc(
                        user_id=user_id,
                        local_date=pending_date_str,
                        timezone=pending_tz_str,
                        qualified=False,
                        freeze_applied=False,
                        qualifying_actions_count=0,
                        activity_types=[],
                        activity_refs=[PENDING_FREEZE_REF],
                        streak_after_day=old_status.current_streak,
                        first_activity_at=now,
                        last_activity_at=now,
                    )

            patch["timezone"] = validated_tz
        elif not auto_detected and validated_tz == user.timezone and not user.timezone_manually_set:
            patch["timezone_manually_set"] = True

    if auto_freeze_enabled is not None:
        patch["auto_freeze_enabled"] = bool(auto_freeze_enabled)

    # Write `users` FIRST inside the ACID transaction so concurrent preference updates
    # contend on WiredTiger's user document lock before touching `daily_activity_log`.
    if patch:
        db["users"].update_one({"id": user_id}, {"$set": patch}, session=session)
        user = user.model_copy(update=patch)

    if expired_boundary_date is not None:
        db["daily_activity_log"].update_one(
            {"user_id": user_id, "local_date": expired_boundary_date},
            {"$addToSet": {"activity_refs": EXPIRED_TZ_BOUNDARY_REF}},
            session=session,
        )
        for row in logs:
            if row.get("local_date") == expired_boundary_date:
                refs = list(row.get("activity_refs") or [])
                if EXPIRED_TZ_BOUNDARY_REF not in refs:
                    refs.append(EXPIRED_TZ_BOUNDARY_REF)
                    row["activity_refs"] = refs

    if stale_pending_date is not None:
        db["daily_activity_log"].delete_one(
            {
                "user_id": user_id,
                "local_date": stale_pending_date,
                "qualified": False,
                "freeze_applied": False,
            },
            session=session,
        )
        logs = [r for r in logs if r.get("local_date") != stale_pending_date]

    if pending_doc_to_insert is not None:
        db["daily_activity_log"].insert_one(pending_doc_to_insert.model_dump(), session=session)
        logs.insert(0, pending_doc_to_insert.model_dump())

    return evaluate_streak_status(user, logs, now_utc=now)


def update_user_streak_preferences(
    db: Database[dict[str, Any]],
    *,
    user_id: int,
    timezone_name: str | None = None,
    auto_detected: bool = False,
    auto_freeze_enabled: bool | None = None,
    now_utc: datetime | None = None,
    max_duplicate_retries: int = 5,
) -> StreakStatus:
    """Standalone concurrency-safe transactional wrapper around `update_user_streak_preferences_in_session`."""
    for attempt in range(max_duplicate_retries + 1):
        try:
            return run_in_transaction(
                db,
                lambda sess: update_user_streak_preferences_in_session(
                    db,
                    sess,
                    user_id=user_id,
                    timezone_name=timezone_name,
                    auto_detected=auto_detected,
                    auto_freeze_enabled=auto_freeze_enabled,
                    now_utc=now_utc,
                ),
            )
        except DuplicateKeyError:
            if attempt >= max_duplicate_retries:
                raise
    raise RuntimeError("Unreachable retry loop exit in update_user_streak_preferences.")
