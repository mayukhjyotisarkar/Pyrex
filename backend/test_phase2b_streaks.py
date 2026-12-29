"""Phase 2B Verification Suite: Server-Authoritative Streak Engine & Freeze Mechanics.

Covers:
1. First qualifying activity & rejecting historical `streak`/`last_xp_at` as active proof.
2. Same-day repeated activity & ref deduplication.
3. Consecutive-day activity & atomic streak achievements.
4. One missed day with a freeze (exact protected date persisted, non-consecutive 2nd freeze).
5. Multiple missed days (gap >= 3 resets cleanly without consuming freezes).
6. Disabled auto-freeze.
7. Insufficient freeze inventory.
8. Seven-day active streak refill, max inventory cap (2), and refill after streak reset.
9. Concurrent requests attempting to consume or refill freezes + transaction rollback atomicity.
10. IANA timezone validation, 23h/25h DST transitions, midnight DST gap, 24h cooldown,
    westward clamping, and anti-resurrection (including 25-hour UTC+14 -> UTC-11 swing).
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
from models import DailyActivityDoc, UserDoc  # noqa: E402
from streak_service import (  # noqa: E402
    EXPIRED_TZ_BOUNDARY_REF,
    PENDING_FREEZE_REF,
    STREAK_CHAIN_START_REF,
    STREAK_FREEZE_REF,
    InvalidTimezoneError,
    TimezoneCooldownError,
    compute_verified_streak_ending_at,
    get_streak_status,
    is_qualifying_activity,
    next_local_midnight_utc,
    record_qualifying_activity,
    record_qualifying_activity_in_session,
    update_user_streak_preferences,
    validate_iana_timezone,
)
from xp_service import run_in_transaction  # noqa: E402


@pytest.fixture()
def isolated_db():
    base_db = connect_db()
    tmp_name = f"pyrex_p2b_test_{uuid.uuid4().hex[:8]}"
    db = base_db.client[tmp_name]
    ensure_indexes(db)
    try:
        yield db
    finally:
        base_db.client.drop_database(tmp_name)


def _insert_user(
    db,
    *,
    user_id: int = 1,
    username: str = "learner",
    streak: int = 0,
    longest_streak: int = 0,
    last_qualifying_date: str | None = None,
    last_xp_at: datetime | None = None,
    tz: str = "UTC",
    streak_freezes: int = 1,
    max_streak_freezes: int = 2,
    auto_freeze_enabled: bool = True,
    last_freeze_refill_streak: int = 0,
) -> UserDoc:
    u = UserDoc(
        id=user_id,
        email=f"{username}@pyrex.dev",
        username=username,
        hashed_password="h",
        xp=50,
        streak=streak,
        longest_streak=longest_streak,
        last_qualifying_date=last_qualifying_date,
        last_xp_at=last_xp_at,
        timezone=tz,
        streak_freezes=streak_freezes,
        max_streak_freezes=max_streak_freezes,
        auto_freeze_enabled=auto_freeze_enabled,
        last_freeze_refill_streak=last_freeze_refill_streak,
    )
    db["users"].insert_one(u.model_dump())
    return u


def _utc(y: int, m: int, d: int, h: int = 12, minute: int = 0) -> datetime:
    return datetime(y, m, d, h, minute, 0, tzinfo=timezone.utc)


def test_first_qualifying_activity_and_never_trusts_historical_streak_or_last_xp(isolated_db):
    """New users start at streak 0 -> first qualifying activity sets streak 1; historical
    `streak` or `last_xp_at` without verified activity logs NEVER count as an active streak.
    """
    # Qualifying activity predicate checks
    assert is_qualifying_activity("lesson", passed=True, first_completion=True) is True
    assert is_qualifying_activity("lesson", passed=True, first_completion=False, question_type="code") is True
    assert is_qualifying_activity("lesson", passed=True, first_completion=False, question_type="debugging") is True
    assert is_qualifying_activity("lesson", passed=True, first_completion=False, question_type="mcq") is False
    assert is_qualifying_activity("lesson", passed=False, first_completion=True) is False
    assert is_qualifying_activity("quiz", passed=True, total_questions=3) is True
    assert is_qualifying_activity("quiz", passed=True, total_questions=2) is False
    assert is_qualifying_activity("assessment", passed=True, score=1) is True
    assert is_qualifying_activity("assessment", passed=True, score=0) is False
    assert is_qualifying_activity("event", passed=True, total_questions=4, correct_count=2, timed_out=False) is True
    assert is_qualifying_activity("event", passed=True, total_questions=4, correct_count=1, timed_out=False) is False
    assert is_qualifying_activity("event", passed=True, total_questions=4, correct_count=4, timed_out=True) is False
    assert is_qualifying_activity("daily_quest", passed=True) is False

    # 1. Brand-new user
    _insert_user(isolated_db, user_id=1, username="fresh_user")
    t_day1 = _utc(2026, 12, 10, 15, 0)
    st0 = get_streak_status(isolated_db, 1, now_utc=t_day1)
    assert st0.current_streak == 0
    assert st0.longest_streak == 0
    assert st0.status == "not_started"
    assert st0.qualified_today is False
    assert st0.streak_freezes == 1

    res1 = record_qualifying_activity(
        isolated_db, user_id=1, activity_type="lesson", activity_ref="lesson:1", now_utc=t_day1
    )
    assert res1.current_streak == 1
    assert res1.longest_streak == 1
    assert res1.streak_incremented is True
    assert res1.streak_reset is False
    assert res1.freeze_used is False
    assert res1.freeze_refilled is False

    st1 = get_streak_status(isolated_db, 1, now_utc=t_day1)
    assert st1.current_streak == 1
    assert st1.status == "completed_today"
    assert st1.qualified_today is True
    assert st1.last_qualifying_date == "2026-12-10"

    # 2. Historical user with cached streak=9, last_xp_at=today, NO verified daily_activity_log
    _insert_user(
        isolated_db,
        user_id=2,
        username="legacy_unverified",
        streak=9,
        longest_streak=9,
        last_qualifying_date=None,
        last_xp_at=t_day1,
    )
    st_leg0 = get_streak_status(isolated_db, 2, now_utc=t_day1)
    assert st_leg0.current_streak == 0
    assert st_leg0.longest_streak == 9
    assert st_leg0.status == "expired"

    res_leg = record_qualifying_activity(
        isolated_db, user_id=2, activity_type="lesson", activity_ref="lesson:1", now_utc=t_day1
    )
    assert res_leg.current_streak == 1  # NEVER 10!
    assert res_leg.longest_streak == 9  # Historical longest preserved!
    assert isolated_db["users"].find_one({"id": 2})["streak"] == 1
    assert isolated_db["users"].find_one({"id": 2})["longest_streak"] == 9

    # 3. Historical user with cached streak=4, but only 1 verified log day yesterday (Dec 9)
    _insert_user(
        isolated_db,
        user_id=3,
        username="partial_verified",
        streak=4,
        longest_streak=4,
        last_qualifying_date="2026-12-09",
        last_xp_at=t_day1,
    )
    isolated_db["daily_activity_log"].insert_one(
        DailyActivityDoc(
            user_id=3,
            local_date="2026-12-09",
            qualified=True,
            qualifying_actions_count=1,
            activity_types=["lesson"],
            activity_refs=["lesson:1"],
            streak_after_day=4,
        ).model_dump()
    )
    st_part = get_streak_status(isolated_db, 3, now_utc=t_day1)
    assert st_part.current_streak == 1  # Strictly from verified log chain (Dec 9 only)
    assert st_part.longest_streak == 4
    assert st_part.status == "active_pending_today"

    res_part = record_qualifying_activity(
        isolated_db, user_id=3, activity_type="lesson", activity_ref="lesson:2", now_utc=t_day1
    )
    assert res_part.current_streak == 2  # Dec 9 + Dec 10 = 2 (NEVER 5!)
    assert res_part.longest_streak == 4


def test_same_day_repeated_activity_and_consecutive_days(isolated_db):
    """Repeated same-day activities never double-increment streaks; consecutive days extend & unlock achievements."""
    _insert_user(isolated_db, user_id=10, username="steady")

    # Day 1: 1st activity
    d1_a = record_qualifying_activity(
        isolated_db, user_id=10, activity_type="lesson", activity_ref="lesson:1", now_utc=_utc(2026, 12, 1, 9, 0)
    )
    assert d1_a.current_streak == 1
    assert d1_a.streak_incremented is True
    assert d1_a.qualifying_actions_today == 1

    # Day 1: exact same ref replayed -> idempotent no-op
    d1_dup = record_qualifying_activity(
        isolated_db, user_id=10, activity_type="lesson", activity_ref="lesson:1", now_utc=_utc(2026, 12, 1, 10, 0)
    )
    assert d1_dup.current_streak == 1
    assert d1_dup.streak_incremented is False
    assert d1_dup.already_recorded_ref is True
    assert d1_dup.qualifying_actions_today == 1

    # Day 1: second distinct activity -> count=2, streak still 1
    d1_b = record_qualifying_activity(
        isolated_db, user_id=10, activity_type="quiz", activity_ref="quiz_session:5", now_utc=_utc(2026, 12, 1, 18, 0)
    )
    assert d1_b.current_streak == 1
    assert d1_b.streak_incremented is False
    assert d1_b.already_recorded_ref is False
    assert d1_b.qualifying_actions_today == 2

    # Day 2 (morning before completing -> active_pending_today)
    st_d2_pre = get_streak_status(isolated_db, 10, now_utc=_utc(2026, 12, 2, 8, 0))
    assert st_d2_pre.current_streak == 1
    assert st_d2_pre.status == "active_pending_today"
    assert st_d2_pre.at_risk is True

    d2 = record_qualifying_activity(
        isolated_db, user_id=10, activity_type="lesson", activity_ref="lesson:2", now_utc=_utc(2026, 12, 2, 14, 0)
    )
    assert d2.current_streak == 2
    assert d2.longest_streak == 2
    assert d2.streak_incremented is True

    # Day 3 -> unlocks `streak_3` achievement atomically
    d3 = record_qualifying_activity(
        isolated_db, user_id=10, activity_type="lesson", activity_ref="lesson:3", now_utc=_utc(2026, 12, 3, 14, 0)
    )
    assert d3.current_streak == 3
    assert d3.longest_streak == 3
    assert [a.id for a in d3.new_achievements] == ["streak_3"]
    assert isolated_db["user_achievements"].count_documents({"user_id": 10, "achievement_id": "streak_3"}) == 1


def test_one_missed_day_with_freeze_persists_exact_date(isolated_db):
    """One freeze protects exactly one missed local calendar day, persists that exact date in
    `daily_activity_log`, and does not count the frozen day toward active streak length.
    """
    _insert_user(isolated_db, user_id=20, username="frost_guard", streak_freezes=2, max_streak_freezes=2)

    # Active Dec 1, Dec 2 -> active streak = 2
    record_qualifying_activity(isolated_db, user_id=20, activity_type="lesson", activity_ref="l:1", now_utc=_utc(2026, 12, 1))
    record_qualifying_activity(isolated_db, user_id=20, activity_type="lesson", activity_ref="l:2", now_utc=_utc(2026, 12, 2))

    # Miss Dec 3; check read-time status on Dec 4 (gap == 2)
    st_pre = get_streak_status(isolated_db, 20, now_utc=_utc(2026, 12, 4, 10, 0))
    assert st_pre.status == "freeze_protected"
    assert st_pre.current_streak == 2
    assert st_pre.freezes_needed_to_save == 1
    assert st_pre.pending_freeze_date == "2026-12-03"
    assert st_pre.streak_freezes == 2  # Read-only: not consumed yet!
    assert any(d.date == "2026-12-03" and d.state == "freeze_pending" for d in st_pre.recent_days)

    # Complete activity on Dec 4 -> consumes 1 freeze for 2026-12-03, active streak becomes 3 (NOT 4!)
    res = record_qualifying_activity(isolated_db, user_id=20, activity_type="lesson", activity_ref="l:3", now_utc=_utc(2026, 12, 4, 12, 0))
    assert res.freeze_used is True
    assert res.freeze_protected_date == "2026-12-03"
    assert res.streak_freezes == 1
    assert res.current_streak == 3  # Dec 1, Dec 2, Dec 4 (Dec 3 is freeze bridge only)
    assert res.longest_streak == 3
    assert [a.id for a in res.new_achievements] == ["streak_3"]

    frozen_doc = isolated_db["daily_activity_log"].find_one({"user_id": 20, "local_date": "2026-12-03"})
    assert frozen_doc is not None
    assert frozen_doc["qualified"] is False
    assert frozen_doc["freeze_applied"] is True
    assert isolated_db["users"].find_one({"id": 20})["last_freeze_used_date"] == "2026-12-03"

    # Miss Dec 5 (non-consecutive missed day, separated by active Dec 4) -> return Dec 6 uses 2nd freeze
    res2 = record_qualifying_activity(isolated_db, user_id=20, activity_type="lesson", activity_ref="l:4", now_utc=_utc(2026, 12, 6, 12, 0))
    assert res2.freeze_used is True
    assert res2.freeze_protected_date == "2026-12-05"
    assert res2.streak_freezes == 0
    assert res2.current_streak == 4

    st_post = get_streak_status(isolated_db, 20, now_utc=_utc(2026, 12, 6, 15, 0))
    assert any(d.date == "2026-12-03" and d.state == "frozen" for d in st_post.recent_days)
    assert any(d.date == "2026-12-05" and d.state == "frozen" for d in st_post.recent_days)


def test_multiple_missed_days_never_protected_even_with_two_freezes(isolated_db):
    """2+ consecutive missed days (gap >= 3) must reset cleanly without consuming any freezes."""
    _insert_user(isolated_db, user_id=21, username="two_missed", streak_freezes=2, max_streak_freezes=2)

    for day in (1, 2, 3):
        record_qualifying_activity(
            isolated_db, user_id=21, activity_type="lesson", activity_ref=f"l:{day}", now_utc=_utc(2026, 12, day)
        )

    # Miss BOTH Dec 4 and Dec 5 -> Dec 6 is gap == 3
    st = get_streak_status(isolated_db, 21, now_utc=_utc(2026, 12, 6, 9, 0))
    assert st.status == "expired"
    assert st.current_streak == 0
    assert st.longest_streak == 3
    assert st.freezes_needed_to_save == 0
    assert st.streak_freezes == 2

    res = record_qualifying_activity(
        isolated_db, user_id=21, activity_type="lesson", activity_ref="l:6", now_utc=_utc(2026, 12, 6, 12, 0)
    )
    assert res.streak_reset is True
    assert res.current_streak == 1
    assert res.longest_streak == 3
    assert res.freeze_used is False
    assert res.freeze_protected_date is None
    assert res.streak_freezes == 2  # Zero freezes wasted!
    assert isolated_db["daily_activity_log"].count_documents({"user_id": 21, "freeze_applied": True}) == 0


def test_disabled_auto_freeze_and_insufficient_freeze_inventory(isolated_db):
    """Verify gap == 2 resets cleanly when auto_freeze_enabled=False OR streak_freezes==0."""
    # Case A: auto_freeze_enabled=False with 2 freezes in inventory
    _insert_user(isolated_db, user_id=22, username="no_auto", streak_freezes=2, auto_freeze_enabled=False)
    record_qualifying_activity(isolated_db, user_id=22, activity_type="lesson", activity_ref="l:1", now_utc=_utc(2026, 12, 1))
    record_qualifying_activity(isolated_db, user_id=22, activity_type="lesson", activity_ref="l:2", now_utc=_utc(2026, 12, 2))

    st_a = get_streak_status(isolated_db, 22, now_utc=_utc(2026, 12, 4))
    assert st_a.status == "expired"
    assert st_a.current_streak == 0
    assert st_a.longest_streak == 2

    res_a = record_qualifying_activity(isolated_db, user_id=22, activity_type="lesson", activity_ref="l:4", now_utc=_utc(2026, 12, 4))
    assert res_a.streak_reset is True
    assert res_a.current_streak == 1
    assert res_a.longest_streak == 2
    assert res_a.freeze_used is False
    assert res_a.streak_freezes == 2  # Untouched!
    assert isolated_db["daily_activity_log"].count_documents({"user_id": 22, "freeze_applied": True}) == 0

    # Case B: auto_freeze_enabled=True with 0 freezes in inventory
    _insert_user(isolated_db, user_id=23, username="empty_inv", streak_freezes=0, auto_freeze_enabled=True)
    record_qualifying_activity(isolated_db, user_id=23, activity_type="lesson", activity_ref="l:1", now_utc=_utc(2026, 12, 1))
    record_qualifying_activity(isolated_db, user_id=23, activity_type="lesson", activity_ref="l:2", now_utc=_utc(2026, 12, 2))

    st_b = get_streak_status(isolated_db, 23, now_utc=_utc(2026, 12, 4))
    assert st_b.status == "expired"
    assert st_b.current_streak == 0

    res_b = record_qualifying_activity(isolated_db, user_id=23, activity_type="lesson", activity_ref="l:4", now_utc=_utc(2026, 12, 4))
    assert res_b.streak_reset is True
    assert res_b.current_streak == 1
    assert res_b.longest_streak == 2
    assert res_b.freeze_used is False
    assert res_b.streak_freezes == 0


def test_seven_day_refill_max_inventory_cap_and_post_reset_refill(isolated_db):
    """7-day active streak refills +1 freeze capped at 2, prevents duplicate refills,
    doesn't count frozen days toward the 7 active days, and allows refill on a new 7-day streak after reset.
    """
    _insert_user(isolated_db, user_id=30, username="seven_day", streak_freezes=1, max_streak_freezes=2)

    base = date(2026, 11, 1)
    # Active Days 1..6 -> still 1 freeze
    for i in range(6):
        d = base + timedelta(days=i)
        r = record_qualifying_activity(
            isolated_db, user_id=30, activity_type="lesson", activity_ref=f"d:{i+1}", now_utc=_utc(d.year, d.month, d.day)
        )
        assert r.freeze_refilled is False
        assert r.streak_freezes == 1

    # Active Day 7 -> refills +1 freeze (1 -> 2), unlocks streak_7
    d7 = base + timedelta(days=6)
    r7 = record_qualifying_activity(
        isolated_db, user_id=30, activity_type="lesson", activity_ref="d:7", now_utc=_utc(d7.year, d7.month, d7.day)
    )
    assert r7.current_streak == 7
    assert r7.freeze_refilled is True
    assert r7.streak_freezes == 2
    assert [a.id for a in r7.new_achievements] == ["streak_7"]
    assert isolated_db["users"].find_one({"id": 30})["last_freeze_refill_streak"] == 7

    # Same-day repeat on Day 7 -> NO duplicate refill
    r7_dup = record_qualifying_activity(
        isolated_db, user_id=30, activity_type="quiz", activity_ref="d:7b", now_utc=_utc(d7.year, d7.month, d7.day, 18, 0)
    )
    assert r7_dup.freeze_refilled is False
    assert r7_dup.streak_freezes == 2

    # Active Days 8..14 -> already at max cap 2, Day 14 does NOT exceed 2
    for i in range(7, 14):
        d = base + timedelta(days=i)
        r = record_qualifying_activity(
            isolated_db, user_id=30, activity_type="lesson", activity_ref=f"d:{i+1}", now_utc=_utc(d.year, d.month, d.day)
        )
        assert r.streak_freezes == 2
        assert r.freeze_refilled is False
    assert isolated_db["users"].find_one({"id": 30})["last_freeze_refill_streak"] == 14

    # Miss Day 15 (base + 14), return on Day 16 (base + 15) -> uses 1 freeze (2 -> 1), active streak = 15
    d16 = base + timedelta(days=15)
    r16 = record_qualifying_activity(
        isolated_db, user_id=30, activity_type="lesson", activity_ref="d:16", now_utc=_utc(d16.year, d16.month, d16.day)
    )
    assert r16.freeze_used is True
    assert r16.freeze_protected_date == (base + timedelta(days=14)).isoformat()
    assert r16.streak_freezes == 1
    assert r16.current_streak == 15  # 14 active + 1 active (frozen day is NOT an active day)

    # 6 more active days (base+16 .. base+21) -> active streak hits 21 -> refills 1 -> 2!
    for offset in range(16, 21):
        d = base + timedelta(days=offset)
        r = record_qualifying_activity(
            isolated_db, user_id=30, activity_type="lesson", activity_ref=f"d:{offset+1}", now_utc=_utc(d.year, d.month, d.day)
        )
        assert r.freeze_refilled is False
        assert r.streak_freezes == 1
    d22 = base + timedelta(days=21)
    r21 = record_qualifying_activity(
        isolated_db, user_id=30, activity_type="lesson", activity_ref="d:22", now_utc=_utc(d22.year, d22.month, d22.day)
    )
    assert r21.current_streak == 21
    assert r21.freeze_refilled is True
    assert r21.streak_freezes == 2
    assert isolated_db["users"].find_one({"id": 30})["last_freeze_refill_streak"] == 21

    # Now verify refill after a genuine streak reset (user spends freezes down to 0, resets, rebuilds 7 days)
    isolated_db["users"].update_one({"id": 30}, {"$set": {"streak_freezes": 0}})
    reset_start = d22 + timedelta(days=4)  # gap == 4 -> hard reset
    for k in range(6):
        d = reset_start + timedelta(days=k)
        rk = record_qualifying_activity(
            isolated_db, user_id=30, activity_type="lesson", activity_ref=f"new:{k+1}", now_utc=_utc(d.year, d.month, d.day)
        )
        assert rk.current_streak == k + 1
        assert rk.streak_freezes == 0
    d_new7 = reset_start + timedelta(days=6)
    r_new7 = record_qualifying_activity(
        isolated_db, user_id=30, activity_type="lesson", activity_ref="new:7", now_utc=_utc(d_new7.year, d_new7.month, d_new7.day)
    )
    assert r_new7.current_streak == 7
    assert r_new7.longest_streak == 21  # Historical longest still preserved!
    assert r_new7.freeze_refilled is True
    assert r_new7.streak_freezes == 1


def test_concurrent_freeze_consumption_refill_and_transaction_rollback(isolated_db):
    """8 parallel threads on a freeze day consume at most 1 freeze; 8 parallel threads on Day 7
    refill at most 1 freeze; aborted transactions roll back all streak & activity writes atomically.
    """
    # 1. Concurrent freeze consumption (gap == 2, starts with 2 freezes)
    _insert_user(isolated_db, user_id=40, username="race_consume", streak_freezes=2, max_streak_freezes=2)
    record_qualifying_activity(isolated_db, user_id=40, activity_type="lesson", activity_ref="seed:1", now_utc=_utc(2026, 12, 1))
    record_qualifying_activity(isolated_db, user_id=40, activity_type="lesson", activity_ref="seed:2", now_utc=_utc(2026, 12, 2))

    workers = 8
    barrier_c = Barrier(workers)

    def _consume_worker(i: int):
        barrier_c.wait()
        return record_qualifying_activity(
            isolated_db,
            user_id=40,
            activity_type="lesson",
            activity_ref=f"race_c:{i}",
            now_utc=_utc(2026, 12, 4, 12, i),
        )

    with ThreadPoolExecutor(max_workers=workers) as pool:
        outcomes_c = list(pool.map(_consume_worker, range(workers)))

    assert sum(1 for o in outcomes_c if o.freeze_used) == 1
    assert sum(1 for o in outcomes_c if o.streak_incremented) == 1
    u40 = isolated_db["users"].find_one({"id": 40})
    assert u40["streak_freezes"] == 1  # Consumed EXACTLY once (2 -> 1), never 0!
    assert u40["streak"] == 3
    assert isolated_db["daily_activity_log"].count_documents({"user_id": 40, "freeze_applied": True}) == 1
    dec4_log = isolated_db["daily_activity_log"].find_one({"user_id": 40, "local_date": "2026-12-04"})
    assert dec4_log["qualifying_actions_count"] == workers
    assert len(dec4_log["activity_refs"]) == workers

    # 2. Concurrent Day-7 refill (starts with 0 freezes after 6 consecutive verified days)
    _insert_user(isolated_db, user_id=41, username="race_refill", streak_freezes=0, max_streak_freezes=2)
    for day in range(1, 7):
        record_qualifying_activity(
            isolated_db, user_id=41, activity_type="lesson", activity_ref=f"seed:{day}", now_utc=_utc(2026, 12, day)
        )

    barrier_r = Barrier(workers)

    def _refill_worker(i: int):
        barrier_r.wait()
        return record_qualifying_activity(
            isolated_db,
            user_id=41,
            activity_type="lesson",
            activity_ref=f"race_r:{i}",
            now_utc=_utc(2026, 12, 7, 12, i),
        )

    with ThreadPoolExecutor(max_workers=workers) as pool:
        outcomes_r = list(pool.map(_refill_worker, range(workers)))

    assert sum(1 for o in outcomes_r if o.freeze_refilled) == 1
    assert sum(1 for o in outcomes_r if o.streak_incremented) == 1
    u41 = isolated_db["users"].find_one({"id": 41})
    assert u41["streak"] == 7
    assert u41["streak_freezes"] == 1  # Refilled EXACTLY once (0 -> 1), never 2!
    assert u41["last_freeze_refill_streak"] == 7
    assert isolated_db["user_achievements"].count_documents({"user_id": 41, "achievement_id": "streak_7"}) == 1
    dec7_log = isolated_db["daily_activity_log"].find_one({"user_id": 41, "local_date": "2026-12-07"})
    assert dec7_log["qualifying_actions_count"] == workers

    # 3. Mid-transaction failure rolls back ALL streak, freeze, activity log & achievement writes
    _insert_user(isolated_db, user_id=42, username="tx_abort", streak_freezes=1, max_streak_freezes=2)
    record_qualifying_activity(isolated_db, user_id=42, activity_type="lesson", activity_ref="s:1", now_utc=_utc(2026, 12, 1))
    record_qualifying_activity(isolated_db, user_id=42, activity_type="lesson", activity_ref="s:2", now_utc=_utc(2026, 12, 2))

    def _failing_tx(sess):
        record_qualifying_activity_in_session(
            isolated_db,
            sess,
            user_id=42,
            activity_type="lesson",
            activity_ref="s:4_abort",
            now_utc=_utc(2026, 12, 4),
        )
        raise RuntimeError("Simulated downstream failure after streak update")

    with pytest.raises(RuntimeError, match="Simulated downstream failure"):
        run_in_transaction(isolated_db, _failing_tx)

    u42 = isolated_db["users"].find_one({"id": 42})
    assert u42["streak"] == 2
    assert u42["streak_freezes"] == 1
    assert u42["last_qualifying_date"] == "2026-12-02"
    assert isolated_db["daily_activity_log"].find_one({"user_id": 42, "local_date": "2026-12-03"}) is None
    assert isolated_db["daily_activity_log"].find_one({"user_id": 42, "local_date": "2026-12-04"}) is None
    assert isolated_db["user_achievements"].count_documents({"user_id": 42, "achievement_id": "streak_3"}) == 0


def test_timezone_dst_boundaries_cooldown_clamping_and_anti_resurrection(isolated_db):
    """Verify IANA validation, 23h/25h DST transitions, midnight DST gap, 24h cooldown,
    westward clamping, and anti-resurrection (including extreme UTC+14 -> UTC-11 swing).
    """
    # 1. IANA validation
    assert validate_iana_timezone("America/New_York") == "America/New_York"
    assert validate_iana_timezone("Asia/Kolkata") == "Asia/Kolkata"
    for bad in ("", "GMT+5", "UTC+05:30", "Mars/Olympus", "Not/A_Zone"):
        with pytest.raises(InvalidTimezoneError):
            validate_iana_timezone(bad)

    # 2. America/New_York Spring-Forward (2026-03-08 is a 23-hour civil day)
    ny = ZoneInfo("America/New_York")
    m_sf_start = next_local_midnight_utc(date(2026, 3, 7), "America/New_York")
    m_sf_end = next_local_midnight_utc(date(2026, 3, 8), "America/New_York")
    assert (m_sf_end - m_sf_start).total_seconds() == 23 * 3600

    _insert_user(isolated_db, user_id=50, username="ny_dst", tz="America/New_York")
    # 2026-03-08 23:30 EDT == 2026-03-09 03:30 UTC -> local date 2026-03-08
    r_sf1 = record_qualifying_activity(
        isolated_db, user_id=50, activity_type="lesson", activity_ref="sf:1", now_utc=_utc(2026, 3, 9, 3, 30)
    )
    assert r_sf1.local_date == "2026-03-08"
    assert r_sf1.current_streak == 1

    # 2026-03-09 00:15 EDT == 2026-03-09 04:15 UTC -> local date 2026-03-09 (45 mins later, next civil day!)
    r_sf2 = record_qualifying_activity(
        isolated_db, user_id=50, activity_type="lesson", activity_ref="sf:2", now_utc=_utc(2026, 3, 9, 4, 15)
    )
    assert r_sf2.local_date == "2026-03-09"
    assert r_sf2.current_streak == 2

    # 3. America/New_York Fall-Back (2026-11-01 is a 25-hour civil day)
    m_fb_start = next_local_midnight_utc(date(2026, 10, 31), "America/New_York")
    m_fb_end = next_local_midnight_utc(date(2026, 11, 1), "America/New_York")
    assert (m_fb_end - m_fb_start).total_seconds() == 25 * 3600

    _insert_user(isolated_db, user_id=51, username="ny_fb", tz="America/New_York")
    # 2026-11-01 00:30 EDT (04:30 UTC) and 2026-11-01 23:30 EST (Nov 2 04:30 UTC) are 24h apart, SAME civil day!
    r_fb1 = record_qualifying_activity(
        isolated_db, user_id=51, activity_type="lesson", activity_ref="fb:1", now_utc=_utc(2026, 11, 1, 4, 30)
    )
    r_fb2 = record_qualifying_activity(
        isolated_db, user_id=51, activity_type="lesson", activity_ref="fb:2", now_utc=_utc(2026, 11, 2, 4, 30)
    )
    assert r_fb1.local_date == "2026-11-01"
    assert r_fb2.local_date == "2026-11-01"
    assert r_fb2.current_streak == 1  # Same 25-hour civil day -> still 1!
    assert r_fb2.qualifying_actions_today == 2

    # 2026-11-02 00:10 EST == 2026-11-02 05:10 UTC -> local date 2026-11-02 -> streak 2
    r_fb3 = record_qualifying_activity(
        isolated_db, user_id=51, activity_type="lesson", activity_ref="fb:3", now_utc=_utc(2026, 11, 2, 5, 10)
    )
    assert r_fb3.local_date == "2026-11-02"
    assert r_fb3.current_streak == 2

    # 4. Midnight DST spring-forward gap (America/Havana 2026-03-08 skips 00:00 -> 01:00)
    havana = ZoneInfo("America/Havana")
    hav_mid = next_local_midnight_utc(date(2026, 3, 7), "America/Havana")
    assert hav_mid.astimezone(havana).date() == date(2026, 3, 8)
    assert ny.key == "America/New_York"

    # 5. Half-hour offset timezone (Asia/Kolkata UTC+5:30)
    _insert_user(isolated_db, user_id=52, username="ist_user", tz="Asia/Kolkata")
    r_ist = record_qualifying_activity(
        isolated_db, user_id=52, activity_type="lesson", activity_ref="ist:1", now_utc=_utc(2026, 12, 28, 18, 45)
    )
    assert r_ist.local_date == "2026-12-29"  # 2026-12-29 00:15 IST

    # 6. Auto-sync, 24h manual cooldown, and westward clamping
    _insert_user(isolated_db, user_id=53, username="tz_hopper", tz="UTC")
    t_now = _utc(2026, 12, 28, 16, 0)  # 2026-12-29 01:00 JST / 2026-12-28 08:00 PST
    # Silent auto-sync from UTC -> Asia/Tokyo does NOT burn 24h cooldown
    st_auto = update_user_streak_preferences(
        isolated_db, user_id=53, timezone_name="Asia/Tokyo", auto_detected=True, now_utc=t_now
    )
    assert st_auto.timezone == "Asia/Tokyo"
    assert st_auto.timezone_can_change_at is None

    r_jst = record_qualifying_activity(
        isolated_db, user_id=53, activity_type="lesson", activity_ref="jst:1", now_utc=t_now
    )
    assert r_jst.local_date == "2026-12-29"
    assert r_jst.current_streak == 1

    # Manual switch westward to America/Los_Angeles (where local date is 2026-12-28)
    st_la = update_user_streak_preferences(
        isolated_db, user_id=53, timezone_name="America/Los_Angeles", auto_detected=False, now_utc=t_now + timedelta(minutes=5)
    )
    assert st_la.timezone == "America/Los_Angeles"
    assert st_la.timezone_can_change_at is not None

    # Another manual change within 24h is rejected
    with pytest.raises(TimezoneCooldownError):
        update_user_streak_preferences(
            isolated_db, user_id=53, timezone_name="UTC", auto_detected=False, now_utc=t_now + timedelta(hours=2)
        )

    # Auto-detect cannot overwrite manually set timezone
    st_ignored = update_user_streak_preferences(
        isolated_db, user_id=53, timezone_name="Europe/London", auto_detected=True, now_utc=t_now + timedelta(hours=3)
    )
    assert st_ignored.timezone == "America/Los_Angeles"

    # Completing activity right after westward switch clamps to 2026-12-29 -> stays streak 1 (no phantom day!)
    r_la = record_qualifying_activity(
        isolated_db, user_id=53, activity_type="lesson", activity_ref="la:1", now_utc=t_now + timedelta(minutes=10)
    )
    assert r_la.local_date == "2026-12-29"
    assert r_la.current_streak == 1
    assert r_la.qualifying_actions_today == 2

    # 7. Anti-resurrection on expired streak (including extreme UTC+14 -> UTC-11 25-hour IDL swing!)
    _insert_user(isolated_db, user_id=54, username="idl_expired", tz="Pacific/Kiritimati", streak_freezes=0)
    # Active Dec 24 & Dec 25 in Pacific/Kiritimati (UTC+14) -> streak 2
    record_qualifying_activity(isolated_db, user_id=54, activity_type="lesson", activity_ref="k:24", now_utc=_utc(2026, 12, 23, 12, 0))
    record_qualifying_activity(isolated_db, user_id=54, activity_type="lesson", activity_ref="k:25", now_utc=_utc(2026, 12, 24, 12, 0))

    # At 2026-12-26 10:30 UTC: Kiritimati is 2026-12-27 00:30 (gap==2, 0 freezes -> EXPIRED!)
    # while Pacific/Midway (UTC-11) is STILL 2026-12-25 23:30!
    t_expired = _utc(2026, 12, 26, 10, 30)
    st_pre_idl = get_streak_status(isolated_db, 54, now_utc=t_expired)
    assert st_pre_idl.status == "expired"
    assert st_pre_idl.current_streak == 0
    assert st_pre_idl.longest_streak == 2

    st_after_idl = update_user_streak_preferences(
        isolated_db, user_id=54, timezone_name="Pacific/Midway", auto_detected=False, now_utc=t_expired
    )
    assert st_after_idl.status == "expired"
    assert st_after_idl.current_streak == 0  # NOT resurrected!
    assert st_after_idl.longest_streak == 2

    # Activity 5 mins later in Midway (2026-12-25 23:35 Midway) starts fresh streak=1 (NEVER chains to Dec 24!)
    r_idl = record_qualifying_activity(
        isolated_db, user_id=54, activity_type="lesson", activity_ref="m:25", now_utc=t_expired + timedelta(minutes=5)
    )
    assert r_idl.current_streak == 1
    assert r_idl.longest_streak == 2
    assert r_idl.streak_reset is True

    # Next day in Midway (2026-12-26 10:00 Midway == 2026-12-26 21:00 UTC) -> streak=2 (NOT 3!)
    r_idl_next = record_qualifying_activity(
        isolated_db, user_id=54, activity_type="lesson", activity_ref="m:26", now_utc=_utc(2026, 12, 26, 21, 0)
    )
    assert r_idl_next.current_streak == 2
    assert r_idl_next.longest_streak == 2


def test_pending_freeze_westward_tz_change_and_settlement(isolated_db):
    """Pending freeze followed by westward timezone change stays `freeze_protected`,
    does not consume a freeze on read or tz change, and settles against the original
    missed date & original timezone when qualifying activity occurs (or expires cleanly
    if the original recovery deadline passes).
    """
    # Case A: Westward switch (UTC -> Pacific/Honolulu) followed by qualifying activity
    _insert_user(isolated_db, user_id=60, username="west_pending", tz="UTC", streak_freezes=2, max_streak_freezes=2)
    record_qualifying_activity(isolated_db, user_id=60, activity_type="lesson", activity_ref="w:1", now_utc=_utc(2026, 12, 24))
    record_qualifying_activity(isolated_db, user_id=60, activity_type="lesson", activity_ref="w:2", now_utc=_utc(2026, 12, 25))

    # Missed 2026-12-26 (UTC). At 2026-12-27 01:00 UTC -> freeze_protected (not consumed!)
    t_switch = _utc(2026, 12, 27, 1, 0)
    st_before = get_streak_status(isolated_db, 60, now_utc=t_switch)
    assert st_before.status == "freeze_protected"
    assert st_before.pending_freeze_date == "2026-12-26"
    assert st_before.pending_freeze_timezone == "UTC"
    assert st_before.streak_freezes == 2

    # Manual switch westward to Pacific/Honolulu (local wall time is 2026-12-26 15:00 HST!)
    st_after_tz = update_user_streak_preferences(
        isolated_db, user_id=60, timezone_name="Pacific/Honolulu", auto_detected=False, now_utc=t_switch
    )
    assert st_after_tz.timezone == "Pacific/Honolulu"
    assert st_after_tz.status == "freeze_protected"  # MUST NOT drop back to active_pending_today!
    assert st_after_tz.current_streak == 2
    assert st_after_tz.freezes_needed_to_save == 1
    assert st_after_tz.pending_freeze_date == "2026-12-26"
    assert st_after_tz.pending_freeze_timezone == "UTC"
    assert st_after_tz.streak_freezes == 2  # NOT consumed on timezone change!
    assert st_after_tz.timezone_can_change_at is not None
    assert any(d.date == "2026-12-26" and d.state == "freeze_pending" for d in st_after_tz.recent_days)

    # Repeated streak checks consume zero freezes
    st_check = get_streak_status(isolated_db, 60, now_utc=t_switch + timedelta(minutes=5))
    assert st_check.status == "freeze_protected"
    assert st_check.streak_freezes == 2
    pending_row = isolated_db["daily_activity_log"].find_one({"user_id": 60, "local_date": "2026-12-26"})
    assert pending_row is not None
    assert pending_row["timezone"] == "UTC"
    assert pending_row["qualified"] is False
    assert pending_row["freeze_applied"] is False
    assert PENDING_FREEZE_REF in pending_row["activity_refs"]

    # Qualifying activity at 2026-12-27 01:15 UTC (2026-12-26 15:15 HST) settles 2026-12-26 (UTC)
    res_settle = record_qualifying_activity(
        isolated_db, user_id=60, activity_type="lesson", activity_ref="w:3", now_utc=t_switch + timedelta(minutes=15)
    )
    assert res_settle.freeze_used is True
    assert res_settle.freeze_protected_date == "2026-12-26"
    assert res_settle.freeze_protected_timezone == "UTC"
    assert res_settle.streak_freezes == 1  # Consumed once (2 -> 1)
    assert res_settle.local_date == "2026-12-27"
    assert res_settle.current_streak == 3
    assert res_settle.longest_streak == 3

    settled_row = isolated_db["daily_activity_log"].find_one({"user_id": 60, "local_date": "2026-12-26"})
    assert settled_row["timezone"] == "UTC"  # Original timezone preserved!
    assert settled_row["qualified"] is False
    assert settled_row["freeze_applied"] is True
    assert settled_row["activity_refs"] == [STREAK_FREEZE_REF]

    # Another activity 2 hours later (2026-12-26 17:15 HST) is same-day repeat (no extra freeze!)
    res_repeat = record_qualifying_activity(
        isolated_db, user_id=60, activity_type="quiz", activity_ref="w:4", now_utc=t_switch + timedelta(hours=2, minutes=15)
    )
    assert res_repeat.freeze_used is False
    assert res_repeat.streak_freezes == 1
    assert res_repeat.current_streak == 3
    assert res_repeat.qualifying_actions_today == 2

    # Case B: Westward switch cannot extend past the original UTC recovery deadline (2026-12-27 UTC)
    _insert_user(isolated_db, user_id=61, username="west_expire", tz="UTC", streak_freezes=1, max_streak_freezes=2)
    record_qualifying_activity(isolated_db, user_id=61, activity_type="lesson", activity_ref="we:1", now_utc=_utc(2026, 12, 24))
    record_qualifying_activity(isolated_db, user_id=61, activity_type="lesson", activity_ref="we:2", now_utc=_utc(2026, 12, 25))
    update_user_streak_preferences(
        isolated_db, user_id=61, timezone_name="Pacific/Honolulu", auto_detected=False, now_utc=_utc(2026, 12, 27, 1, 0)
    )
    # At 2026-12-28 00:30 UTC (still 2026-12-27 14:30 HST!), original UTC recovery day has ended -> expired!
    st_exp = get_streak_status(isolated_db, 61, now_utc=_utc(2026, 12, 28, 0, 30))
    assert st_exp.status == "expired"
    assert st_exp.current_streak == 0
    assert st_exp.streak_freezes == 1

    res_exp = record_qualifying_activity(
        isolated_db, user_id=61, activity_type="lesson", activity_ref="we:3", now_utc=_utc(2026, 12, 28, 0, 35)
    )
    assert res_exp.streak_reset is True
    assert res_exp.current_streak == 1
    assert res_exp.longest_streak == 2
    assert res_exp.freeze_used is False
    assert res_exp.streak_freezes == 1  # Freeze untouched!
    assert isolated_db["daily_activity_log"].find_one({"user_id": 61, "local_date": "2026-12-26"}) is None


def test_pending_freeze_eastward_tz_change_same_day_and_cross_midnight(isolated_db):
    """Eastward timezone change while pending preserves context when still on the recovery day,
    or expires cleanly without consuming a freeze if crossing midnight creates a 2+ missed-day gap.
    """
    # Sub-case A: Same recovery day (UTC 01:00 -> Asia/Tokyo 10:00, both 2026-12-27)
    _insert_user(isolated_db, user_id=62, username="east_same", tz="UTC", streak_freezes=1, max_streak_freezes=2)
    record_qualifying_activity(isolated_db, user_id=62, activity_type="lesson", activity_ref="es:1", now_utc=_utc(2026, 12, 24))
    record_qualifying_activity(isolated_db, user_id=62, activity_type="lesson", activity_ref="es:2", now_utc=_utc(2026, 12, 25))

    t_same = _utc(2026, 12, 27, 1, 0)  # 2026-12-27 10:00 JST
    st_east = update_user_streak_preferences(
        isolated_db, user_id=62, timezone_name="Asia/Tokyo", auto_detected=False, now_utc=t_same
    )
    assert st_east.status == "freeze_protected"
    assert st_east.pending_freeze_date == "2026-12-26"
    assert st_east.pending_freeze_timezone == "UTC"
    assert st_east.streak_freezes == 1  # Not consumed yet!

    res_east = record_qualifying_activity(
        isolated_db, user_id=62, activity_type="lesson", activity_ref="es:3", now_utc=t_same + timedelta(minutes=15)
    )
    assert res_east.freeze_used is True
    assert res_east.freeze_protected_date == "2026-12-26"
    assert res_east.freeze_protected_timezone == "UTC"
    assert res_east.local_date == "2026-12-27"
    assert res_east.current_streak == 3
    assert res_east.streak_freezes == 0
    frozen_doc = isolated_db["daily_activity_log"].find_one({"user_id": 62, "local_date": "2026-12-26"})
    assert frozen_doc["timezone"] == "UTC"
    assert frozen_doc["freeze_applied"] is True

    # Sub-case B: Eastward crosses midnight into 2026-12-28 JST (UTC 18:00 -> JST 03:00+1, gap == 3)
    _insert_user(isolated_db, user_id=63, username="east_cross", tz="UTC", streak_freezes=2, max_streak_freezes=2)
    record_qualifying_activity(isolated_db, user_id=63, activity_type="lesson", activity_ref="ec:1", now_utc=_utc(2026, 12, 24))
    record_qualifying_activity(isolated_db, user_id=63, activity_type="lesson", activity_ref="ec:2", now_utc=_utc(2026, 12, 25))

    t_cross = _utc(2026, 12, 27, 18, 0)  # 2026-12-28 03:00 JST (2 consecutive missed days: Dec 26 & Dec 27)
    st_cross = update_user_streak_preferences(
        isolated_db, user_id=63, timezone_name="Asia/Tokyo", auto_detected=False, now_utc=t_cross
    )
    assert st_cross.status == "expired"
    assert st_cross.current_streak == 0
    assert st_cross.longest_streak == 2
    assert st_cross.streak_freezes == 2  # Zero freezes wasted!
    assert isolated_db["daily_activity_log"].count_documents({"user_id": 63, "freeze_applied": True}) == 0

    res_cross = record_qualifying_activity(
        isolated_db, user_id=63, activity_type="lesson", activity_ref="ec:3", now_utc=t_cross + timedelta(minutes=15)
    )
    assert res_cross.streak_reset is True
    assert res_cross.current_streak == 1
    assert res_cross.longest_streak == 2
    assert res_cross.freeze_used is False
    assert res_cross.streak_freezes == 2


def test_pending_freeze_auto_freeze_disabled_before_settlement(isolated_db):
    """Disabling auto-freeze after entering pending-freeze + westward switch causes expiry
    without consuming a freeze and prevents Honolulu's local date from resurrecting the streak.
    """
    _insert_user(isolated_db, user_id=64, username="west_disable", tz="UTC", streak_freezes=1, max_streak_freezes=2)
    record_qualifying_activity(isolated_db, user_id=64, activity_type="lesson", activity_ref="wd:1", now_utc=_utc(2026, 12, 24))
    record_qualifying_activity(isolated_db, user_id=64, activity_type="lesson", activity_ref="wd:2", now_utc=_utc(2026, 12, 25))

    t0 = _utc(2026, 12, 27, 1, 0)
    st_tz = update_user_streak_preferences(
        isolated_db, user_id=64, timezone_name="Pacific/Honolulu", auto_detected=False, now_utc=t0
    )
    assert st_tz.status == "freeze_protected"
    assert st_tz.streak_freezes == 1

    # Disable auto-freeze before completing any qualifying activity
    st_off = update_user_streak_preferences(
        isolated_db, user_id=64, auto_freeze_enabled=False, now_utc=t0 + timedelta(minutes=5)
    )
    assert st_off.auto_freeze_enabled is False
    assert st_off.status == "expired"
    assert st_off.current_streak == 0
    assert st_off.streak_freezes == 1

    # Qualifying activity at 2026-12-27 01:10 UTC (still 2026-12-26 15:10 HST!) resets cleanly to 1
    res = record_qualifying_activity(
        isolated_db, user_id=64, activity_type="lesson", activity_ref="wd:3", now_utc=t0 + timedelta(minutes=10)
    )
    assert res.streak_reset is True
    assert res.current_streak == 1
    assert res.longest_streak == 2
    assert res.freeze_used is False
    assert res.streak_freezes == 1  # Untouched!
    assert isolated_db["daily_activity_log"].find_one({"user_id": 64, "local_date": "2026-12-26"}) is None


def test_pending_freeze_repeated_tz_changes_and_concurrent_duplicate_settlement(isolated_db):
    """Repeated timezone changes preserve original pending context & enforce 24h cooldown;
    8 concurrent threads settling the pending freeze consume exactly 1 freeze.
    """
    _insert_user(isolated_db, user_id=65, username="west_race", tz="UTC", streak_freezes=2, max_streak_freezes=2)
    record_qualifying_activity(isolated_db, user_id=65, activity_type="lesson", activity_ref="wr:1", now_utc=_utc(2026, 12, 24))
    record_qualifying_activity(isolated_db, user_id=65, activity_type="lesson", activity_ref="wr:2", now_utc=_utc(2026, 12, 25))

    t0 = _utc(2026, 12, 27, 1, 0)
    # 1st switch: silent auto-detect UTC -> America/New_York (does not burn manual cooldown)
    st1 = update_user_streak_preferences(
        isolated_db, user_id=65, timezone_name="America/New_York", auto_detected=True, now_utc=t0
    )
    assert st1.status == "freeze_protected"
    assert st1.pending_freeze_date == "2026-12-26"
    assert st1.pending_freeze_timezone == "UTC"
    assert st1.streak_freezes == 2

    # 2nd switch: manual switch America/New_York -> Pacific/Honolulu still preserves ORIGINAL UTC context!
    st2 = update_user_streak_preferences(
        isolated_db, user_id=65, timezone_name="Pacific/Honolulu", auto_detected=False, now_utc=t0 + timedelta(minutes=2)
    )
    assert st2.status == "freeze_protected"
    assert st2.pending_freeze_date == "2026-12-26"
    assert st2.pending_freeze_timezone == "UTC"
    assert st2.streak_freezes == 2

    # 3rd switch: manual switch within 24h blocked by cooldown
    with pytest.raises(TimezoneCooldownError):
        update_user_streak_preferences(
            isolated_db, user_id=65, timezone_name="America/Los_Angeles", auto_detected=False, now_utc=t0 + timedelta(hours=1)
        )

    # 8 concurrent threads race to settle the same pending freeze after the timezone switch
    workers = 8
    barrier = Barrier(workers)

    def _settle_worker(i: int):
        barrier.wait()
        return record_qualifying_activity(
            isolated_db,
            user_id=65,
            activity_type="lesson",
            activity_ref=f"wr_settle:{i}",
            now_utc=t0 + timedelta(minutes=10, seconds=i),
        )

    with ThreadPoolExecutor(max_workers=workers) as pool:
        outcomes = list(pool.map(_settle_worker, range(workers)))

    assert sum(1 for o in outcomes if o.freeze_used) == 1
    assert sum(1 for o in outcomes if o.streak_incremented) == 1
    winner = next(o for o in outcomes if o.freeze_used)
    assert winner.freeze_protected_date == "2026-12-26"
    assert winner.freeze_protected_timezone == "UTC"

    u65 = isolated_db["users"].find_one({"id": 65})
    assert u65["streak_freezes"] == 1  # Consumed EXACTLY once (2 -> 1), never 0!
    assert u65["streak"] == 3
    assert u65["last_freeze_used_date"] == "2026-12-26"
    assert isolated_db["daily_activity_log"].count_documents({"user_id": 65, "freeze_applied": True}) == 1
    dec26 = isolated_db["daily_activity_log"].find_one({"user_id": 65, "local_date": "2026-12-26"})
    assert dec26["timezone"] == "UTC"
    assert dec26["freeze_applied"] is True
    dec27 = isolated_db["daily_activity_log"].find_one({"user_id": 65, "local_date": "2026-12-27"})
    assert dec27["qualifying_actions_count"] == workers


def test_compute_verified_streak_historical_multi_freeze_and_boundary_chains():
    """Inspect `compute_verified_streak_ending_at` across multi-freeze historical chains,
    orphan freezes, consecutive freezes, unsettled pending rows, and expired/reset boundaries.
    """
    def _q(refs: list[str] | None = None) -> dict:
        return {"qualified": True, "freeze_applied": False, "activity_refs": refs or ["lesson:1"]}

    def _f() -> dict:
        return {"qualified": False, "freeze_applied": True, "activity_refs": [STREAK_FREEZE_REF]}

    def _p() -> dict:
        return {"qualified": False, "freeze_applied": False, "activity_refs": [PENDING_FREEZE_REF]}

    # 1. Multiple non-consecutive freezes across an 8-day span: 5 qualified + 3 single-day freezes -> 5
    multi_freeze = {
        date(2026, 12, 1): _q(),
        date(2026, 12, 2): _f(),
        date(2026, 12, 3): _q(),
        date(2026, 12, 4): _f(),
        date(2026, 12, 5): _q(),
        date(2026, 12, 6): _q(),
        date(2026, 12, 7): _f(),
        date(2026, 12, 8): _q(),
    }
    assert compute_verified_streak_ending_at(multi_freeze, date(2026, 12, 8)) == 5

    # 2. Leading orphan freeze before first qualified day adds 0 phantom days
    orphan_freeze = {
        date(2026, 12, 1): _f(),
        date(2026, 12, 2): _q(),
        date(2026, 12, 3): _f(),
        date(2026, 12, 4): _q(),
    }
    assert compute_verified_streak_ending_at(orphan_freeze, date(2026, 12, 4)) == 2

    # 3. Two consecutive freeze rows (defensive guard against corrupted data) must break the walk
    consecutive_freezes = {
        date(2026, 12, 1): _q(),
        date(2026, 12, 2): _f(),
        date(2026, 12, 3): _f(),
        date(2026, 12, 4): _q(),
    }
    assert compute_verified_streak_ending_at(consecutive_freezes, date(2026, 12, 4)) == 1

    # 4. Unsettled pending-freeze row NEVER counts as an applied freeze bridge
    pending_unsettled = {
        date(2026, 12, 1): _q(),
        date(2026, 12, 2): _p(),
        date(2026, 12, 3): _q(),
    }
    assert compute_verified_streak_ending_at(pending_unsettled, date(2026, 12, 3)) == 1

    # 5. Expired boundary stops backward walk even across a subsequent freeze
    expired_before_freeze = {
        date(2026, 12, 1): _q([EXPIRED_TZ_BOUNDARY_REF]),
        date(2026, 12, 2): _f(),
        date(2026, 12, 3): _q(),
    }
    assert compute_verified_streak_ending_at(expired_before_freeze, date(2026, 12, 3)) == 1

    # 6. `streak_chain_start` counts itself + newer days across freezes, but stops before earlier days
    chain_start_with_freeze = {
        date(2026, 12, 1): _q(),
        date(2026, 12, 2): _q(["lesson:2", STREAK_CHAIN_START_REF]),
        date(2026, 12, 3): _f(),
        date(2026, 12, 4): _q(),
    }
    assert compute_verified_streak_ending_at(chain_start_with_freeze, date(2026, 12, 4)) == 2

