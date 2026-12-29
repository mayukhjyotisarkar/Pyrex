"""Authoritative transactional XP ledger, anti-farming caps, and reconciliation engine.

Design invariants:
1. `xp_transactions` is the single source of truth for every XP balance mutation.
2. `users.xp` is a cached balance derived strictly from `SUM(xp_transactions.amount)`
   and updated atomically inside the SAME MongoDB multi-document ACID transaction.
3. Every reward uses a deterministic, globally unique `idempotency_key` enforced by
   the unique index `uq_xp_tx_idempotency` on `xp_transactions`.
4. Anti-farming policies:
   - Signup `welcome` XP is excluded from Weekly Leagues (`counts_for_weekly=False`).
   - Repeatable chapter quizzes (`source="quiz"`) grant 100% XP for quizzes 1–2/UTC day,
     50% XP for quizzes 3–4/UTC day, and 0 XP (with notice) for quiz 5+/UTC day.
   - Beyond 600 weekly-eligible XP/UTC day, legitimate XP rewards scale smoothly with
     bracketed diminishing returns (50% for 601–900, 25% for 901–1200, 10% above 1200,
     minimum 1 XP whenever raw XP > 0) rather than halting rewards completely.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import hashlib
import json
from typing import Any, Callable, TypeVar

from pymongo import ASCENDING, DESCENDING, ReadPreference, ReturnDocument
from pymongo.client_session import ClientSession
from pymongo.database import Database
from pymongo.errors import DuplicateKeyError
from pymongo.read_concern import ReadConcern
from pymongo.write_concern import WriteConcern

from database import get_next_sequence
from game_data import ACHIEVEMENTS_CATALOG, compute_level_info
from models import UserAchievementDoc, UserDoc, XPTransactionDoc
from schemas import AchievementOut

T = TypeVar("T")

# ---------------------------------------------------------------------------
# Anti-Farming & Reward Policy Constants
# ---------------------------------------------------------------------------

CHAPTER_QUIZ_FULL_XP_LIMIT = 2
CHAPTER_QUIZ_HALF_XP_LIMIT = 4

DAILY_SOFT_CAP_XP = 600
# Ordered (upper_bound_exclusive_of_credited_daily_xp, multiplier) brackets.
# `None` denotes the open-ended top bracket (> 1200 daily weekly-eligible XP).
DAILY_DIMINISHING_BRACKETS: tuple[tuple[int | None, float], ...] = (
    (600, 1.0),
    (900, 0.5),
    (1200, 0.25),
    (None, 0.10),
)

VALID_XP_SOURCES: frozenset[str] = frozenset(
    {
        "lesson",
        "quiz",
        "assessment",
        "event",
        "welcome",
        "achievement",
        "coding_challenge",
        "revision_quest",
        "daily_quest",
        "milestone_bonus",
        "migration_reconcile",
        "admin_adjustment",
    }
)

NON_WEEKLY_DEFAULT_SOURCES: frozenset[str] = frozenset(
    {"welcome", "migration_reconcile", "admin_adjustment"}
)


# ---------------------------------------------------------------------------
# Time-Period Key Helpers (UTC)
# ---------------------------------------------------------------------------


def ensure_utc(dt: datetime | None = None) -> datetime:
    if dt is None:
        return datetime.now(timezone.utc)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def compute_week_key(dt: datetime | None = None) -> str:
    """Return ISO-8601 UTC week key such as '2026-W53'."""
    utc_dt = ensure_utc(dt)
    iso = utc_dt.isocalendar()
    return f"{iso.year}-W{iso.week:02d}"


def compute_day_key(dt: datetime | None = None) -> str:
    """Return UTC calendar date key such as '2026-12-29'."""
    return ensure_utc(dt).strftime("%Y-%m-%d")


# ---------------------------------------------------------------------------
# MongoDB Multi-Document ACID Transaction Runner
# ---------------------------------------------------------------------------


def run_in_transaction(
    db: Database[dict[str, Any]],
    callback: Callable[[ClientSession], T],
    *,
    max_commit_time_ms: int = 10_000,
) -> T:
    """Execute `callback(session)` inside a MongoDB multi-document ACID transaction.

    Uses `ReadConcern("snapshot")`, `WriteConcern("majority")`, `ReadPreference.PRIMARY`,
    and a bounded `max_commit_time_ms`. PyMongo's `with_transaction` automatically retries
    transient WriteConflict and commit errors.
    """
    with db.client.start_session() as session:
        return session.with_transaction(
            callback,
            read_concern=ReadConcern("snapshot"),
            write_concern=WriteConcern("majority"),
            read_preference=ReadPreference.PRIMARY,
            max_commit_time_ms=max_commit_time_ms,
        )


# ---------------------------------------------------------------------------
# Anti-Farming Calculations (Pure, Deterministic, Unit-Testable)
# ---------------------------------------------------------------------------


def compute_bracketed_diminished_xp(
    raw_amount: int,
    daily_xp_before: int,
) -> tuple[int, float, bool]:
    """Apply smooth bracketed diminishing returns above the 600 weekly-eligible XP/day soft cap.

    Returns `(awarded_xp, effective_multiplier, was_diminished)`.
    Legitimate positive XP rewards always yield at least `1 XP` so learning rewards never halt.
    """
    if raw_amount <= 0:
        return 0, 1.0, False

    remaining_raw = float(raw_amount)
    credited_pos = max(0.0, float(daily_xp_before))
    awarded_float = 0.0

    for upper_bound, rate in DAILY_DIMINISHING_BRACKETS:
        if remaining_raw <= 0:
            break
        if upper_bound is None:
            awarded_float += remaining_raw * rate
            credited_pos += remaining_raw * rate
            remaining_raw = 0.0
            break
        if credited_pos >= upper_bound:
            continue

        credited_room = upper_bound - credited_pos
        max_raw_for_bracket = credited_room / rate
        used_raw = min(remaining_raw, max_raw_for_bracket)
        awarded_float += used_raw * rate
        credited_pos += used_raw * rate
        remaining_raw -= used_raw

    awarded = max(1, int(round(awarded_float)))
    effective_multiplier = round(awarded / raw_amount, 4)
    was_diminished = awarded < raw_amount
    return awarded, effective_multiplier, was_diminished


def compute_chapter_quiz_quota(
    raw_amount: int,
    prior_rewarded_quizzes_today: int,
) -> tuple[int, float, str | None]:
    """Apply per-UTC-day chapter quiz anti-farming tiering (1–2: 100%, 3–4: 50%, 5+: 0 XP).

    Returns `(adjusted_raw_amount, quiz_multiplier, notice_if_any)`.
    """
    if raw_amount <= 0:
        return 0, 1.0, None
    if prior_rewarded_quizzes_today < CHAPTER_QUIZ_FULL_XP_LIMIT:
        return raw_amount, 1.0, None
    if prior_rewarded_quizzes_today < CHAPTER_QUIZ_HALF_XP_LIMIT:
        half_xp = max(1, int(round(raw_amount * 0.5)))
        attempt_num = prior_rewarded_quizzes_today + 1
        return (
            half_xp,
            0.5,
            f"Daily chapter quiz #{attempt_num}: 50% XP applied (quizzes 1–2 earn 100%, 3–4 earn 50%).",
        )
    return (
        0,
        0.0,
        "Daily chapter quiz XP cap reached (2 full-XP + 2 half-XP quizzes/day). "
        "Your quiz was still graded for practice — tackle new lessons or return tomorrow for fresh quiz XP!",
    )


# ---------------------------------------------------------------------------
# Transactional Achievement & Ledger Grant Results
# ---------------------------------------------------------------------------


@dataclass
class XPGrantResult:
    user: UserDoc
    xp_awarded: int
    raw_amount: int
    multiplier: float
    already_granted: bool = False
    capped: bool = False
    diminished: bool = False
    transaction_id: int | None = None
    idempotency_key: str = ""
    xp_cap_notice: str | None = None
    leveled_up: bool = False
    new_level: int = 1
    evolved: bool = False
    evolution_stage: int = 1
    mascot_stage: int = 1
    new_achievements: list[AchievementOut] = field(default_factory=list)


def grant_achievement_in_session(
    db: Database[dict[str, Any]],
    session: ClientSession,
    user_id: int,
    achievement_id: str,
) -> AchievementOut | None:
    """Idempotently grant an achievement inside an active MongoDB transaction.

    Checks existence BEFORE inserting so already-unlocked achievements never raise a
    DuplicateKeyError that would abort the surrounding MongoDB transaction.
    """
    meta = ACHIEVEMENTS_CATALOG.get(achievement_id)
    if not meta:
        return None
    existing = db["user_achievements"].find_one(
        {"user_id": user_id, "achievement_id": achievement_id},
        {"_id": 1},
        session=session,
    )
    if existing is not None:
        return None

    doc = UserAchievementDoc(
        user_id=user_id,
        achievement_id=meta["id"],
        title=meta["title"],
        description=meta["description"],
        icon=meta["icon"],
    )
    db["user_achievements"].insert_one(doc.model_dump(), session=session)
    return AchievementOut(
        id=doc.achievement_id,
        title=doc.title,
        description=doc.description,
        icon=doc.icon,
        unlocked=True,
        unlocked_at=doc.unlocked_at,
    )


def get_daily_xp_stats(
    db: Database[dict[str, Any]],
    user_id: int,
    *,
    day_key: str | None = None,
    session: ClientSession | None = None,
) -> dict[str, int]:
    """Return today's weekly-eligible XP earned and rewarded chapter quiz count for `user_id`."""
    dkey = day_key or compute_day_key()
    pipeline = [
        {
            "$match": {
                "user_id": user_id,
                "day_key": dkey,
                "amount": {"$gt": 0},
            }
        },
        {
            "$group": {
                "_id": None,
                "weekly_eligible_xp": {
                    "$sum": {
                        "$cond": [{"$ne": ["$counts_for_weekly", False]}, "$amount", 0]
                    }
                },
                "rewarded_chapter_quizzes": {
                    "$sum": {"$cond": [{"$eq": ["$source", "quiz"]}, 1, 0]}
                },
            }
        },
    ]
    rows = list(db["xp_transactions"].aggregate(pipeline, session=session))
    if not rows:
        return {"weekly_eligible_xp": 0, "rewarded_chapter_quizzes": 0}
    return {
        "weekly_eligible_xp": int(rows[0].get("weekly_eligible_xp", 0)),
        "rewarded_chapter_quizzes": int(rows[0].get("rewarded_chapter_quizzes", 0)),
    }


