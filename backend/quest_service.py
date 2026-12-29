"""Server-authoritative Daily Quest engine with automatic Phase 1 XP ledger settlement (Phase 2C).

Design invariants:
1. Exactly 3 daily quests per user per local calendar day across 3 difficulty slots:
   - Slot 1 (Easy):   +25 raw XP
   - Slot 2 (Medium): +40 raw XP
   - Slot 3 (Hard):   +60 raw XP
   Maximum raw quest XP per local day: 125 XP.
2. Automatic XP settlement: completing a quest through verified server-side learning activity
   immediately settles the reward inside the SAME MongoDB ACID transaction via Phase 1's
   `xp_service.grant_xp_in_session(source="daily_quest", ...)` — never mutating `users.xp`
   directly and requiring no manual claim action.
3. Anti-circularity: `"daily_quest"` (and non-learning sources like `"welcome"`, `"achievement"`,
   `"milestone_bonus"`, `"migration_reconcile"`, `"admin_adjustment"`) can NEVER advance any
   quest's progress, and settling a quest never recursively triggers quest progress.
4. Timezone & DST correctness: quest local dates and next-local-midnight expirations derive
   strictly from server UTC converted via the user's validated IANA timezone. Neither westward
   nor eastward timezone switches can regenerate or duplicate daily quests.
5. Full history retention: expired and completed quests remain permanently in `user_daily_quests`
   (zero TTL deletion).
6. Curriculum-complete learners: eligibility checks filter out uncompletable new-lesson or
   milestone quests and always provide meaningful coding, debugging, output-prediction, quiz,
   revision, and XP alternatives across all 3 slots.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
import hashlib
import random
from typing import Any

from pymongo import ASCENDING, DESCENDING
from pymongo.client_session import ClientSession
from pymongo.database import Database
from pymongo.errors import DuplicateKeyError

from game_data import compute_level_info
from models import ModuleDoc, UserDailyQuestDoc, UserDoc
from progression_service import compute_unlocked_module_ids
from schemas import AchievementOut
from streak_service import local_date_for, next_local_midnight_utc, resolve_user_timezone
from xp_service import (
    ensure_utc,
    grant_achievement_in_session,
    grant_xp_in_session,
    run_in_transaction,
)

# ---------------------------------------------------------------------------
# Policy Constants
# ---------------------------------------------------------------------------

QUEST_SLOTS: tuple[int, int, int] = (1, 2, 3)
SLOT_REWARD_MAP: dict[int, tuple[str, int]] = {
    1: ("easy", 25),
    2: ("medium", 40),
    3: ("hard", 60),
}
MAX_DAILY_RAW_QUEST_XP = 125  # 25 + 40 + 60
QUEST_SEED_VERSION = "pyrex_dq_v1"

# Strict allowlist of XP sources eligible to advance `earn_xp_*` quests.
# Explicitly excludes `daily_quest`, `welcome`, `achievement`, `milestone_bonus`,
# `migration_reconcile`, and `admin_adjustment` so quests can never self-feed!
LEGITIMATE_QUEST_XP_SOURCES: frozenset[str] = frozenset(
    {
        "lesson",
        "quiz",
        "assessment",
        "event",
        "coding_challenge",
        "revision_quest",
    }
)

VALID_QUEST_ACTIVITY_TYPES: frozenset[str] = frozenset(
    {"lesson", "quiz", "assessment", "event", "code_practice"}
)


# ---------------------------------------------------------------------------
# Quest Template Catalog & Eligibility Rules
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class QuestTemplate:
    template_id: str
    slot: int
    difficulty: str
    xp_reward: int
    category: str
    title: str
    description: str
    target: int
    conflict_groups: frozenset[str] = frozenset()


@dataclass(frozen=True)
class LearnerEligibility:
    unlocked_modules_count: int
    uncompleted_unlocked_lessons: int
    uncompleted_unlocked_milestones: int
    completed_lessons_count: int
    live_events_count: int


QUEST_TEMPLATES: tuple[QuestTemplate, ...] = (
    # -------------------- Slot 1: Easy (+25 XP) --------------------
    QuestTemplate(
        template_id="complete_lesson_1",
        slot=1,
        difficulty="easy",
        xp_reward=25,
        category="lesson",
        title="Complete 1 New Lesson",
        description="Finish any uncompleted lesson in an unlocked chapter.",
        target=1,
        conflict_groups=frozenset({"lesson"}),
    ),
    QuestTemplate(
        template_id="earn_xp_50",
        slot=1,
        difficulty="easy",
        xp_reward=25,
        category="xp",
        title="Earn 50 Learning XP",
        description="Earn 50 XP from lessons, chapter quizzes, assessments, or arena events.",
        target=50,
        conflict_groups=frozenset({"xp"}),
    ),
    QuestTemplate(
        template_id="pass_quiz_80",
        slot=1,
        difficulty="easy",
        xp_reward=25,
        category="quiz",
        title="Sharp Scholar (≥80% Quiz)",
        description="Pass a 3+ question chapter quiz with at least 80% accuracy.",
        target=1,
        conflict_groups=frozenset({"quiz"}),
    ),
    QuestTemplate(
        template_id="practice_review_1",
        slot=1,
        difficulty="easy",
        xp_reward=25,
        category="practice",
        title="Revise 1 Completed Lesson",
        description="Revisit and solve a completed Python lesson to reinforce mastery.",
        target=1,
        conflict_groups=frozenset({"practice"}),
    ),
    # -------------------- Slot 2: Medium (+40 XP) --------------------
    QuestTemplate(
        template_id="solve_code_2",
        slot=2,
        difficulty="medium",
        xp_reward=40,
        category="code",
        title="Solve 2 Coding Challenges",
        description="Pass 2 distinct Python coding exercises across lessons, quizzes, or events.",
        target=2,
        conflict_groups=frozenset({"code", "code_mastery"}),
    ),
    QuestTemplate(
        template_id="debug_code_2",
        slot=2,
        difficulty="medium",
        xp_reward=40,
        category="debug",
        title="Fix 2 Debugging Challenges",
        description="Identify and fix bugs in 2 distinct Python debugging exercises.",
        target=2,
        conflict_groups=frozenset({"debug", "code_mastery"}),
    ),
    QuestTemplate(
        template_id="trace_output_3",
        slot=2,
        difficulty="medium",
        xp_reward=40,
        category="trace",
        title="Predict 3 Program Outputs",
        description="Correctly solve 3 distinct output-prediction challenges.",
        target=3,
        conflict_groups=frozenset({"trace"}),
    ),
    QuestTemplate(
        template_id="complete_lesson_2",
        slot=2,
        difficulty="medium",
        xp_reward=40,
        category="lesson",
        title="Complete 2 New Lessons",
        description="Clear 2 distinct uncompleted lessons in your unlocked chapters.",
        target=2,
        conflict_groups=frozenset({"lesson"}),
    ),
    # -------------------- Slot 3: Hard (+60 XP) --------------------
    QuestTemplate(
        template_id="conquer_milestone_1",
        slot=3,
        difficulty="hard",
        xp_reward=60,
        category="milestone",
        title="Conquer a Star Milestone",
        description="Complete a Star Milestone lesson to advance your chapter progression.",
        target=1,
        conflict_groups=frozenset({"milestone"}),
    ),
    QuestTemplate(
        template_id="ace_quiz_100",
        slot=3,
        difficulty="hard",
        xp_reward=60,
        category="quiz",
        title="Flawless Chapter Quiz (100%)",
        description="Score 100% on a 3+ question chapter quiz.",
        target=1,
        conflict_groups=frozenset({"quiz"}),
    ),
    QuestTemplate(
        template_id="earn_xp_120",
        slot=3,
        difficulty="hard",
        xp_reward=60,
        category="xp",
        title="Earn 120 Learning XP",
        description="Earn 120 XP from lessons, chapter quizzes, assessments, or arena events.",
        target=120,
        conflict_groups=frozenset({"xp"}),
    ),
    QuestTemplate(
        template_id="arena_score_60",
        slot=3,
        difficulty="hard",
        xp_reward=60,
        category="event",
        title="Arena Contender (≥60%)",
        description="Complete a live Arena event before timeout with at least 60% accuracy.",
        target=1,
        conflict_groups=frozenset({"event"}),
    ),
    QuestTemplate(
        template_id="practice_review_2",
        slot=3,
        difficulty="hard",
        xp_reward=60,
        category="practice",
        title="Mastery Revision (2 Lessons)",
        description="Revisit and solve 2 distinct completed lessons to sharpen retention.",
        target=2,
        conflict_groups=frozenset({"practice"}),
    ),
    QuestTemplate(
        template_id="solve_code_debug_3",
        slot=3,
        difficulty="hard",
        xp_reward=60,
        category="code_mastery",
        title="Code & Debug Mastery (3)",
        description="Solve 3 distinct Python coding or debugging challenges today.",
        target=3,
        conflict_groups=frozenset({"code_mastery"}),
    ),
)

QUEST_TEMPLATE_BY_ID: dict[str, QuestTemplate] = {t.template_id: t for t in QUEST_TEMPLATES}
TEMPLATES_BY_SLOT: dict[int, tuple[QuestTemplate, ...]] = {
    slot: tuple(t for t in QUEST_TEMPLATES if t.slot == slot) for slot in QUEST_SLOTS
}


# ---------------------------------------------------------------------------
# Event & Result Data Structures
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class QuestActivityEvent:
    """Server-verified learning activity passed into `record_quest_progress_in_session`."""

    activity_type: str  # lesson | quiz | assessment | event | code_practice
    activity_ref: str
    passed: bool = True
    first_completion: bool = False
    is_milestone: bool = False
    lesson_id: int | None = None
    total_questions: int = 0
    correct_count: int = 0
    timed_out: bool = False
    question_results: tuple[dict[str, Any], ...] = ()
    xp_earned: int = 0
    xp_source: str = ""
    xp_transaction_id: int | None = None


@dataclass
class QuestProgressDelta:
    quest_id: str
    slot: int
    template_id: str
    difficulty: str
    title: str
    progress_before: int
    progress_after: int
    target: int
    just_completed: bool
    raw_xp_reward: int
    xp_awarded: int = 0
    xp_cap_notice: str | None = None
    xp_transaction_id: int | None = None
    already_settled: bool = False


@dataclass
class QuestProgressOutcome:
    user: UserDoc
    local_date: str
    timezone: str
    deltas: list[QuestProgressDelta] = field(default_factory=list)
    completed_quests: list[QuestProgressDelta] = field(default_factory=list)
    total_quest_xp_awarded: int = 0
    leveled_up: bool = False
    new_level: int = 1
    evolved: bool = False
    evolution_stage: int = 1
    mascot_stage: int = 1
    new_achievements: list[AchievementOut] = field(default_factory=list)


@dataclass
class DailyQuestsSnapshot:
    local_date: str
    timezone: str
    resets_at: datetime
    seconds_until_reset: int
    completed_count: int
    total_count: int
    total_raw_xp_possible: int
    total_xp_awarded: int
    quests: list[UserDailyQuestDoc] = field(default_factory=list)
    recent_expired: list[UserDailyQuestDoc] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Eligibility & Deterministic Selection Helpers
# ---------------------------------------------------------------------------


def ensure_question_hash(q: Any, *, scope_prefix: str = "") -> str:
    """Return a question's stored `question_hash` or a deterministic server-generated fallback hash.

    Ensures legacy/static event or lesson questions without a precomputed `question_hash`
    still participate cleanly and deterministically in daily quest deduplication.
    """
    existing = str(getattr(q, "question_hash", "") or "").strip()
    if existing:
        return existing
    qid = str(getattr(q, "id", "") or "")
    qtype = str(getattr(q, "question_type", "") or "").strip().lower()
    prompt = str(getattr(q, "prompt", "") or "").strip()
    return hashlib.sha256(f"{scope_prefix}:{qid}:{qtype}:{prompt}".encode("utf-8")).hexdigest()[:24]


def compute_learner_eligibility(
    db: Database[dict[str, Any]],
    user: UserDoc,
    *,
    session: ClientSession | None = None,
) -> LearnerEligibility:
    """Inspect curriculum state and completed lessons so impossible quests are never assigned."""
    modules = [
        ModuleDoc.model_validate(doc)
        for doc in db["modules"].find({}, session=session).sort("order_index", ASCENDING)
    ]
    completed_ids = {
        int(doc["lesson_id"])
        for doc in db["user_progress"].find(
            {"user_id": user.id, "completed": True},
            {"_id": 0, "lesson_id": 1},
            session=session,
        )
    }
    unlocked_ids = compute_unlocked_module_ids(modules, user, completed_ids)

    uncompleted_lessons = 0
    uncompleted_milestones = 0
    for mod in modules:
        if mod.id not in unlocked_ids:
            continue
        for lesson in mod.lessons:
            if lesson.id not in completed_ids:
                uncompleted_lessons += 1
                if lesson.is_milestone:
                    uncompleted_milestones += 1

    live_events_count = db["events"].count_documents({"status": "live"}, session=session)
    return LearnerEligibility(
        unlocked_modules_count=len(unlocked_ids),
        uncompleted_unlocked_lessons=uncompleted_lessons,
        uncompleted_unlocked_milestones=uncompleted_milestones,
        completed_lessons_count=len(completed_ids),
        live_events_count=live_events_count,
    )


def is_template_eligible(template: QuestTemplate, elig: LearnerEligibility) -> bool:
    """Return True iff `template` is genuinely completable given the learner's current state."""
    tid = template.template_id
    if tid == "complete_lesson_1":
        return elig.uncompleted_unlocked_lessons >= 1
    if tid == "complete_lesson_2":
        return elig.uncompleted_unlocked_lessons >= 2
    if tid == "conquer_milestone_1":
        return elig.uncompleted_unlocked_milestones >= 1
    if tid == "practice_review_1":
        return elig.completed_lessons_count >= 1
    if tid == "practice_review_2":
        return elig.completed_lessons_count >= 2
    if tid == "arena_score_60":
        return elig.live_events_count >= 1
    # Coding, debugging, output-prediction, chapter quiz, XP, and code_mastery quests are
    # always completable — including for learners who have finished 100% of curriculum lessons.
    return True


