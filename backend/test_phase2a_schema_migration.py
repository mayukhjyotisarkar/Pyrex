"""Phase 2A Verification Suite: tzdata/IANA Support, Models, Indexes (No Quest TTL),
Verifiable-Only Migration Backfill, Idempotency, and Rollback.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from dotenv import load_dotenv
from pydantic import ValidationError
from pymongo.errors import DuplicateKeyError

load_dotenv(Path(__file__).resolve().parent / ".env", override=False)

from database import connect_db, ensure_indexes  # noqa: E402
from game_data import ACHIEVEMENTS_CATALOG, LEVEL_THRESHOLDS, MASCOT_STAGES  # noqa: E402
from migrations.migrate_phase2_streaks_quests import (  # noqa: E402
    run_phase2_migration,
    run_phase2_rollback,
    verify_phase2_schema_and_data,
)
from models import DailyActivityDoc, UserDailyQuestDoc, UserDoc  # noqa: E402
from xp_service import compute_day_key, compute_week_key, verify_ledger_integrity  # noqa: E402


@pytest.fixture()
def isolated_db():
    base_db = connect_db()
    tmp_name = f"pyrex_p2a_test_{uuid.uuid4().hex[:8]}"
    db = base_db.client[tmp_name]
    ensure_indexes(db)
    try:
        yield db
    finally:
        base_db.client.drop_database(tmp_name)


def test_tzdata_and_iana_dst_timezones_available():
    """Verify tzdata enables stdlib ZoneInfo across global IANA zones and DST transitions."""
    for tz_name in (
        "UTC",
        "America/New_York",
        "Asia/Kolkata",
        "Europe/London",
        "Australia/Sydney",
        "Pacific/Honolulu",
    ):
        tz = ZoneInfo(tz_name)
        assert tz.key == tz_name

    # Spring-forward 23-hour civil day in America/New_York (2026-03-08 -> 2026-03-09)
    ny = ZoneInfo("America/New_York")
    d_start = datetime(2026, 3, 8, 0, 0, 0, tzinfo=ny).astimezone(timezone.utc)
    d_end = datetime(2026, 3, 9, 0, 0, 0, tzinfo=ny).astimezone(timezone.utc)
    assert (d_end - d_start).total_seconds() == 23 * 3600
    assert (date(2026, 3, 9) - date(2026, 3, 8)).days == 1

    # Fall-back 25-hour civil day in America/New_York (2026-11-01 -> 2026-11-02)
    f_start = datetime(2026, 11, 1, 0, 0, 0, tzinfo=ny).astimezone(timezone.utc)
    f_end = datetime(2026, 11, 2, 0, 0, 0, tzinfo=ny).astimezone(timezone.utc)
    assert (f_end - f_start).total_seconds() == 25 * 3600
    assert (date(2026, 11, 2) - date(2026, 11, 1)).days == 1


def test_phase2a_models_defaults_validation_and_achievements():
    """Verify Phase 2A Pydantic models, defaults, and additive achievements preserve Phase 1 thresholds."""
    u = UserDoc(id=1, email="a@b.dev", username="alice", hashed_password="h")
    assert u.streak == 0
    assert u.longest_streak == 0
    assert u.last_qualifying_date is None
    assert u.timezone == "UTC"
    assert u.timezone_manually_set is False
    assert u.streak_freezes == 1
    assert u.max_streak_freezes == 2
    assert u.auto_freeze_enabled is True
    assert u.last_freeze_used_date is None
    assert u.last_freeze_refill_streak == 0

    act = DailyActivityDoc(
        user_id=1,
        local_date="2026-12-29",
        timezone="Asia/Kolkata",
        qualifying_actions_count=1,
        activity_types=["lesson"],
        activity_refs=["lesson:1"],
        streak_after_day=1,
    )
    assert act.qualified is True
    assert act.freeze_applied is False

    now = datetime.now(timezone.utc)
    q = UserDailyQuestDoc(
        quest_id="dq:1:2026-12-29:1",
        user_id=1,
        local_date="2026-12-29",
        timezone="Asia/Kolkata",
        slot=1,
        template_id="complete_lesson_1",
        category="lesson",
        difficulty="easy",
        title="Complete 1 New Lesson",
        description="Finish any uncompleted Python lesson today.",
        target=1,
        xp_reward=25,
        expires_at=now + timedelta(hours=12),
    )
    assert q.status == "active"
    assert q.xp_awarded == 0
    assert q.xp_transaction_id is None
    assert not hasattr(q, "claimed_at")

    # Invalid slot outside 1..3 rejected
    with pytest.raises(ValidationError):
        UserDailyQuestDoc(
            quest_id="dq:1:2026-12-29:4",
            user_id=1,
            local_date="2026-12-29",
            slot=4,
            template_id="x",
            category="lesson",
            title="Bad Slot",
            description="Invalid",
            target=1,
            xp_reward=25,
            expires_at=now + timedelta(hours=12),
        )

    # New Phase 2 achievements present; Phase 1 thresholds unchanged
    for ach_id in ("streak_3", "streak_7", "streak_30", "daily_quest_first", "daily_sweep"):
        assert ach_id in ACHIEVEMENTS_CATALOG
    assert LEVEL_THRESHOLDS == [0, 100, 250, 450, 700, 1000, 1350, 1750, 2200, 2700, 3300]
    assert [m["min_xp"] for m in MASCOT_STAGES] == [0, 180, 450, 850]


def test_phase2a_indexes_uniqueness_and_no_quest_ttl(isolated_db):
    """Verify all Phase 2A indexes enforce uniqueness and user_daily_quests has NO TTL index."""
    act_idx = isolated_db["daily_activity_log"].index_information()
    assert "uq_daily_activity_user_date" in act_idx
    assert "idx_daily_activity_user_date_desc" in act_idx

    quest_idx = isolated_db["user_daily_quests"].index_information()
    assert "uq_daily_quests_id" in quest_idx
    assert "uq_daily_quests_user_date_slot" in quest_idx
    assert "idx_daily_quests_user_date" in quest_idx
    assert "idx_daily_quests_user_status_exp" in quest_idx
    # Explicitly assert NO TTL index on user_daily_quests
    for idx_name, spec in quest_idx.items():
        assert "expireAfterSeconds" not in spec, f"Unexpected TTL index on user_daily_quests: {idx_name}"

    # Duplicate (user_id, local_date) rejected on daily_activity_log
    d1 = DailyActivityDoc(user_id=7, local_date="2026-12-29").model_dump()
    isolated_db["daily_activity_log"].insert_one(d1)
    with pytest.raises(DuplicateKeyError):
        isolated_db["daily_activity_log"].insert_one(
            DailyActivityDoc(user_id=7, local_date="2026-12-29").model_dump()
        )

    # Duplicate quest_id and duplicate (user_id, local_date, slot) rejected on user_daily_quests
    now = datetime.now(timezone.utc)
    q1 = UserDailyQuestDoc(
        quest_id="dq:7:2026-12-29:1",
        user_id=7,
        local_date="2026-12-29",
        slot=1,
        template_id="complete_lesson_1",
        category="lesson",
        title="Complete 1 lesson",
        description="Finish 1 lesson",
        target=1,
        xp_reward=25,
        expires_at=now + timedelta(hours=10),
    )
    isolated_db["user_daily_quests"].insert_one(q1.model_dump())
    with pytest.raises(DuplicateKeyError):
        isolated_db["user_daily_quests"].insert_one(q1.model_dump())

    q_dup_slot = q1.model_copy(update={"quest_id": "dq:7:2026-12-29:1_other"})
    with pytest.raises(DuplicateKeyError):
        isolated_db["user_daily_quests"].insert_one(q_dup_slot.model_dump())


def test_phase2a_migration_verifiable_backfill_only_and_rollback(isolated_db, tmp_path):
    """Verify migration preserves XP & longest_streak, NEVER infers dates from last_xp_at/xp_transactions,
    is idempotent, and rolls back cleanly.
    """
    now = datetime.now(timezone.utc)
    d_dec20 = datetime(2026, 12, 20, 14, 0, 0, tzinfo=timezone.utc)
    d_dec25 = datetime(2026, 12, 25, 10, 0, 0, tzinfo=timezone.utc)
    d_dec27 = datetime(2026, 12, 27, 16, 0, 0, tzinfo=timezone.utc)
    d_dec28 = datetime(2026, 12, 28, 7, 30, 0, tzinfo=timezone.utc)

    # Seed 4 Phase-1-style users (no Phase 2 streak fields yet)
    isolated_db["users"].insert_many(
        [
            {
                "id": 1,
                "email": "u1@pyrex.dev",
                "username": "u1_verified",
                "username_lower": "u1_verified",
                "hashed_password": "x",
                "xp": 145,
                "xp_version": 2,
                "last_xp_at": d_dec28,
                "streak": 1,
                "created_at": d_dec20,
            },
            {
                "id": 2,
                "email": "u2@pyrex.dev",
                "username": "u2_xp_only",
                "username_lower": "u2_xp_only",
                "hashed_password": "x",
                "xp": 100,
                "xp_version": 2,
                "last_xp_at": now,  # Must NOT be used to backfill last_qualifying_date!
                "streak": 5,
                "created_at": d_dec20,
            },
            {
                "id": 3,
                "email": "u3@pyrex.dev",
                "username": "u3_quiz_event",
                "username_lower": "u3_quiz_event",
                "hashed_password": "x",
                "xp": 200,
                "xp_version": 2,
                "last_xp_at": d_dec27,
                "streak": 9,
                "created_at": d_dec20,
            },
            {
                "id": 4,
                "email": "u4@pyrex.dev",
                "username": "u4_zero",
                "username_lower": "u4_zero",
                "hashed_password": "x",
                "xp": 50,
                "xp_version": 1,
                "last_xp_at": now,
                "streak": 0,
                "created_at": now,
            },
        ]
    )

    # Matching Phase 1 xp_transactions so Phase 1 ledger integrity starts clean
    def _mk_tx(tx_id: int, uid: int, amt: int, src: str, key: str, ts: datetime, weekly: bool = True):
        return {
            "id": tx_id,
            "user_id": uid,
            "amount": amt,
            "raw_amount": amt,
            "multiplier": 1.0,
            "source": src,
            "reference_id": key,
            "idempotency_key": key,
            "counts_for_weekly": weekly,
            "week_key": compute_week_key(ts),
            "day_key": compute_day_key(ts),
            "description": key,
            "metadata": {},
            "created_at": ts,
        }

    isolated_db["xp_transactions"].insert_many(
        [
            _mk_tx(1, 1, 90, "assessment", "assessment_complete:1", d_dec20),
            _mk_tx(2, 1, 55, "lesson", "lesson_complete:1:28", d_dec28),
            _mk_tx(3, 2, 50, "welcome", "welcome:2", d_dec20, weekly=False),
            _mk_tx(4, 2, 50, "lesson", "legacy_unverified:2", now),  # Arbitrary XP tx with no progress row!
            _mk_tx(5, 3, 200, "event", "event_complete:3:1", d_dec27),
            _mk_tx(6, 4, 50, "welcome", "welcome:4", now, weekly=False),
        ]
    )

    # Verified qualifying activities for u1 (user_progress + assessment)
    isolated_db["user_progress"].insert_many(
        [
            {"user_id": 1, "lesson_id": 1, "module_id": 1, "completed": True, "xp_earned": 25, "completed_at": d_dec20, "last_completed_at": d_dec20},
            {"user_id": 1, "lesson_id": 28, "module_id": 7, "completed": True, "xp_earned": 55, "completed_at": d_dec28, "last_completed_at": d_dec28},
        ]
    )
    isolated_db["assessments"].insert_one(
        {"id": 1, "user_id": 1, "self_rating": "skilled", "passed": True, "score": 5, "submitted_at": d_dec20}
    )

    # Non-qualifying records for u2 (must ALL be ignored!)
    isolated_db["quiz_sessions"].insert_many(
        [
            # Failed chapter quiz
            {"id": 10, "session_type": "module_quiz", "user_id": 2, "lesson_id": None, "passed": False, "total_questions": 5, "submitted_at": now},
            # Trivial 1-question passed quiz (< 3 questions)
            {"id": 11, "session_type": "module_quiz", "user_id": 2, "lesson_id": None, "passed": True, "total_questions": 1, "submitted_at": now},
        ]
    )
    isolated_db["assessments"].insert_one(
        {"id": 2, "user_id": 2, "self_rating": "new", "passed": True, "score": 0, "submitted_at": now}
    )
    isolated_db["event_entries"].insert_one(
        {"event_id": 1, "user_id": 2, "score": 20, "correct_count": 1, "total_questions": 4, "time_taken_seconds": 30, "submitted_at": now}
    )

    # Verified qualifying quiz (4 Qs passed) + event (75%) for u3
    isolated_db["quiz_sessions"].insert_one(
        {"id": 20, "session_type": "module_quiz", "user_id": 3, "lesson_id": None, "passed": True, "total_questions": 4, "submitted_at": d_dec25}
    )
    isolated_db["event_entries"].insert_one(
        {"event_id": 1, "user_id": 3, "score": 75, "correct_count": 3, "total_questions": 4, "time_taken_seconds": 40, "submitted_at": d_dec27}
    )

    # 1. Dry-run makes zero writes
    dry = run_phase2_migration(isolated_db, apply=False, backup_dir=tmp_path)
    assert dry["users_updated"] == 4
    assert dry["activity_logs_inserted"] == 4  # u1: 2 dates, u3: 2 dates; u2 & u4: 0!
    assert isolated_db["daily_activity_log"].count_documents({}) == 0
    assert "longest_streak" not in isolated_db["users"].find_one({"id": 1})

    # 2. Apply migration
    applied = run_phase2_migration(isolated_db, apply=True, backup_dir=tmp_path)
    backup_file = Path(applied["backup_path"])
    assert backup_file.exists()
    assert applied["after_verify"]["ok"] is True

    u1 = isolated_db["users"].find_one({"id": 1})
    u2 = isolated_db["users"].find_one({"id": 2})
    u3 = isolated_db["users"].find_one({"id": 3})
    u4 = isolated_db["users"].find_one({"id": 4})

    # u1: verified on 2026-12-20 & 2026-12-28
    assert u1["xp"] == 145
    assert u1["streak"] == 1
    assert u1["longest_streak"] == 1
    assert u1["last_qualifying_date"] == "2026-12-28"
    assert isolated_db["daily_activity_log"].count_documents({"user_id": 1}) == 2

    # u2: NO verified qualifying activity -> last_qualifying_date MUST be None!
    assert u2["xp"] == 100
    assert u2["streak"] == 5
    assert u2["longest_streak"] == 5
    assert u2["last_qualifying_date"] is None
    assert isolated_db["daily_activity_log"].count_documents({"user_id": 2}) == 0

    # u3: verified quiz (Dec 25) + event (Dec 27)
    assert u3["xp"] == 200
    assert u3["streak"] == 9
    assert u3["longest_streak"] == 9
    assert u3["last_qualifying_date"] == "2026-12-27"
    assert isolated_db["daily_activity_log"].count_documents({"user_id": 3}) == 2

    # u4: zero streak, welcome only -> last_qualifying_date None
    assert u4["xp"] == 50
    assert u4["streak"] == 0
    assert u4["longest_streak"] == 0
    assert u4["last_qualifying_date"] is None
    assert u4["streak_freezes"] == 1
    assert u4["max_streak_freezes"] == 2

    # Phase 1 XP ledger integrity 100% preserved
    assert verify_ledger_integrity(isolated_db)["ok"] is True

    # 3. Re-running migration is 100% idempotent and never overwrites the earlier backup
    second = run_phase2_migration(isolated_db, apply=True, backup_dir=tmp_path)
    second_backup = Path(second["backup_path"])
    assert second_backup != backup_file
    assert backup_file.exists()
    assert second_backup.exists()
    assert second["users_updated"] == 0
    assert second["activity_logs_inserted"] == 0
    assert verify_phase2_schema_and_data(isolated_db)["ok"] is True

    # 4. Rollback restores exact pre-Phase-2A state without touching xp_transactions
    rb = run_phase2_rollback(isolated_db, backup_file, drop_indexes=True)
    assert rb["restored_counts"]["users"] == 4
    assert rb["restored_counts"]["daily_activity_log"] == 0
    assert "longest_streak" not in isolated_db["users"].find_one({"id": 1})
    assert isolated_db["users"].find_one({"id": 1})["xp"] == 145
    assert isolated_db["xp_transactions"].count_documents({}) == 6
    assert rb["xp_ledger_audit"]["ok"] is True