def grant_xp_in_session(
    db: Database[dict[str, Any]],
    session: ClientSession,
    *,
    user_id: int,
    raw_amount: int,
    source: str,
    reference_id: str,
    idempotency_key: str,
    description: str,
    counts_for_weekly: bool | None = None,
    apply_daily_cap: bool = True,
    apply_chapter_quiz_limit: bool = False,
    created_at: datetime | None = None,
    metadata: dict[str, Any] | None = None,
    tx_id_holder: list[int] | None = None,
) -> XPGrantResult:
    """Atomically record an XP ledger entry and update the cached `users.xp` balance.

    Must be called inside an active MongoDB multi-document transaction (`session`).
    - If `idempotency_key` already exists, makes ZERO mutations and returns `already_granted=True`.
    - Enforces chapter-quiz daily limits and 600 XP/day diminishing returns when enabled.
    - Updates `users.xp`, `users.xp_version`, `users.last_xp_at`, and XP-based achievements
      (`evolution_2`, `mascot_awakened`) within the same atomic commit.
    """
    if source not in VALID_XP_SOURCES:
        raise ValueError(f"Unsupported XP source: {source!r}")
    clean_key = idempotency_key.strip()
    if not clean_key:
        raise ValueError("idempotency_key must be a non-empty string.")

    user_raw = db["users"].find_one({"id": user_id}, session=session)
    if user_raw is None:
        raise ValueError(f"User {user_id} not found while granting XP.")
    user = UserDoc.model_validate(user_raw)
    prev_info = compute_level_info(user.xp)

    # Check idempotency inside snapshot transaction BEFORE inserting
    existing_tx = db["xp_transactions"].find_one(
        {"idempotency_key": clean_key},
        session=session,
    )
    if existing_tx is not None:
        return XPGrantResult(
            user=user,
            xp_awarded=0,
            raw_amount=int(existing_tx.get("raw_amount", existing_tx.get("amount", 0))),
            multiplier=float(existing_tx.get("multiplier", 1.0)),
            already_granted=True,
            transaction_id=int(existing_tx["id"]),
            idempotency_key=clean_key,
            leveled_up=False,
            new_level=prev_info["character_level"],
            evolved=False,
            evolution_stage=prev_info["evolution_stage"],
            mascot_stage=prev_info["mascot_stage"],
        )

    now = ensure_utc(created_at)
    dkey = compute_day_key(now)
    wkey = compute_week_key(now)
    is_weekly = (
        counts_for_weekly
        if counts_for_weekly is not None
        else (source not in NON_WEEKLY_DEFAULT_SOURCES)
    )

    notices: list[str] = []
    meta_out: dict[str, Any] = dict(metadata or {})
    working_amount = int(raw_amount)
    capped = False
    diminished = False
    effective_multiplier = 1.0

    if working_amount > 0 and (apply_chapter_quiz_limit or (apply_daily_cap and is_weekly)):
        daily_stats = get_daily_xp_stats(db, user_id, day_key=dkey, session=session)
        daily_xp_before = daily_stats["weekly_eligible_xp"]
        prior_quizzes = daily_stats["rewarded_chapter_quizzes"]
        meta_out["daily_xp_before"] = daily_xp_before

        if apply_chapter_quiz_limit and source == "quiz":
            meta_out["quiz_attempt_today"] = prior_quizzes + 1
            working_amount, q_mult, q_notice = compute_chapter_quiz_quota(
                working_amount, prior_quizzes
            )
            if q_notice:
                notices.append(q_notice)
            if working_amount == 0:
                capped = True
                effective_multiplier = 0.0
                meta_out["cap_reason"] = "chapter_quiz_daily_limit"
            elif q_mult < 1.0:
                diminished = True

        if working_amount > 0 and apply_daily_cap and is_weekly:
            awarded_after_cap, cap_mult, was_dim = compute_bracketed_diminished_xp(
                working_amount, daily_xp_before
            )
            if was_dim:
                diminished = True
                pct = max(10, int(round(cap_mult * 100)))
                notices.append(
                    f"Daily soft cap ({DAILY_SOFT_CAP_XP} weekly XP) active — "
                    f"diminishing returns applied (~{pct}% XP) so you still earn XP while keeping weekly leagues fair."
                )
                meta_out["cap_reason"] = (
                    "chapter_quiz_and_daily_soft_cap"
                    if meta_out.get("quiz_attempt_today", 0) > CHAPTER_QUIZ_FULL_XP_LIMIT
                    else "daily_soft_cap_diminishing"
                )
            working_amount = awarded_after_cap

        if raw_amount > 0:
            effective_multiplier = round(working_amount / raw_amount, 4)

    xp_cap_notice = " ".join(notices) if notices else None

    # No ledger entry for 0-XP grants (e.g., capped 5th+ quiz or 0-reward submissions)
    if working_amount == 0:
        return XPGrantResult(
            user=user,
            xp_awarded=0,
            raw_amount=raw_amount,
            multiplier=effective_multiplier,
            already_granted=False,
            capped=capped,
            diminished=diminished,
            transaction_id=None,
            idempotency_key=clean_key,
            xp_cap_notice=xp_cap_notice,
            leveled_up=False,
            new_level=prev_info["character_level"],
            evolved=False,
            evolution_stage=prev_info["evolution_stage"],
            mascot_stage=prev_info["mascot_stage"],
        )

    # Allocate monotonic sequence ID outside transaction lock scope (reused cleanly across tx retries)
    if tx_id_holder is not None:
        if not tx_id_holder:
            tx_id_holder.append(get_next_sequence(db, "xp_transactions"))
        tx_id = tx_id_holder[0]
    else:
        tx_id = get_next_sequence(db, "xp_transactions")

    tx_doc = XPTransactionDoc(
        id=tx_id,
        user_id=user_id,
        amount=working_amount,
        raw_amount=raw_amount,
        multiplier=effective_multiplier,
        source=source,
        reference_id=reference_id,
        idempotency_key=clean_key,
        counts_for_weekly=is_weekly,
        week_key=wkey,
        day_key=dkey,
        description=description,
        metadata=meta_out,
        created_at=now,
    )
    db["xp_transactions"].insert_one(tx_doc.model_dump(), session=session)

    user_update: dict[str, Any] = {
        "$inc": {"xp": working_amount, "xp_version": 1},
    }
    if working_amount > 0:
        user_update["$max"] = {"last_xp_at": now}

    updated_raw = db["users"].find_one_and_update(
        {"id": user_id},
        user_update,
        return_document=ReturnDocument.AFTER,
        session=session,
    )
    if updated_raw is None:
        raise RuntimeError(f"Failed to update cached XP balance for user {user_id}.")
    updated_user = UserDoc.model_validate(updated_raw)

    new_info = compute_level_info(updated_user.xp)
    new_achievements: list[AchievementOut] = []

    if new_info["evolution_stage"] >= 2:
        ach = grant_achievement_in_session(db, session, user_id, "evolution_2")
        if ach:
            new_achievements.append(ach)

    if new_info["mascot_stage"] >= 2:
        ach = grant_achievement_in_session(db, session, user_id, "mascot_awakened")
        if ach:
            new_achievements.append(ach)

    return XPGrantResult(
        user=updated_user,
        xp_awarded=working_amount,
        raw_amount=raw_amount,
        multiplier=effective_multiplier,
        already_granted=False,
        capped=capped,
        diminished=diminished,
        transaction_id=tx_id,
        idempotency_key=clean_key,
        xp_cap_notice=xp_cap_notice,
        leveled_up=new_info["character_level"] > prev_info["character_level"],
        new_level=new_info["character_level"],
        evolved=new_info["evolution_stage"] > prev_info["evolution_stage"],
        evolution_stage=new_info["evolution_stage"],
        mascot_stage=new_info["mascot_stage"],
        new_achievements=new_achievements,
    )