def _deterministic_slot_rng(user_id: int, local_date_iso: str, slot: int) -> random.Random:
    digest = hashlib.sha256(
        f"{user_id}:{local_date_iso}:{slot}:{QUEST_SEED_VERSION}".encode("utf-8")
    ).digest()
    seed_int = int.from_bytes(digest[:8], "big")
    return random.Random(seed_int)


def select_daily_quest_templates(
    *,
    user_id: int,
    local_date_iso: str,
    eligibility: LearnerEligibility,
    yesterday_template_ids: set[str] | None = None,
) -> list[QuestTemplate]:
    """Deterministically pick exactly 3 diverse, eligible templates (Slots 1, 2, 3).

    Guarantees:
    - Slot 1 = Easy (+25 XP), Slot 2 = Medium (+40 XP), Slot 3 = Hard (+60 XP) -> 125 XP max.
    - All 3 templates satisfy `is_template_eligible`.
    - Avoids repeating yesterday's templates whenever alternatives exist.
    - Avoids overlapping `conflict_groups` across slots on the same day.
    - Different learners on the same date receive varied combinations, while the same
      `(user_id, local_date_iso)` always yields identical picks.
    """
    yesterday = yesterday_template_ids or set()
    chosen: list[QuestTemplate] = []
    used_groups: set[str] = set()

    for slot in QUEST_SLOTS:
        eligible = [t for t in TEMPLATES_BY_SLOT[slot] if is_template_eligible(t, eligibility)]
        if not eligible:
            # Safety fallback (should never trigger given always-eligible templates in every slot)
            eligible = list(TEMPLATES_BY_SLOT[slot])

        # Filter out conflicting categories/groups first
        non_conflicting = [t for t in eligible if not (t.conflict_groups & used_groups)]
        pool = non_conflicting if non_conflicting else eligible

        # Prefer templates not assigned yesterday
        fresh_pool = [t for t in pool if t.template_id not in yesterday]
        final_pool = fresh_pool if fresh_pool else pool

        rng = _deterministic_slot_rng(user_id, local_date_iso, slot)
        picked = final_pool[rng.randrange(len(final_pool))]
        chosen.append(picked)
        used_groups.update(picked.conflict_groups)

    return chosen


