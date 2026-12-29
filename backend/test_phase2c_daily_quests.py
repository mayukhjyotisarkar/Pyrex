"""Phase 2C Verification Suite: Daily Quest Service & Automatic Phase 1 XP Integration.

Covers:
1. 3-slot daily quest generation (Easy +25, Medium +40, Hard +60 = 125 raw XP max/day),
   deterministic assignment, cross-user diversity, category diversity, and yesterday exclusion.
2. Finished-curriculum learners receiving meaningful coding/debugging/trace/quiz/revision/XP
   alternatives (never impossible new-lesson/milestone quests), and new learners never getting
   impossible revision quests.
3. Server-verified progress tracking, ref/hash deduplication, automatic Phase 1 XP settlement
   (no manual claim), `daily_quest_first`/`daily_sweep` achievements, and strict anti-circularity.
4. Concurrency-safe assignment & settlement (8 parallel threads), multi-quest completion in one
   transaction, and full mid-transaction rollback atomicity.
5. Local midnight expiry across 23h/25h DST & half-hour timezones, permanent history preservation
   (zero TTL), and westward + eastward timezone-change anti-duplication guards.
6. Phase 1 daily XP soft cap diminishing returns, weekly eligibility, and chapter quiz quota isolation.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from threading import Barrier
import uuid
from zoneinfo import ZoneInfo

import pytest
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent / ".env", override=False)

from database import connect_db, ensure_indexes  # noqa: E402
from models import EventDoc, LessonDoc, ModuleDoc, UserDailyQuestDoc, UserDoc, UserProgressDoc  # noqa: E402
from quest_service import (  # noqa: E402
    MAX_DAILY_RAW_QUEST_XP,
    QUEST_TEMPLATE_BY_ID,
    SLOT_REWARD_MAP,
    QuestActivityEvent,
    get_or_assign_daily_quests,
    record_quest_progress,
    record_quest_progress_in_session,
)
from streak_service import update_user_streak_preferences  # noqa: E402
from xp_service import (  # noqa: E402
    compute_bracketed_diminished_xp,
    get_daily_xp_stats,
    grant_xp,
    run_in_transaction,
    verify_ledger_integrity,
)


@pytest.fixture()
def isolated_db():
    base_db = connect_db()
    tmp_name = f"pyrex_p2c_test_{uuid.uuid4().hex[:8]}"
    db = base_db.client[tmp_name]
    ensure_indexes(db)
    try:
        yield db
    finally:
        base_db.client.drop_database(tmp_name)


def _utc(y: int, m: int, d: int, h: int = 12, minute: int = 0) -> datetime:
    return datetime(y, m, d, h, minute, 0, tzinfo=timezone.utc)


def _seed_two_modules(db) -> list[ModuleDoc]:
    m1 = ModuleDoc(
        id=1,
        order_index=1,
        title="Python Foundations",
        slug="foundations",
        subtitle="Intro",
        description="Basics",
        difficulty="Beginner",
        badge_title="Foundations Star",
        lessons=[
            LessonDoc(id=1, module_id=1, order_index=1, title="Variables", lesson_type="code", xp_reward=25),
            LessonDoc(id=2, module_id=1, order_index=2, title="Expressions", lesson_type="debugging", xp_reward=30),
            LessonDoc(id=3, module_id=1, order_index=3, title="Foundations Milestone", lesson_type="code", is_milestone=True, xp_reward=55),
        ],
    )
    m2 = ModuleDoc(
        id=2,
        order_index=2,
        title="Control Flow",
        slug="control-flow",
        subtitle="Loops",
        description="Loops",
        difficulty="Beginner",
        badge_title="Flow Star",
        lessons=[
            LessonDoc(id=4, module_id=2, order_index=1, title="For Loops", lesson_type="code", xp_reward=30),
            LessonDoc(id=5, module_id=2, order_index=2, title="Flow Milestone", lesson_type="code", is_milestone=True, xp_reward=60),
        ],
    )
    db["modules"].insert_many([m1.model_dump(), m2.model_dump()])
    return [m1, m2]


def _seed_live_event(db) -> None:
    ev = EventDoc(
        id=1,
        slug="blitz-1",
        title="Python Blitz",
        category="Python Quiz Blitz",
        description="Fast quiz",
        difficulty="Beginner",
        time_limit_seconds=180,
        xp_reward=80,
        status="live",
    )
    db["events"].insert_one(ev.model_dump())


def _create_user_with_welcome_xp(db, *, user_id: int, username: str, tz: str = "UTC", assessed_level: int = 1) -> UserDoc:
    u = UserDoc(
        id=user_id,
        email=f"{username}@pyrex.dev",
        username=username,
        hashed_password="h",
        xp=0,
        timezone=tz,
        assessed_level=assessed_level,
    )
    db["users"].insert_one(u.model_dump())
    grant = grant_xp(
        db,
        user_id=user_id,
        raw_amount=50,
        source="welcome",
        reference_id="signup",
        idempotency_key=f"welcome:{user_id}",
        description="Welcome XP",
        counts_for_weekly=False,
        apply_daily_cap=False,
        created_at=_utc(2026, 12, 1, 0, 0),
    )
    return grant.user


def _force_daily_quests(db, *, user_id: int, local_date_iso: str, tz: str, template_ids: tuple[str, str, str], expires_at: datetime):
    """Helper for deterministic end-to-end tests targeting exact template behaviors."""
    db["user_daily_quests"].delete_many({"user_id": user_id, "local_date": local_date_iso})
    docs = []
    for slot, tid in enumerate(template_ids, start=1):
        tmpl = QUEST_TEMPLATE_BY_ID[tid]
        assert tmpl.slot == slot
        q = UserDailyQuestDoc(
            quest_id=f"dq:{user_id}:{local_date_iso}:{slot}",
            user_id=user_id,
            local_date=local_date_iso,
            timezone=tz,
            slot=slot,
            template_id=tmpl.template_id,
            category=tmpl.category,
            difficulty=tmpl.difficulty,
            title=tmpl.title,
            description=tmpl.description,
            target=tmpl.target,
            xp_reward=tmpl.xp_reward,
            expires_at=expires_at,
        )
        docs.append(q.model_dump())
    db["user_daily_quests"].insert_many(docs)


def test_quest_generation_deterministic_diversity_and_slot_budget(isolated_db):
    """Exactly 3 quests/day (25/40/60 = 125 XP), deterministic per user+date, varied across users,
    non-conflicting categories across slots, and avoids repeating yesterday's templates.
    """
    _seed_two_modules(isolated_db)
    _seed_live_event(isolated_db)

    t_day1 = _utc(2026, 12, 10, 9, 0)
    combos: set[tuple[str, str, str]] = set()
    for uid in range(1, 11):
        _create_user_with_welcome_xp(isolated_db, user_id=uid, username=f"u{uid}")
        snap = get_or_assign_daily_quests(isolated_db, user_id=uid, now_utc=t_day1)
        assert snap.total_count == 3
        assert snap.total_raw_xp_possible == MAX_DAILY_RAW_QUEST_XP
        assert len(snap.quests) == 3

        # Verify slot difficulties and rewards (25 / 40 / 60)
        used_groups: set[str] = set()
        for q in snap.quests:
            expected_diff, expected_xp = SLOT_REWARD_MAP[q.slot]
            assert q.difficulty == expected_diff
            assert q.xp_reward == expected_xp
            assert q.status == "active"
            assert q.local_date == "2026-12-10"
            assert q.timezone == "UTC"
            # New learner with 0 completed lessons must NEVER receive practice_review quests!
            assert q.template_id not in ("practice_review_1", "practice_review_2")
            groups = QUEST_TEMPLATE_BY_ID[q.template_id].conflict_groups
            assert not (groups & used_groups), f"Conflicting slot categories: {snap.quests}"
            used_groups.update(groups)

        # Deterministic repeat read returns exact same quests without creating extra rows
        snap_again = get_or_assign_daily_quests(isolated_db, user_id=uid, now_utc=t_day1 + timedelta(hours=3))
        assert [q.quest_id for q in snap_again.quests] == [q.quest_id for q in snap.quests]
        assert [q.template_id for q in snap_again.quests] == [q.template_id for q in snap.quests]
        assert isolated_db["user_daily_quests"].count_documents({"user_id": uid}) == 3
        combos.add(tuple(q.template_id for q in snap.quests))

    # Different learners on the same day receive varied quest sets
    assert len(combos) >= 3

    # Consecutive day avoids repeating yesterday's templates
    snap_d1 = get_or_assign_daily_quests(isolated_db, user_id=1, now_utc=t_day1)
    snap_d2 = get_or_assign_daily_quests(isolated_db, user_id=1, now_utc=_utc(2026, 12, 11, 9, 0))
    d1_ids = {q.template_id for q in snap_d1.quests}
    d2_ids = {q.template_id for q in snap_d2.quests}
    assert d1_ids.isdisjoint(d2_ids), f"Yesterday templates repeated unnecessarily: {d1_ids} vs {d2_ids}"
    assert isolated_db["user_daily_quests"].count_documents({"user_id": 1}) == 6


def test_finished_curriculum_learners_receive_meaningful_alternatives(isolated_db):
    """A learner who has completed 100% of all curriculum lessons & milestones (even with 0 live events)
    must NEVER receive impossible new-lesson/milestone quests and always gets 3 valid quests (125 XP).
    """
    modules = _seed_two_modules(isolated_db)
    # Deliberately NO live events seeded to stress-test minimum eligible pool!
    _create_user_with_welcome_xp(isolated_db, user_id=20, username="graduate", assessed_level=2)

    # Mark every single lesson & milestone in every module completed
    for mod in modules:
        for lesson in mod.lessons:
            isolated_db["user_progress"].insert_one(
                UserProgressDoc(
                    user_id=20, lesson_id=lesson.id, module_id=mod.id, completed=True, xp_earned=lesson.xp_reward
                ).model_dump()
            )

    impossible = {"complete_lesson_1", "complete_lesson_2", "conquer_milestone_1", "arena_score_60"}
    for day in range(1, 8):
        snap = get_or_assign_daily_quests(isolated_db, user_id=20, now_utc=_utc(2026, 12, day, 10, 0))
        assert snap.total_count == 3
        assert snap.total_raw_xp_possible == 125
        assigned_tids = {q.template_id for q in snap.quests}
        assert assigned_tids.isdisjoint(impossible), f"Impossible quest assigned to graduate: {assigned_tids}"

    # Verify graduate can complete a revision + debugging + code_mastery day end-to-end
    _force_daily_quests(
        isolated_db,
        user_id=20,
        local_date_iso="2026-12-20",
        tz="UTC",
        template_ids=("practice_review_1", "debug_code_2", "practice_review_2"),
        expires_at=_utc(2026, 12, 21, 0, 0),
    )
    out = record_quest_progress(
        isolated_db,
        user_id=20,
        event=QuestActivityEvent(
            activity_type="lesson",
            activity_ref="lesson_repeat:1",
            passed=True,
            first_completion=False,
            lesson_id=1,
            question_results=(
                {"question_type": "debugging", "question_hash": "dbg_h1", "correct": True},
                {"question_type": "debugging", "question_hash": "dbg_h2", "correct": True},
            ),
        ),
        now_utc=_utc(2026, 12, 20, 14, 0),
    )
    # Slot 1 (practice_review_1, +25) & Slot 2 (debug_code_2, +40) both auto-settled; Slot 3 at 1/2!
    assert out.total_quest_xp_awarded == 65
    assert {c.template_id for c in out.completed_quests} == {"practice_review_1", "debug_code_2"}
    assert out.user.xp == 50 + 65
    assert verify_ledger_integrity(isolated_db)["ok"] is True


def test_completion_tracking_auto_xp_settlement_dedup_and_anti_circularity(isolated_db):
    """Verify automatic XP ledger settlement, ref/hash dedup, achievements, and strict anti-circularity."""
    _seed_two_modules(isolated_db)
    _create_user_with_welcome_xp(isolated_db, user_id=30, username="quest_hero")

    t0 = _utc(2026, 12, 15, 10, 0)
    _force_daily_quests(
        isolated_db,
        user_id=30,
        local_date_iso="2026-12-15",
        tz="UTC",
        template_ids=("complete_lesson_1", "solve_code_2", "earn_xp_120"),
        expires_at=_utc(2026, 12, 16, 0, 0),
    )

    # 1. Circular / non-learning sources are strictly rejected or ignored
    with pytest.raises(ValueError, match="Daily quest rewards cannot trigger quest progress"):
        record_quest_progress(
            isolated_db,
            user_id=30,
            event=QuestActivityEvent(activity_type="daily_quest", activity_ref="dq:30:2026-12-15:1", xp_earned=25, xp_source="daily_quest"),
            now_utc=t0,
        )

    for forbidden_src in ("daily_quest", "welcome", "achievement", "milestone_bonus", "migration_reconcile", "admin_adjustment"):
        no_prog = record_quest_progress(
            isolated_db,
            user_id=30,
            event=QuestActivityEvent(
                activity_type="lesson",
                activity_ref=f"forbid:{forbidden_src}",
                passed=False,
                xp_earned=200,
                xp_source=forbidden_src,
            ),
            now_utc=t0,
        )
        assert no_prog.deltas == []
        assert no_prog.total_quest_xp_awarded == 0

    # 2. Complete Lesson 1 (with 1 coding question + 25 lesson XP):
    #    - Slot 1 `complete_lesson_1` completes -> AUTO-AWARDS +25 XP via Phase 1 ledger!
    #    - Slot 2 `solve_code_2` advances to 1/2
    #    - Slot 3 `earn_xp_120` advances ONLY by +25 (from lesson), NEVER +50 (Slot 1's +25 quest XP must NOT self-feed!)
    o1 = record_quest_progress(
        isolated_db,
        user_id=30,
        event=QuestActivityEvent(
            activity_type="lesson",
            activity_ref="lesson:1",
            passed=True,
            first_completion=True,
            lesson_id=1,
            question_results=({"question_type": "code", "question_hash": "code_hash_A", "correct": True},),
            xp_earned=25,
            xp_source="lesson",
            xp_transaction_id=9001,
        ),
        now_utc=t0 + timedelta(minutes=5),
    )
    assert o1.total_quest_xp_awarded == 25
    assert [c.template_id for c in o1.completed_quests] == ["complete_lesson_1"]
    assert o1.user.xp == 75  # 50 welcome + 25 quest (lesson XP wasn't granted in this standalone test call)
    assert "daily_quest_first" in {a.id for a in o1.new_achievements}
    assert "daily_sweep" not in {a.id for a in o1.new_achievements}

    q3_mid = isolated_db["user_daily_quests"].find_one({"quest_id": "dq:30:2026-12-15:3"})
    assert q3_mid["progress"] == 25  # Strictly +25 from lesson, ZERO self-feed from Slot 1's +25!

    # Verify Phase 1 XP ledger transaction properties
    tx1 = isolated_db["xp_transactions"].find_one({"idempotency_key": "daily_quest_complete:30:dq:30:2026-12-15:1"})
    assert tx1 is not None
    assert tx1["source"] == "daily_quest"
    assert tx1["amount"] == 25
    assert tx1["counts_for_weekly"] is True

    # 3. Replay exact same question_hash & xp_transaction_id -> dedup blocks double-counting!
    o_dup = record_quest_progress(
        isolated_db,
        user_id=30,
        event=QuestActivityEvent(
            activity_type="lesson",
            activity_ref="lesson:1",
            passed=True,
            first_completion=True,
            lesson_id=1,
            question_results=({"question_type": "code", "question_hash": "code_hash_A", "correct": True},),
            xp_earned=25,
            xp_source="lesson",
            xp_transaction_id=9001,
        ),
        now_utc=t0 + timedelta(minutes=6),
    )
    assert o_dup.deltas == []
    assert o_dup.total_quest_xp_awarded == 0

    # 4. Complete a 2nd distinct coding challenge + 95 quiz XP -> finishes Slot 2 (+40) & Slot 3 (+60) -> daily_sweep!
    o2 = record_quest_progress(
        isolated_db,
        user_id=30,
        event=QuestActivityEvent(
            activity_type="quiz",
            activity_ref="quiz_session:42",
            passed=True,
            total_questions=4,
            correct_count=4,
            question_results=({"question_type": "code", "question_hash": "code_hash_B", "correct": True},),
            xp_earned=95,
            xp_source="quiz",
            xp_transaction_id=9002,
        ),
        now_utc=t0 + timedelta(minutes=15),
    )
    assert o2.total_quest_xp_awarded == 100  # 40 + 60
    assert [c.template_id for c in o2.completed_quests] == ["solve_code_2", "earn_xp_120"]
    assert "daily_sweep" in {a.id for a in o2.new_achievements}
    assert o2.user.xp == 50 + 25 + 40 + 60  # 175 total (125 raw quest XP max!)
    assert verify_ledger_integrity(isolated_db)["ok"] is True


def test_quest_concurrency_assignment_settlement_idempotency_and_rollback(isolated_db):
    """8 parallel threads assigning quests create exactly 3 docs; 8 parallel threads completing the
    same quest settle XP exactly once; aborted transactions roll back quest + XP + achievement writes.
    """
    _seed_two_modules(isolated_db)
    _create_user_with_welcome_xp(isolated_db, user_id=40, username="race_assign")

    # 1. 8 parallel threads requesting daily quests simultaneously
    workers = 8
    b_assign = Barrier(workers)
    t0 = _utc(2026, 12, 18, 0, 1)

    def _assign_worker(_i: int):
        b_assign.wait()
        return get_or_assign_daily_quests(isolated_db, user_id=40, now_utc=t0)

    with ThreadPoolExecutor(max_workers=workers) as pool:
        snaps = list(pool.map(_assign_worker, range(workers)))

    first_ids = [q.quest_id for q in snaps[0].quests]
    assert len(first_ids) == 3
    for s in snaps[1:]:
        assert [q.quest_id for q in s.quests] == first_ids
    assert isolated_db["user_daily_quests"].count_documents({"user_id": 40}) == 3

    # 2. 8 parallel threads racing to complete the SAME quest (`solve_code_2`, currently 1/2)
    _create_user_with_welcome_xp(isolated_db, user_id=41, username="race_settle")
    _force_daily_quests(
        isolated_db,
        user_id=41,
        local_date_iso="2026-12-18",
        tz="UTC",
        template_ids=("complete_lesson_1", "solve_code_2", "ace_quiz_100"),
        expires_at=_utc(2026, 12, 19, 0, 0),
    )
    # Seed progress 1/2 on Slot 2
    record_quest_progress(
        isolated_db,
        user_id=41,
        event=QuestActivityEvent(
            activity_type="code_practice",
            activity_ref="seed_code",
            question_results=({"question_type": "code", "question_hash": "seed_h0", "correct": True},),
        ),
        now_utc=t0,
    )

    b_settle = Barrier(workers)

    def _settle_worker(i: int):
        b_settle.wait()
        return record_quest_progress(
            isolated_db,
            user_id=41,
            event=QuestActivityEvent(
                activity_type="code_practice",
                activity_ref=f"race_code:{i}",
                question_results=({"question_type": "code", "question_hash": f"race_h{i}", "correct": True},),
            ),
            now_utc=t0 + timedelta(minutes=1, seconds=i),
        )

    with ThreadPoolExecutor(max_workers=workers) as pool:
        outcomes = list(pool.map(_settle_worker, range(workers)))

    assert sum(o.total_quest_xp_awarded for o in outcomes) == 40
    assert sum(len(o.completed_quests) for o in outcomes) == 1
    assert isolated_db["xp_transactions"].count_documents({"user_id": 41, "source": "daily_quest"}) == 1
    assert isolated_db["users"].find_one({"id": 41})["xp"] == 90  # 50 welcome + 40 once!
    assert verify_ledger_integrity(isolated_db)["ok"] is True

    # 3. Single activity completing all 3 quests atomically in one transaction (distinct tx IDs)
    _create_user_with_welcome_xp(isolated_db, user_id=42, username="triple_sweep")
    _force_daily_quests(
        isolated_db,
        user_id=42,
        local_date_iso="2026-12-18",
        tz="UTC",
        template_ids=("complete_lesson_1", "solve_code_2", "conquer_milestone_1"),
        expires_at=_utc(2026, 12, 19, 0, 0),
    )
    triple = record_quest_progress(
        isolated_db,
        user_id=42,
        event=QuestActivityEvent(
            activity_type="lesson",
            activity_ref="milestone:3",
            passed=True,
            first_completion=True,
            is_milestone=True,
            lesson_id=3,
            question_results=(
                {"question_type": "code", "question_hash": "m_h1", "correct": True},
                {"question_type": "code", "question_hash": "m_h2", "correct": True},
            ),
        ),
        now_utc=t0 + timedelta(minutes=10),
    )
    assert triple.total_quest_xp_awarded == 125
    tx_ids = [c.xp_transaction_id for c in triple.completed_quests]
    assert len(set(tx_ids)) == 3 and all(tid is not None for tid in tx_ids)
    assert {"daily_quest_first", "daily_sweep"}.issubset({a.id for a in triple.new_achievements})
    assert isolated_db["users"].find_one({"id": 42})["xp"] == 175
    assert verify_ledger_integrity(isolated_db)["ok"] is True

    # 4. Mid-transaction failure rolls back quest completion, XP ledger, users.xp & achievements atomically
    _create_user_with_welcome_xp(isolated_db, user_id=43, username="tx_abort")
    _force_daily_quests(
        isolated_db,
        user_id=43,
        local_date_iso="2026-12-18",
        tz="UTC",
        template_ids=("complete_lesson_1", "solve_code_2", "conquer_milestone_1"),
        expires_at=_utc(2026, 12, 19, 0, 0),
    )

    def _failing_tx(sess):
        record_quest_progress_in_session(
            isolated_db,
            sess,
            user_id=43,
            event=QuestActivityEvent(
                activity_type="lesson",
                activity_ref="lesson:1",
                passed=True,
                first_completion=True,
                lesson_id=1,
            ),
            now_utc=t0,
        )
        raise RuntimeError("Simulated crash after quest XP settlement")

    with pytest.raises(RuntimeError, match="Simulated crash"):
        run_in_transaction(isolated_db, _failing_tx)

    q_aborted = isolated_db["user_daily_quests"].find_one({"quest_id": "dq:43:2026-12-18:1"})
    assert q_aborted["status"] == "active"
    assert q_aborted["progress"] == 0
    assert q_aborted["xp_awarded"] == 0
    assert q_aborted["xp_transaction_id"] is None
    assert isolated_db["users"].find_one({"id": 43})["xp"] == 50
    assert isolated_db["xp_transactions"].count_documents({"user_id": 43, "source": "daily_quest"}) == 0
    assert isolated_db["user_achievements"].count_documents({"user_id": 43, "achievement_id": "daily_quest_first"}) == 0
    assert verify_ledger_integrity(isolated_db)["ok"] is True


def test_quest_expiry_history_retention_dst_and_timezone_change_guards(isolated_db):
    """Verify DST-safe local midnight expiration, permanent history (no TTL), expired quest
    rejection, and westward + eastward timezone-change anti-duplication guards.
    """
    _seed_two_modules(isolated_db)

    # 1. Verify NO TTL index exists on `user_daily_quests`
    idx_info = isolated_db["user_daily_quests"].index_information()
    for name, spec in idx_info.items():
        assert "expireAfterSeconds" not in spec, f"TTL index forbidden on user_daily_quests: {name}"

    # 2. DST transitions in America/New_York (23h spring-forward & 25h fall-back) + Asia/Kolkata (+5:30)
    _create_user_with_welcome_xp(isolated_db, user_id=50, username="ny_quests", tz="America/New_York")
    # 2026-03-08 00:30 EST == 2026-03-08 05:30 UTC; next midnight 2026-03-09 00:00 EDT == 2026-03-09 04:00 UTC
    s_sf = get_or_assign_daily_quests(isolated_db, user_id=50, now_utc=_utc(2026, 3, 8, 5, 30))
    assert s_sf.local_date == "2026-03-08"
    assert s_sf.resets_at == _utc(2026, 3, 9, 4, 0)

    # Just AFTER spring-forward midnight (2026-03-09 04:01 UTC): old quests expire permanently, new day assigned!
    s_sf_next = get_or_assign_daily_quests(isolated_db, user_id=50, now_utc=_utc(2026, 3, 9, 4, 1))
    assert s_sf_next.local_date == "2026-03-09"
    assert len(s_sf_next.recent_expired) == 3
    assert all(q.local_date == "2026-03-08" and q.status == "expired" for q in s_sf_next.recent_expired)
    # Full history retained permanently (3 expired + 3 active = 6)
    assert isolated_db["user_daily_quests"].count_documents({"user_id": 50}) == 6

    # Fall-back 25-hour day in America/New_York (2026-11-01 00:30 EDT = 04:30 UTC -> expires Nov 2 05:00 UTC)
    s_fb = get_or_assign_daily_quests(isolated_db, user_id=50, now_utc=_utc(2026, 11, 1, 4, 30))
    assert s_fb.local_date == "2026-11-01"
    assert s_fb.resets_at == _utc(2026, 11, 2, 5, 0)

    # Half-hour offset Asia/Kolkata (2026-12-28 19:00 UTC == 2026-12-29 00:30 IST -> expires Dec 29 18:30 UTC)
    _create_user_with_welcome_xp(isolated_db, user_id=51, username="ist_quests", tz="Asia/Kolkata")
    s_ist = get_or_assign_daily_quests(isolated_db, user_id=51, now_utc=_utc(2026, 12, 28, 19, 0))
    assert s_ist.local_date == "2026-12-29"
    assert s_ist.resets_at == _utc(2026, 12, 29, 18, 30)

    # 3. Westward TZ switch (Asia/Tokyo -> America/Los_Angeles) must NOT generate duplicate quests
    _create_user_with_welcome_xp(isolated_db, user_id=52, username="west_q", tz="Asia/Tokyo")
    t_jst = _utc(2026, 12, 28, 16, 0)  # 2026-12-29 01:00 JST / 2026-12-28 08:00 PST
    s_jst = get_or_assign_daily_quests(isolated_db, user_id=52, now_utc=t_jst)
    assert s_jst.local_date == "2026-12-29"
    assert s_jst.timezone == "Asia/Tokyo"

    update_user_streak_preferences(
        isolated_db, user_id=52, timezone_name="America/Los_Angeles", auto_detected=False, now_utc=t_jst + timedelta(minutes=5)
    )
    s_after_west = get_or_assign_daily_quests(isolated_db, user_id=52, now_utc=t_jst + timedelta(minutes=10))
    assert s_after_west.local_date == "2026-12-29"  # Reuses assigned batch, NEVER creates 2026-12-28!
    assert [q.quest_id for q in s_after_west.quests] == [q.quest_id for q in s_jst.quests]
    assert isolated_db["user_daily_quests"].count_documents({"user_id": 52}) == 3

    # Even after Tokyo midnight passes (2026-12-29 15:30 UTC == 2026-12-29 07:30 PST), LA is STILL on 2026-12-29:
    # must NOT mint a 2nd set of quests for 2026-12-29, and expired quests award 0 XP!
    s_west_exp = get_or_assign_daily_quests(isolated_db, user_id=52, now_utc=_utc(2026, 12, 29, 15, 30))
    assert s_west_exp.local_date == "2026-12-29"
    assert all(q.status == "expired" for q in s_west_exp.quests)
    assert isolated_db["user_daily_quests"].count_documents({"user_id": 52}) == 3

    # 4. Eastward TZ switch (America/Los_Angeles -> Asia/Tokyo) while LA batch is still unexpired
    #    must NOT immediately mint a second daily batch until LA's `expires_at` passes!
    _create_user_with_welcome_xp(isolated_db, user_id=53, username="east_q", tz="America/Los_Angeles")
    t_la = _utc(2026, 12, 29, 6, 0)  # 2026-12-28 22:00 PST (expires 2026-12-29 08:00 UTC) / 2026-12-29 15:00 JST
    s_la = get_or_assign_daily_quests(isolated_db, user_id=53, now_utc=t_la)
    assert s_la.local_date == "2026-12-28"
    assert s_la.resets_at == _utc(2026, 12, 29, 8, 0)

    update_user_streak_preferences(
        isolated_db, user_id=53, timezone_name="Asia/Tokyo", auto_detected=False, now_utc=t_la + timedelta(minutes=5)
    )
    # At 2026-12-29 06:10 UTC (still 1h50m before LA batch expires!), must keep serving 2026-12-28 batch!
    s_east_hold = get_or_assign_daily_quests(isolated_db, user_id=53, now_utc=t_la + timedelta(minutes=10))
    assert s_east_hold.local_date == "2026-12-28"
    assert isolated_db["user_daily_quests"].count_documents({"user_id": 53}) == 3

    # Once 2026-12-29 08:00 UTC passes, Tokyo's 2026-12-29 batch assigns cleanly!
    s_east_next = get_or_assign_daily_quests(isolated_db, user_id=53, now_utc=_utc(2026, 12, 29, 8, 5))
    assert s_east_next.local_date == "2026-12-29"
    assert s_east_next.timezone == "Asia/Tokyo"
    assert s_east_next.resets_at == _utc(2026, 12, 29, 15, 0)
    assert isolated_db["user_daily_quests"].count_documents({"user_id": 53}) == 6
    assert ZoneInfo("Asia/Tokyo").key == "Asia/Tokyo"


def test_quest_xp_cap_diminishing_returns_and_quiz_quota_isolation(isolated_db):
    """Quest rewards obey Phase 1's 600 XP/UTC-day bracketed diminishing returns without
    consuming chapter quiz quota slots, and 0-XP capped quizzes cannot feed XP quests.
    """
    _seed_two_modules(isolated_db)
    _create_user_with_welcome_xp(isolated_db, user_id=60, username="cap_tester")

    t0 = _utc(2026, 12, 22, 10, 0)
    # Seed 580 weekly-eligible XP earned earlier today (UTC day_key = 2026-12-22)
    grant_xp(
        isolated_db,
        user_id=60,
        raw_amount=580,
        source="lesson",
        reference_id="bulk_lessons",
        idempotency_key="seed_580:60",
        description="Prior lessons today",
        counts_for_weekly=True,
        apply_daily_cap=False,
        created_at=t0 - timedelta(hours=1),
    )

    _force_daily_quests(
        isolated_db,
        user_id=60,
        local_date_iso="2026-12-22",
        tz="UTC",
        template_ids=("earn_xp_50", "solve_code_2", "ace_quiz_100"),
        expires_at=_utc(2026, 12, 23, 0, 0),
    )

    # Complete Hard quest `ace_quiz_100` (raw 60 XP) while at 580 daily XP:
    # First 20 raw XP at 100% (+20 -> 600) + remaining 40 raw XP at 50% (+20 -> 620) = 40 XP!
    # Also note: passing xp_earned=0 (simulating a 5th daily chapter quiz capped at 0 XP) must NOT advance `earn_xp_50`!
    expected_dim, expected_mult, was_dim = compute_bracketed_diminished_xp(60, 580)
    assert expected_dim == 40 and was_dim is True

    out = record_quest_progress(
        isolated_db,
        user_id=60,
        event=QuestActivityEvent(
            activity_type="quiz",
            activity_ref="quiz_session:capped_5",
            passed=True,
            total_questions=4,
            correct_count=4,
            xp_earned=0,  # 5th quiz yielded 0 XP under Phase 1 cap
            xp_source="quiz",
        ),
        now_utc=t0,
    )
    assert out.total_quest_xp_awarded == 40
    assert len(out.completed_quests) == 1
    c = out.completed_quests[0]
    assert c.raw_xp_reward == 60
    assert c.xp_awarded == 40
    assert c.xp_cap_notice is not None and "600 weekly XP" in c.xp_cap_notice

    # `earn_xp_50` must STILL be at 0/50 (neither 0-XP capped quiz nor Slot 3's +40 quest XP advanced it!)
    q1_doc = isolated_db["user_daily_quests"].find_one({"quest_id": "dq:60:2026-12-22:1"})
    assert q1_doc["progress"] == 0
    assert q1_doc["status"] == "active"

    # Quest doc persists diminished xp_awarded and notice cleanly
    q3_doc = isolated_db["user_daily_quests"].find_one({"quest_id": "dq:60:2026-12-22:3"})
    assert q3_doc["status"] == "completed"
    assert q3_doc["xp_awarded"] == 40
    assert "600 weekly XP" in q3_doc["xp_cap_notice"]

    # Quest settlement did NOT burn a chapter quiz quota slot (`rewarded_chapter_quizzes` remains 0!)
    stats = get_daily_xp_stats(isolated_db, 60, day_key="2026-12-22")
    assert stats["weekly_eligible_xp"] == 620
    assert stats["rewarded_chapter_quizzes"] == 0

    tx_doc = isolated_db["xp_transactions"].find_one({"id": c.xp_transaction_id})
    assert tx_doc["source"] == "daily_quest"
    assert tx_doc["raw_amount"] == 60
    assert tx_doc["amount"] == 40
    assert tx_doc["multiplier"] == expected_mult
    assert tx_doc["counts_for_weekly"] is True
    assert isolated_db["users"].find_one({"id": 60})["xp"] == 50 + 580 + 40
    assert verify_ledger_integrity(isolated_db)["ok"] is True