def grant_xp(
    db: Database[dict[str, Any]],
    *,
    user_id: int,
    raw_amount: int,
    source: str,
    reference_id: str,
    idempotency_key: str,
    description: str,
    counts_for_weekly: bool | None = None,
    apply_daily_cap: bool = True,
    apply_chapter_quiz_limit: bool = False,
    created_at: datetime | None = None,
    metadata: dict[str, Any] | None = None,
) -> XPGrantResult:
    """Standalone transactional wrapper around `grant_xp_in_session`."""
    tx_id_holder: list[int] = []

    def _op(sess: ClientSession) -> XPGrantResult:
        return grant_xp_in_session(
            db,
            sess,
            user_id=user_id,
            raw_amount=raw_amount,
            source=source,
            reference_id=reference_id,
            idempotency_key=idempotency_key,
            description=description,
            counts_for_weekly=counts_for_weekly,
            apply_daily_cap=apply_daily_cap,
            apply_chapter_quiz_limit=apply_chapter_quiz_limit,
            created_at=created_at,
            metadata=metadata,
            tx_id_holder=tx_id_holder,
        )

    try:
        return run_in_transaction(db, _op)
    except DuplicateKeyError:
        # Concurrent race already committed this exact idempotency_key
        existing_tx = db["xp_transactions"].find_one({"idempotency_key": idempotency_key.strip()})
        fresh_user = UserDoc.model_validate(db["users"].find_one({"id": user_id}))
        info = compute_level_info(fresh_user.xp)
        return XPGrantResult(
            user=fresh_user,
            xp_awarded=0,
            raw_amount=int(existing_tx.get("raw_amount", raw_amount)) if existing_tx else raw_amount,
            multiplier=float(existing_tx.get("multiplier", 1.0)) if existing_tx else 1.0,
            already_granted=True,
            transaction_id=int(existing_tx["id"]) if existing_tx else None,
            idempotency_key=idempotency_key.strip(),
            leveled_up=False,
            new_level=info["character_level"],
            evolved=False,
            evolution_stage=info["evolution_stage"],
            mascot_stage=info["mascot_stage"],
        )