# ---------------------------------------------------------------------------
# Expiration & Timezone-Safe Batch Resolution
# ---------------------------------------------------------------------------


def _expire_past_due_quests_in_session(
    db: Database[dict[str, Any]],
    session: ClientSession,
    *,
    user_id: int,
    now_utc: datetime,
) -> int:
    """Mark overdue `active` quests as `expired` without deleting any quest history."""
    res = db["user_daily_quests"].update_many(
        {
            "user_id": user_id,
            "status": "active",
            "expires_at": {"$lte": now_utc},
        },
        {"$set": {"status": "expired"}},
        session=session,
    )
    return int(res.modified_count)


def _load_latest_quest_batch(
    db: Database[dict[str, Any]],
    user_id: int,
    *,
    session: ClientSession | None = None,
) -> tuple[date | None, list[UserDailyQuestDoc]]:
    latest_doc = db["user_daily_quests"].find_one(
        {"user_id": user_id},
        {"_id": 0, "local_date": 1},
        sort=[("local_date", DESCENDING)],
        session=session,
    )
    if latest_doc is None:
        return None, []
    latest_iso = str(latest_doc["local_date"])
    rows = [
        UserDailyQuestDoc.model_validate(doc)
        for doc in db["user_daily_quests"]
        .find({"user_id": user_id, "local_date": latest_iso}, {"_id": 0}, session=session)
        .sort("slot", ASCENDING)
    ]
    return date.fromisoformat(latest_iso), rows


