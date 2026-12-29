"""Unified transactional progression service for lesson completion rewards.

Consolidates the previously duplicated lesson-completion logic across
`POST /api/lessons/submit` and `POST /api/quiz/submit` into a single atomic
MongoDB transaction so `quiz_sessions`, `user_progress`, `xp_transactions`,
`users.xp`, and `user_achievements` always commit or roll back together.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from pymongo.client_session import ClientSession
from pymongo.database import Database

from game_data import compute_level_info
from models import LessonDoc, ModuleDoc, UserDoc, UserProgressDoc
from schemas import AchievementOut
from xp_service import grant_achievement_in_session, grant_xp_in_session


@dataclass
class LessonRewardOutcome:
    user: UserDoc
    xp_earned: int
    raw_xp: int
    already_completed: bool
    reward_kind: str  # first_completion | repeat_practice | diminished
    xp_cap_notice: str | None = None
    transaction_id: int | None = None
    leveled_up: bool = False
    new_level: int = 1
    evolved: bool = False
    evolution_stage: int = 1
    mascot_stage: int = 1
    unlocked_next_module: int | None = None
    new_achievements: list[AchievementOut] = field(default_factory=list)


def compute_unlocked_module_ids(
    modules: list[ModuleDoc],
    user: UserDoc | None,
    completed_ids: set[int],
) -> set[int]:
    """Single authoritative module-unlock calculator shared by API routes and quest eligibility.

    - Level 1 is always unlocked (including guests).
    - Authenticated users unlock all levels with `order_index <= assessed_level`.
    - Clearing a module's Star Milestone lesson (or all lessons if none marked milestone)
      unlocks the next sequential module.
    """
    unlocked: set[int] = set()
    if not modules:
        return unlocked

    unlocked.add(modules[0].id)
    if user is None:
        return unlocked

    assessed = max(1, int(user.assessed_level))
    for idx, mod in enumerate(modules):
        if mod.order_index <= assessed:
            unlocked.add(mod.id)
        if idx > 0:
            prev_mod = modules[idx - 1]
            milestone_lessons = [lesson for lesson in prev_mod.lessons if lesson.is_milestone]
            prev_cleared = (
                any(lesson.id in completed_ids for lesson in milestone_lessons)
                if milestone_lessons
                else all(lesson.id in completed_ids for lesson in prev_mod.lessons)
            )
            if prev_cleared:
                unlocked.add(mod.id)

    return unlocked


def complete_lesson_in_session(
    db: Database[dict[str, Any]],
    session: ClientSession,
    *,
    user_id: int,
    module: ModuleDoc,
    lesson: LessonDoc,
    modules: list[ModuleDoc],
    unlocked_ids_before: set[int],
    quiz_session_id: int | None = None,
    quiz_session_score: int = 100,
    quiz_session_correct_count: int = 1,
    now: datetime | None = None,
    tx_id_holder: list[int] | None = None,
) -> LessonRewardOutcome:
    """Atomically record a passed lesson submission inside an active MongoDB transaction.

    Clearly distinguishes:
    - **First-time completion**: creates `user_progress`, awards `lesson.xp_reward` via
      `xp_service.grant_xp_in_session` (idempotent on `lesson_complete:{user_id}:{lesson_id}`),
      grants `first_spark` and `chapter_{n}_master` achievements, and computes `unlocked_next_module`.
    - **Repeated completed content**: increments `user_progress.completion_count` and updates
      `last_completed_at` without re-awarding first-time XP (`xp_earned=0`, `reward_kind="repeat_practice"`).
    """
    ts = now or datetime.now(timezone.utc)

    # Atomically verify & claim the quiz session inside the transaction if supplied
    if quiz_session_id is not None:
        claimed = db["quiz_sessions"].update_one(
            {"id": quiz_session_id, "submitted_at": None},
            {
                "$set": {
                    "submitted_at": ts,
                    "score": quiz_session_score,
                    "correct_count": quiz_session_correct_count,
                    "passed": True,
                }
            },
            session=session,
        )
        if claimed.matched_count == 0:
            raise PermissionError("SESSION_ALREADY_SUBMITTED")

    existing_progress = db["user_progress"].find_one(
        {"user_id": user_id, "lesson_id": lesson.id},
        session=session,
    )

    if existing_progress is not None:
        # Repeated completed content: track practice count cleanly, never duplicate first-time XP
        db["user_progress"].update_one(
            {"user_id": user_id, "lesson_id": lesson.id},
            {
                "$inc": {"completion_count": 1, "attempt_count": 1},
                "$set": {"last_completed_at": ts},
            },
            session=session,
        )
        if quiz_session_id is not None:
            db["quiz_sessions"].update_one(
                {"id": quiz_session_id},
                {"$set": {"xp_awarded": 0, "reward_status": "repeat_practice"}},
                session=session,
            )
        user_raw = db["users"].find_one({"id": user_id}, session=session)
        user_doc = UserDoc.model_validate(user_raw)
        lvl = compute_level_info(user_doc.xp)
        return LessonRewardOutcome(
            user=user_doc,
            xp_earned=0,
            raw_xp=0,
            already_completed=True,
            reward_kind="repeat_practice",
            leveled_up=False,
            new_level=lvl["character_level"],
            evolved=False,
            evolution_stage=lvl["evolution_stage"],
            mascot_stage=lvl["mascot_stage"],
        )

    # First-time completion: grant XP through authoritative ledger inside the same transaction
    grant = grant_xp_in_session(
        db,
        session,
        user_id=user_id,
        raw_amount=lesson.xp_reward,
        source="lesson",
        reference_id=f"lesson:{lesson.id}",
        idempotency_key=f"lesson_complete:{user_id}:{lesson.id}",
        description=f"Cleared {lesson.title}",
        counts_for_weekly=True,
        apply_daily_cap=True,
        created_at=ts,
        metadata={"module_id": module.id, "lesson_id": lesson.id},
        tx_id_holder=tx_id_holder,
    )

    progress_doc = UserProgressDoc(
        user_id=user_id,
        lesson_id=lesson.id,
        module_id=module.id,
        completed=True,
        xp_earned=grant.xp_awarded,
        attempt_count=1,
        completion_count=1,
        completed_at=ts,
        last_completed_at=ts,
        xp_transaction_id=grant.transaction_id,
    )
    db["user_progress"].insert_one(progress_doc.model_dump(), session=session)

    reward_kind = "diminished" if grant.diminished else "first_completion"
    if quiz_session_id is not None:
        db["quiz_sessions"].update_one(
            {"id": quiz_session_id},
            {
                "$set": {
                    "xp_awarded": grant.xp_awarded,
                    "xp_transaction_id": grant.transaction_id,
                    "xp_cap_notice": grant.xp_cap_notice or "",
                    "reward_status": reward_kind,
                }
            },
            session=session,
        )

    new_achievements = list(grant.new_achievements)

    first_ach = grant_achievement_in_session(db, session, user_id, "first_spark")
    if first_ach:
        new_achievements.append(first_ach)

    unlocked_next_module: int | None = None
    if lesson.is_milestone:
        chap_ach = grant_achievement_in_session(
            db, session, user_id, f"chapter_{module.order_index}_master"
        )
        if chap_ach:
            new_achievements.append(chap_ach)
        next_mod = next(
            (m for m in modules if m.order_index == module.order_index + 1),
            None,
        )
        if next_mod and next_mod.id not in unlocked_ids_before:
            unlocked_next_module = next_mod.id

    return LessonRewardOutcome(
        user=grant.user,
        xp_earned=grant.xp_awarded,
        raw_xp=grant.raw_amount,
        already_completed=False,
        reward_kind=reward_kind,
        xp_cap_notice=grant.xp_cap_notice,
        transaction_id=grant.transaction_id,
        leveled_up=grant.leveled_up,
        new_level=grant.new_level,
        evolved=grant.evolved,
        evolution_stage=grant.evolution_stage,
        mascot_stage=grant.mascot_stage,
        unlocked_next_module=unlocked_next_module,
        new_achievements=new_achievements,
    )