# ---------------------------------------------------------------------------
# HTTP Request Idempotency Snapshot Helpers (with SHA-256 Payload Verification)
# ---------------------------------------------------------------------------


class IdempotencyConflictError(Exception):
    """Raised when an Idempotency-Key is reused with a different request payload."""


def compute_request_hash(payload: Any) -> str:
    """Return deterministic SHA-256 hex digest of a JSON-serializable request payload."""
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def load_idempotency_response(
    db: Database[dict[str, Any]],
    *,
    user_id: int,
    endpoint: str,
    key: str | None,
    request_hash: str | None = None,
    session: ClientSession | None = None,
) -> dict[str, Any] | None:
    """Return previously committed response payload for `(user_id, endpoint, key)` if present.

    Raises `IdempotencyConflictError` if the key was previously committed with a different
    `request_hash`.
    """
    clean = (key or "").strip()
    if not clean:
        return None
    doc = db["idempotency_records"].find_one(
        {"user_id": user_id, "endpoint": endpoint, "key": clean},
        {"_id": 0, "response_body": 1, "request_hash": 1},
        session=session,
    )
    if doc is None:
        return None
    stored_hash = doc.get("request_hash")
    if request_hash is not None and stored_hash and stored_hash != request_hash:
        raise IdempotencyConflictError(
            "Idempotency-Key was already used with a different request payload."
        )
    return doc.get("response_body")