def ensure_daily_quests_in_session(
    db: Database[dict[str, Any]],
    session: ClientSession,
    *,
    user_id: int,
    now_utc: datetime | None = None,
) -> tuple[str, str, list[UserDailyQuestDoc]]:
    """Ensure the user's current daily quest batch (3 slots) exists inside an active transaction.

    Timezone-change anti-duplication rules:
    1. Marks any overdue active quests `status = "expired"` (preserving full history).
    2. If `computed_local_day <= latest_batch_date` (same day or westward timezone switch),
       returns the already-assigned batch for `latest_batch_date` without regenerating quests.
    3. If `computed_local_day > latest_batch_date` BUT the latest batch's `expires_at` has NOT
       passed yet (`now_utc < max_expires_at`, e.g., eastward timezone switch before the current
       daily window ends), continues serving that unexpired batch until it expires.
    4. Otherwise assigns 3 deterministic, eligible, diverse quests for `computed_local_day`
       anchored to `user.timezone` with `expires_at = next_local_midnight_utc(computed_local_day, tz)`.
    """
    user_raw = db["users"].find_one({"id": user_id}, session=session)
    if user_raw is None:
        raise ValueError(f"User {user_id} not found while loading daily quests.")
    user = UserDoc.model_validate(user_raw)

    now = ensure_utc(now_utc)
    tz_name, _ = resolve_user_timezone(user.timezone)
    computed_day = local_date_for(now, tz_name)

    _expire_past_due_quests_in_session(db, session, user_id=user_id, now_utc=now)

    latest_day, latest_batch = _load_latest_quest_batch(db, user_id, session=session)

    if latest_day is not None and len(latest_batch) == len(QUEST_SLOTS):
        # Westward or same-day guard: never mint duplicate quests for <= latest assigned date
        if computed_day <= latest_day:
            batch_tz = latest_batch[0].timezone or tz_name
            return latest_day.isoformat(), batch_tz, latest_batch
        # Eastward unexpired-window guard: never mint a second batch before current window ends
        batch_expires_at = max(ensure_utc(q.expires_at) for q in latest_batch)
        if now < batch_expires_at:
            batch_tz = latest_batch[0].timezone or tz_name
            return latest_day.isoformat(), batch_tz, latest_batch

    # Target day for fresh assignment (or completing a partial batch if ever needed)
    target_day = computed_day
    if latest_day is not None and computed_day <= latest_day:
        target_day = latest_day
    target_iso = target_day.isoformat()

    existing_for_target = {
        q.slot: q
        for q in (
            UserDailyQuestDoc.model_validate(doc)
            for doc in db["user_daily_quests"]
            .find({"user_id": user_id, "local_date": target_iso}, {"_id": 0}, session=session)
            .sort("slot", ASCENDING)
        )
    }
    if len(existing_for_target) == len(QUEST_SLOTS):
        ordered = [existing_for_target[s] for s in QUEST_SLOTS]
        return target_iso, ordered[0].timezone or tz_name, ordered

    # Gather yesterday's template IDs for anti-repetition
    yesterday_iso = (target_day - timedelta(days=1)).isoformat()
    yesterday_templates = {
        str(doc.get("template_id", ""))
        for doc in db["user_daily_quests"].find(
            {"user_id": user_id, "local_date": yesterday_iso},
            {"_id": 0, "template_id": 1},
            session=session,
        )
    }

    eligibility = compute_learner_eligibility(db, user, session=session)
    selected = select_daily_quest_templates(
        user_id=user_id,
        local_date_iso=target_iso,
        eligibility=eligibility,
        yesterday_template_ids=yesterday_templates,
    )
    expires_at = next_local_midnight_utc(target_day, tz_name)

    assigned_docs: list[UserDailyQuestDoc] = []
    for tmpl in selected:
        if tmpl.slot in existing_for_target:
            assigned_docs.append(existing_for_target[tmpl.slot])
            continue
        q_doc = UserDailyQuestDoc(
            quest_id=f"dq:{user_id}:{target_iso}:{tmpl.slot}",
            user_id=user_id,
            local_date=target_iso,
            timezone=tz_name,
            slot=tmpl.slot,
            template_id=tmpl.template_id,
            category=tmpl.category,
            difficulty=tmpl.difficulty,
            title=tmpl.title,
            description=tmpl.description,
            target=tmpl.target,
            progress=0,
            counted_refs=[],
            xp_reward=tmpl.xp_reward,
            xp_awarded=0,
            xp_cap_notice="",
            status="active",
            assigned_at=now,
            completed_at=None,
            expires_at=expires_at,
            xp_transaction_id=None,
        )
        db["user_daily_quests"].insert_one(q_doc.model_dump(), session=session)
        assigned_docs.append(q_doc)

    assigned_docs.sort(key=lambda q: q.slot)
    return target_iso, tz_name, assigned_docs


def get_or_assign_daily_quests(
    db: Database[dict[str, Any]],
    *,
    user_id: int,
    now_utc: datetime | None = None,
    include_recent_expired: bool = True,
    max_duplicate_retries: int = 5,
) -> DailyQuestsSnapshot:
    """Concurrency-safe entry point returning today's 3 quests and optional recent expired history."""
    now = ensure_utc(now_utc)

    def _op(sess: ClientSession) -> DailyQuestsSnapshot:
        local_date_iso, tz_name, quests = ensure_daily_quests_in_session(
            db, sess, user_id=user_id, now_utc=now
        )
        recent_expired: list[UserDailyQuestDoc] = []
        if include_recent_expired:
            prev_exp_doc = db["user_daily_quests"].find_one(
                {
                    "user_id": user_id,
                    "local_date": {"$lt": local_date_iso},
                    "status": "expired",
                },
                {"_id": 0, "local_date": 1},
                sort=[("local_date", DESCENDING)],
                session=sess,
            )
            if prev_exp_doc is not None:
                prev_date = str(prev_exp_doc["local_date"])
                recent_expired = [
                    UserDailyQuestDoc.model_validate(d)
                    for d in db["user_daily_quests"]
                    .find(
                        {"user_id": user_id, "local_date": prev_date, "status": "expired"},
                        {"_id": 0},
                        session=sess,
                    )
                    .sort("slot", ASCENDING)
                ]

        resets_at = (
            max(ensure_utc(q.expires_at) for q in quests)
            if quests
            else next_local_midnight_utc(date.fromisoformat(local_date_iso), tz_name)
        )
        seconds_left = max(0, int((resets_at - now).total_seconds()))
        return DailyQuestsSnapshot(
            local_date=local_date_iso,
            timezone=tz_name,
            resets_at=resets_at,
            seconds_until_reset=seconds_left,
            completed_count=sum(1 for q in quests if q.status == "completed"),
            total_count=len(quests),
            total_raw_xp_possible=sum(q.xp_reward for q in quests),
            total_xp_awarded=sum(q.xp_awarded for q in quests),
            quests=quests,
            recent_expired=recent_expired,
        )

    for attempt in range(max_duplicate_retries + 1):
        try:
            return run_in_transaction(db, _op)
        except DuplicateKeyError:
            if attempt >= max_duplicate_retries:
                raise
    raise RuntimeError("Unreachable retry loop exit in get_or_assign_daily_quests.")