def save_idempotency_response_in_session(
    db: Database[dict[str, Any]],
    session: ClientSession,
    *,
    user_id: int,
    endpoint: str,
    key: str | None,
    request_hash: str,
    response_body: dict[str, Any],
) -> None:
    """Persist HTTP idempotency response snapshot & SHA-256 request hash inside the same ACID transaction."""
    clean = (key or "").strip()
    if not clean:
        return
    existing = db["idempotency_records"].find_one(
        {"user_id": user_id, "endpoint": endpoint, "key": clean},
        {"_id": 1, "request_hash": 1},
        session=session,
    )
    if existing is not None:
        stored_hash = existing.get("request_hash")
        if stored_hash and stored_hash != request_hash:
            raise IdempotencyConflictError(
                "Idempotency-Key was already used with a different request payload."
            )
        return
    db["idempotency_records"].insert_one(
        {
            "user_id": user_id,
            "endpoint": endpoint,
            "key": clean,
            "request_hash": request_hash,
            "response_body": response_body,
            "created_at": datetime.now(timezone.utc),
        },
        session=session,
    )


def execute_submit_transaction(
    db: Database[dict[str, Any]],
    tx_callback: Callable[[ClientSession], T],
    *,
    user_id: int | None,
    endpoint: str,
    idempotency_key: str | None,
    request_hash: str | None,
    response_validator: Callable[[dict[str, Any]], T],
    tx_id_holder: list[int] | None = None,
    quest_tx_id_holders: dict[str, list[int]] | None = None,
    max_duplicate_retries: int = 1,
) -> T:
    """Run an HTTP submit transaction while gracefully resolving snapshot DuplicateKeyError races.

    When a competing transaction commits between snapshot read and insert, MongoDB rolls back
    the aborted transaction atomically and raises `DuplicateKeyError`. Rather than leaking an
    unhandled HTTP 500, this helper:
      1. Checks `idempotency_records` (returning cached 200 on hash match, or raising
         `IdempotencyConflictError` -> HTTP 409 on payload mismatch).
      2. Retries once with a fresh snapshot so the callback observes the committed state cleanly
         (e.g., returning `repeat_practice` 200 for parallel distinct sessions on one lesson, or
         raising `PermissionError("ALREADY_SUBMITTED")` -> HTTP 409 for duplicate session claims).
      3. Maps any persistent duplicate race to `PermissionError("CONCURRENT_DUPLICATE_SUBMISSION")`.
    """
    for attempt in range(max_duplicate_retries + 1):
        try:
            return run_in_transaction(db, tx_callback)
        except DuplicateKeyError as exc:
            if user_id is not None and idempotency_key:
                cached = load_idempotency_response(
                    db,
                    user_id=user_id,
                    endpoint=endpoint,
                    key=idempotency_key,
                    request_hash=request_hash,
                )
                if cached is not None:
                    return response_validator(cached)
            if tx_id_holder is not None:
                tx_id_holder.clear()
            if quest_tx_id_holders is not None:
                quest_tx_id_holders.clear()
            if attempt < max_duplicate_retries:
                continue
            raise PermissionError("CONCURRENT_DUPLICATE_SUBMISSION") from exc
    raise PermissionError("CONCURRENT_DUPLICATE_SUBMISSION")