# ---------------------------------------------------------------------------
# Pure Quest Progress Evaluation (Anti-Farming & Deduplication)
# ---------------------------------------------------------------------------


def _evaluate_quest_increment(
    quest: UserDailyQuestDoc,
    event: QuestActivityEvent,
) -> tuple[int, list[str]]:
    """Compute `(progress_delta, newly_counted_refs)` for `quest` given `event`.

    Strictly deduplicates every contributing unit against `quest.counted_refs` so
    replayed submissions, identical question hashes, or repeated lessons cannot inflate progress.
    """
    existing_refs = set(quest.counted_refs)
    tid = quest.template_id
    act = event.activity_type
    ref = (event.activity_ref or "").strip()

    if tid in ("complete_lesson_1", "complete_lesson_2"):
        if act == "lesson" and event.passed and event.first_completion:
            dedup = f"lesson:{event.lesson_id}" if event.lesson_id is not None else ref
            if dedup and dedup not in existing_refs:
                return 1, [dedup]
        return 0, []

    if tid == "conquer_milestone_1":
        if act == "lesson" and event.passed and event.first_completion and event.is_milestone:
            dedup = f"milestone:{event.lesson_id}" if event.lesson_id is not None else ref
            if dedup and dedup not in existing_refs:
                return 1, [dedup]
        return 0, []

    if tid in ("practice_review_1", "practice_review_2"):
        if act == "lesson" and event.passed and not event.first_completion:
            dedup = f"practice:{event.lesson_id}" if event.lesson_id is not None else ref
            if dedup and dedup not in existing_refs:
                return 1, [dedup]
        return 0, []

    if tid == "pass_quiz_80":
        if (
            act == "quiz"
            and event.passed
            and event.total_questions >= 3
            and (event.correct_count / event.total_questions) >= 0.8
        ):
            if ref and ref not in existing_refs:
                return 1, [ref]
        return 0, []

    if tid == "ace_quiz_100":
        if (
            act == "quiz"
            and event.passed
            and event.total_questions >= 3
            and event.correct_count == event.total_questions
        ):
            if ref and ref not in existing_refs:
                return 1, [ref]
        return 0, []

    if tid == "arena_score_60":
        if (
            act == "event"
            and not event.timed_out
            and event.total_questions > 0
            and (event.correct_count / event.total_questions) >= 0.6
        ):
            if ref and ref not in existing_refs:
                return 1, [ref]
        return 0, []

    if tid in ("solve_code_2", "debug_code_2", "trace_output_3", "solve_code_debug_3"):
        allowed_types: frozenset[str]
        if tid == "solve_code_2":
            allowed_types = frozenset({"code"})
        elif tid == "debug_code_2":
            allowed_types = frozenset({"debugging"})
        elif tid == "trace_output_3":
            allowed_types = frozenset({"output_prediction"})
        else:
            allowed_types = frozenset({"code", "debugging"})

        new_refs: list[str] = []
        seen_now = set(existing_refs)
        for item in event.question_results:
            if not bool(item.get("correct")):
                continue
            qtype = str(item.get("question_type", "")).strip().lower()
            qhash = str(item.get("question_hash", "")).strip()
            if qtype not in allowed_types or not qhash:
                continue
            qref = f"qhash:{qhash}"
            if qref not in seen_now:
                seen_now.add(qref)
                new_refs.append(qref)
        return len(new_refs), new_refs

    if tid in ("earn_xp_50", "earn_xp_120"):
        # Strictly reject daily_quest, welcome, achievement, reconciliation, and admin XP!
        if event.xp_earned <= 0 or event.xp_source not in LEGITIMATE_QUEST_XP_SOURCES:
            return 0, []
        dedup = (
            f"xp_tx:{event.xp_transaction_id}"
            if event.xp_transaction_id is not None
            else (f"xp_ref:{ref}" if ref else "")
        )
        if dedup and dedup not in existing_refs:
            return int(event.xp_earned), [dedup]
        return 0, []

    return 0, []