# ---------------------------------------------------------------------------
# Ledger Integrity Audit & Reconciliation
# ---------------------------------------------------------------------------


def compute_ledger_sum(
    db: Database[dict[str, Any]],
    user_id: int,
    *,
    session: ClientSession | None = None,
) -> tuple[int, datetime | None]:
    """Return `(total_ledger_xp, latest_positive_xp_at)` for a user from `xp_transactions`."""
    rows = list(
        db["xp_transactions"].aggregate(
            [
                {"$match": {"user_id": user_id}},
                {
                    "$group": {
                        "_id": "$user_id",
                        "total_xp": {"$sum": "$amount"},
                        "last_xp_at": {
                            "$max": {
                                "$cond": [{"$gt": ["$amount", 0]}, "$created_at", None]
                            }
                        },
                    }
                },
            ],
            session=session,
        )
    )
    if not rows:
        return 0, None
    last_dt = rows[0].get("last_xp_at")
    return int(rows[0].get("total_xp", 0)), ensure_utc(last_dt) if last_dt else None


def verify_ledger_integrity(db: Database[dict[str, Any]]) -> dict[str, Any]:
    """Verify `users.xp == SUM(xp_transactions.amount)` and ledger metadata across all users."""
    ledger_totals: dict[int, int] = {}
    for row in db["xp_transactions"].aggregate(
        [{"$group": {"_id": "$user_id", "total": {"$sum": "$amount"}}}]
    ):
        ledger_totals[int(row["_id"])] = int(row["total"])

    drifts: list[dict[str, Any]] = []
    users_checked = 0
    for u in db["users"].find({}, {"_id": 0, "id": 1, "username": 1, "xp": 1, "last_xp_at": 1}):
        users_checked += 1
        uid = int(u["id"])
        cached = int(u.get("xp", 0))
        ledger_sum = ledger_totals.get(uid, 0)
        if cached != ledger_sum:
            drifts.append(
                {
                    "user_id": uid,
                    "username": u.get("username", ""),
                    "cached_xp": cached,
                    "ledger_sum": ledger_sum,
                    "diff": cached - ledger_sum,
                }
            )

    missing_keys = db["xp_transactions"].count_documents(
        {"$or": [{"idempotency_key": {"$exists": False}}, {"idempotency_key": ""}]}
    )
    missing_weekly_flag = db["xp_transactions"].count_documents(
        {"counts_for_weekly": {"$exists": False}}
    )
    missing_day_key = db["xp_transactions"].count_documents(
        {"$or": [{"day_key": {"$exists": False}}, {"day_key": ""}]}
    )

    return {
        "ok": len(drifts) == 0 and missing_keys == 0 and missing_weekly_flag == 0 and missing_day_key == 0,
        "users_checked": users_checked,
        "drifts": drifts,
        "missing_idempotency_keys": missing_keys,
        "missing_weekly_flag": missing_weekly_flag,
        "missing_day_key": missing_day_key,
    }


def reconcile_user_xp(
    db: Database[dict[str, Any]],
    user_id: int,
    *,
    mode: str = "ledger_truth",
) -> dict[str, Any]:
    """Reconcile a user's cached `users.xp` with `xp_transactions` atomically.

    - `mode="preserve_balance"` (initial migration): If `cached_xp > ledger_sum`, records an
      idempotent `migration_reconcile:{user_id}` ledger entry (`counts_for_weekly=False`)
      without modifying `users.xp` so existing user XP is preserved verbatim. If
      `ledger_sum > cached_xp`, raises `users.xp` to `ledger_sum`.
    - `mode="ledger_truth"` (ongoing audit): Sets `users.xp = SUM(xp_transactions.amount)`
      and updates `last_xp_at` from the authoritative ledger.
    """
    if mode not in ("preserve_balance", "ledger_truth"):
        raise ValueError("mode must be 'preserve_balance' or 'ledger_truth'")

    tx_id_holder: list[int] = []

    def _op(sess: ClientSession) -> dict[str, Any]:
        u_raw = db["users"].find_one({"id": user_id}, session=sess)
        if u_raw is None:
            raise ValueError(f"User {user_id} not found.")
        cached_xp = int(u_raw.get("xp", 0))
        ledger_sum, last_xp_at = compute_ledger_sum(db, user_id, session=sess)
        fallback_dt = ensure_utc(u_raw.get("created_at"))
        effective_last_xp = last_xp_at or fallback_dt

        diff = cached_xp - ledger_sum
        action = "unchanged"

        if mode == "preserve_balance":
            if diff > 0:
                reconcile_key = f"migration_reconcile:{user_id}"
                existing = db["xp_transactions"].find_one(
                    {"idempotency_key": reconcile_key}, session=sess
                )
                if existing is None:
                    if not tx_id_holder:
                        tx_id_holder.append(get_next_sequence(db, "xp_transactions"))
                    created_ts = fallback_dt
                    tx = XPTransactionDoc(
                        id=tx_id_holder[0],
                        user_id=user_id,
                        amount=diff,
                        raw_amount=diff,
                        multiplier=1.0,
                        source="migration_reconcile",
                        reference_id=f"user:{user_id}",
                        idempotency_key=reconcile_key,
                        counts_for_weekly=False,
                        week_key=compute_week_key(created_ts),
                        day_key=compute_day_key(created_ts),
                        description="Legacy pre-ledger XP balance reconciliation",
                        metadata={"cached_xp_before": cached_xp, "ledger_sum_before": ledger_sum},
                        created_at=created_ts,
                    )
                    db["xp_transactions"].insert_one(tx.model_dump(), session=sess)
                    action = "inserted_reconcile_tx"
                ledger_sum = cached_xp
            elif diff < 0:
                db["users"].update_one(
                    {"id": user_id},
                    {"$set": {"xp": ledger_sum}, "$inc": {"xp_version": 1}},
                    session=sess,
                )
                cached_xp = ledger_sum
                action = "raised_cached_balance"

            if u_raw.get("last_xp_at") is None:
                db["users"].update_one(
                    {"id": user_id},
                    {"$set": {"last_xp_at": effective_last_xp}},
                    session=sess,
                )
        else:
            if diff != 0 or u_raw.get("last_xp_at") is None:
                db["users"].update_one(
                    {"id": user_id},
                    {
                        "$set": {"xp": ledger_sum, "last_xp_at": effective_last_xp},
                        "$inc": {"xp_version": 1},
                    },
                    session=sess,
                )
                cached_xp = ledger_sum
                action = "synced_from_ledger"

        return {
            "user_id": user_id,
            "action": action,
            "cached_xp": cached_xp,
            "ledger_sum": ledger_sum,
            "diff_resolved": diff,
        }

    return run_in_transaction(db, _op)