# ---------------------------------------------------------------------------
# Transactional Quest Progress Tracking & Automatic XP Settlement
# ---------------------------------------------------------------------------


def record_quest_progress_in_session(
    db: Database[dict[str, Any]],
    session: ClientSession,
    *,
    user_id: int,
    event: QuestActivityEvent,
    now_utc: datetime | None = None,
    tx_id_holders: dict[str, list[int]] | None = None,
) -> QuestProgressOutcome:
    """Atomically advance matching active daily quests and settle XP for completed quests.

    Must be called inside an active MongoDB ACID transaction (`session`). Guarantees:
    - Circular / self-feeding events (`activity_type == "daily_quest"`) are rejected outright.
    - Expired quests (`now_utc >= expires_at`) are transitioned to `status="expired"` and never
      advance or pay out.
    - Completing a quest atomically transitions `status: "active" -> "completed"` and grants XP
      strictly via Phase 1's `xp_service.grant_xp_in_session(source="daily_quest", ...)` with
      deterministic `idempotency_key = f"daily_quest_complete:{user_id}:{quest.quest_id}"`,
      `counts_for_weekly=True`, and `apply_daily_cap=True`.
    - `daily_quest_first` and `daily_sweep` achievements unlock atomically inside the SAME commit.
    """
    if event.activity_type == "daily_quest":
        raise ValueError("Daily quest rewards cannot trigger quest progress.")
    if event.activity_type not in VALID_QUEST_ACTIVITY_TYPES:
        raise ValueError(f"Unsupported quest activity type: {event.activity_type!r}")
    if not (event.activity_ref or "").strip():
        raise ValueError("QuestActivityEvent.activity_ref must be a non-empty string.")

    now = ensure_utc(now_utc)
    local_date_iso, tz_name, quests = ensure_daily_quests_in_session(
        db, session, user_id=user_id, now_utc=now
    )

    user_raw = db["users"].find_one({"id": user_id}, session=session)
    if user_raw is None:
        raise ValueError(f"User {user_id} not found while recording quest progress.")
    current_user = UserDoc.model_validate(user_raw)
    initial_info = compute_level_info(current_user.xp)

    deltas: list[QuestProgressDelta] = []
    completed_deltas: list[QuestProgressDelta] = []
    total_xp_awarded = 0
    new_achievements: list[AchievementOut] = []
    holders = tx_id_holders if tx_id_holders is not None else {}

    completed_slots_in_batch = {q.slot for q in quests if q.status == "completed"}

    for q in quests:
        if q.status != "active":
            continue
        if ensure_utc(q.expires_at) <= now:
            # Extra defensive expiry guard in case clock ticked right at boundary
            db["user_daily_quests"].update_one(
                {"quest_id": q.quest_id, "user_id": user_id, "status": "active"},
                {"$set": {"status": "expired"}},
                session=session,
            )
            continue

        delta, added_refs = _evaluate_quest_increment(q, event)
        if delta <= 0:
            continue

        new_progress = min(q.target, q.progress + delta)
        updated_refs = list(q.counted_refs) + added_refs
        just_completed = new_progress >= q.target

        if not just_completed:
            db["user_daily_quests"].update_one(
                {"quest_id": q.quest_id, "user_id": user_id, "status": "active"},
                {"$set": {"progress": new_progress, "counted_refs": updated_refs}},
                session=session,
            )
            deltas.append(
                QuestProgressDelta(
                    quest_id=q.quest_id,
                    slot=q.slot,
                    template_id=q.template_id,
                    difficulty=q.difficulty,
                    title=q.title,
                    progress_before=q.progress,
                    progress_after=new_progress,
                    target=q.target,
                    just_completed=False,
                    raw_xp_reward=q.xp_reward,
                )
            )
            continue

        # Atomic conditional transition `active -> completed` (acquires WiredTiger doc lock first!)
        transition = db["user_daily_quests"].update_one(
            {
                "quest_id": q.quest_id,
                "user_id": user_id,
                "status": "active",
                "xp_transaction_id": None,
            },
            {
                "$set": {
                    "progress": q.target,
                    "counted_refs": updated_refs,
                    "status": "completed",
                    "completed_at": now,
                }
            },
            session=session,
        )
        if transition.matched_count == 0:
            # Already completed by a competing transaction in snapshot view; skip settlement cleanly
            continue

        slot_holder = holders.setdefault(q.quest_id, [])
        xp_grant = grant_xp_in_session(
            db,
            session,
            user_id=user_id,
            raw_amount=q.xp_reward,
            source="daily_quest",
            reference_id=q.quest_id,
            idempotency_key=f"daily_quest_complete:{user_id}:{q.quest_id}",
            description=f"Daily Quest Complete: {q.title}",
            counts_for_weekly=True,
            apply_daily_cap=True,
            apply_chapter_quiz_limit=False,
            created_at=now,
            metadata={
                "quest_id": q.quest_id,
                "template_id": q.template_id,
                "category": q.category,
                "slot": q.slot,
                "difficulty": q.difficulty,
                "local_date": q.local_date,
                "timezone": q.timezone,
            },
            tx_id_holder=slot_holder,
        )

        db["user_daily_quests"].update_one(
            {"quest_id": q.quest_id, "user_id": user_id},
            {
                "$set": {
                    "xp_awarded": xp_grant.xp_awarded,
                    "xp_cap_notice": xp_grant.xp_cap_notice or "",
                    "xp_transaction_id": xp_grant.transaction_id,
                }
            },
            session=session,
        )

        current_user = xp_grant.user
        total_xp_awarded += xp_grant.xp_awarded
        new_achievements.extend(xp_grant.new_achievements)
        completed_slots_in_batch.add(q.slot)

        first_ach = grant_achievement_in_session(db, session, user_id, "daily_quest_first")
        if first_ach is not None:
            new_achievements.append(first_ach)

        if len(completed_slots_in_batch) >= len(QUEST_SLOTS):
            sweep_ach = grant_achievement_in_session(db, session, user_id, "daily_sweep")
            if sweep_ach is not None:
                new_achievements.append(sweep_ach)

        delta_obj = QuestProgressDelta(
            quest_id=q.quest_id,
            slot=q.slot,
            template_id=q.template_id,
            difficulty=q.difficulty,
            title=q.title,
            progress_before=q.progress,
            progress_after=q.target,
            target=q.target,
            just_completed=True,
            raw_xp_reward=q.xp_reward,
            xp_awarded=xp_grant.xp_awarded,
            xp_cap_notice=xp_grant.xp_cap_notice,
            xp_transaction_id=xp_grant.transaction_id,
            already_settled=xp_grant.already_granted,
        )
        deltas.append(delta_obj)
        completed_deltas.append(delta_obj)

    final_info = compute_level_info(current_user.xp)
    return QuestProgressOutcome(
        user=current_user,
        local_date=local_date_iso,
        timezone=tz_name,
        deltas=deltas,
        completed_quests=completed_deltas,
        total_quest_xp_awarded=total_xp_awarded,
        leveled_up=final_info["character_level"] > initial_info["character_level"],
        new_level=final_info["character_level"],
        evolved=final_info["evolution_stage"] > initial_info["evolution_stage"],
        evolution_stage=final_info["evolution_stage"],
        mascot_stage=final_info["mascot_stage"],
        new_achievements=new_achievements,
    )


def record_quest_progress(
    db: Database[dict[str, Any]],
    *,
    user_id: int,
    event: QuestActivityEvent,
    now_utc: datetime | None = None,
    max_duplicate_retries: int = 10,
) -> QuestProgressOutcome:
    """Standalone concurrency-safe transactional wrapper around `record_quest_progress_in_session`."""
    holders: dict[str, list[int]] = {}
    for attempt in range(max_duplicate_retries + 1):
        try:
            return run_in_transaction(
                db,
                lambda sess: record_quest_progress_in_session(
                    db,
                    sess,
                    user_id=user_id,
                    event=event,
                    now_utc=now_utc,
                    tx_id_holders=holders,
                ),
            )
        except DuplicateKeyError:
            holders.clear()
            if attempt >= max_duplicate_retries:
                raise
    raise RuntimeError("Unreachable retry loop exit in record_quest_progress.")
