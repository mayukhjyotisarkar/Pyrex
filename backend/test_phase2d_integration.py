"""Phase 2D End-to-End Backend Integration Suite:
Endpoints (`/api/streak`, `/api/profile/timezone`, `/api/quests/daily`, `/api/dashboard`),
atomic streak + quest + XP wiring across lessons, chapter quizzes, assessments, and events,
legacy event fallback question hashes, failed-submission isolation, mid-transaction rollback,
and HTTP concurrency safety.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
import shutil
import uuid

import pytest
from dotenv import load_dotenv
from fastapi.testclient import TestClient

load_dotenv(Path(__file__).resolve().parent / ".env", override=False)
_TEST_DB_NAME = f"pyrex_p2d_test_{uuid.uuid4().hex[:8]}"
os.environ["MONGODB_DB_NAME"] = _TEST_DB_NAME
os.environ["PYREX_SKIP_DEMO_SEED"] = "1"
os.environ["PYREX_DISABLE_GEMINI"] = "1"
os.environ["PYREX_DISABLE_RATE_LIMIT"] = "1"
_TEST_TMP_DIR = Path(__file__).resolve().parent / f"_test_p2d_{uuid.uuid4().hex[:6]}"
os.environ["PYREX_CURRICULUM_PDF_PATH"] = str(_TEST_TMP_DIR / "curriculum.pdf")
os.environ["PYREX_MODULES_PDF_DIR"] = str(_TEST_TMP_DIR / "modules")

import main as main_mod  # noqa: E402
from database import close_db, connect_db, get_mongodb_uri  # noqa: E402
from models import DynamicQuestionDoc, UserDailyQuestDoc  # noqa: E402
from quest_service import QUEST_TEMPLATE_BY_ID, ensure_question_hash  # noqa: E402
from streak_service import local_date_for, next_local_midnight_utc  # noqa: E402
from xp_service import verify_ledger_integrity  # noqa: E402


def _solve(q: DynamicQuestionDoc) -> dict:
    if q.question_type == "mcq":
        return {"selected_choice_index": q.correct_choice_index}
    if q.question_type == "fill_blank":
        ans = q.accepted_answers[0] if q.accepted_answers else q.expected_output
        return {"text_answer": ans}
    if q.question_type == "output_prediction":
        if q.choices and q.correct_choice_index is not None:
            return {"selected_choice_index": q.correct_choice_index}
        return {"text_answer": q.expected_output}
    code_lines: list[str] = []
    kws = [kw for kw in q.expected_keywords if kw not in ("print(",)]
    if kws:
        helper_stmts: list[str] = []
        for kw in kws:
            k = kw.strip()
            if k in ("for", "for "):
                helper_stmts.append("for _i in range(0): pass")
            elif k in ("while", "while "):
                helper_stmts.append("while False: pass")
            elif k in ("def", "def "):
                helper_stmts.append("def _fn(): return None")
            elif k in ("return", "return "):
                helper_stmts.append("def _fn2(): return 0")
            elif k in ("class", "class "):
                helper_stmts.append("class _Cls:\n            def __init__(self): pass")
            elif k in ("if", "if "):
                helper_stmts.append("if False: pass")
            elif k == "range(":
                helper_stmts.append("list(range(0))")
            elif k == "len(":
                helper_stmts.append("len([])")
            elif k.endswith("("):
                helper_stmts.append(f"_x = {k})")
            else:
                helper_stmts.append(f"_k = {k!r}")
        code_lines.append("if False:")
        for stmt in helper_stmts:
            code_lines.append(f"    {stmt}")
    code_lines.append(f"print({q.expected_output!r})")
    return {"code": "\n".join(code_lines)}


def _wrong_payload(q: DynamicQuestionDoc) -> dict:
    if q.question_type == "mcq" or (q.question_type == "output_prediction" and q.choices):
        return {"selected_choice_index": ((q.correct_choice_index or 0) + 1) % max(2, len(q.choices))}
    if q.question_type in ("fill_blank", "output_prediction"):
        return {"text_answer": "__wrong_answer__"}
    return {"code": "print('__wrong_output__')"}


def _wrong_flexible(q: DynamicQuestionDoc):
    if q.question_type == "mcq" or (q.question_type == "output_prediction" and q.choices):
        return ((q.correct_choice_index or 0) + 1) % max(2, len(q.choices))
    if q.question_type in ("fill_blank", "output_prediction"):
        return "__wrong_answer__"
    return "print('__wrong_output__')"


def _solve_flexible(q: DynamicQuestionDoc):
    solved = _solve(q)
    if "selected_choice_index" in solved:
        return solved["selected_choice_index"]
    if "text_answer" in solved:
        return solved["text_answer"]
    return solved["code"]


def _register(client: TestClient, tag: str) -> tuple[dict[str, str], dict]:
    u = f"p2d_{tag}_{uuid.uuid4().hex[:6]}"
    res = client.post(
        "/api/auth/register",
        json={"email": f"{u}@pyrex.dev", "username": u, "password": "secretpassword123"},
    )
    assert res.status_code == 201, res.text
    body = res.json()
    return {"Authorization": f"Bearer {body['access_token']}"}, body["user"]


def _force_today_quests(db, uid: int, tz: str, template_ids: tuple[str, str, str]) -> str:
    now = datetime.now(timezone.utc)
    today = local_date_for(now, tz)
    today_iso = today.isoformat()
    expires = next_local_midnight_utc(today, tz)
    db["user_daily_quests"].delete_many({"user_id": uid, "local_date": today_iso})
    docs = []
    for slot, tid in enumerate(template_ids, start=1):
        tmpl = QUEST_TEMPLATE_BY_ID[tid]
        docs.append(
            UserDailyQuestDoc(
                quest_id=f"dq:{uid}:{today_iso}:{slot}",
                user_id=uid,
                local_date=today_iso,
                timezone=tz,
                slot=slot,
                template_id=tmpl.template_id,
                category=tmpl.category,
                difficulty=tmpl.difficulty,
                title=tmpl.title,
                description=tmpl.description,
                target=tmpl.target,
                xp_reward=tmpl.xp_reward,
                expires_at=expires,
            ).model_dump()
        )
    db["user_daily_quests"].insert_many(docs)
    return today_iso


@pytest.fixture(scope="module")
def client():
    get_mongodb_uri()
    close_db()
    prev_db_name = os.environ.get("MONGODB_DB_NAME")
    os.environ["MONGODB_DB_NAME"] = _TEST_DB_NAME
    try:
        with TestClient(main_mod.app) as tc:
            yield tc
    finally:
        db = connect_db()
        db.client.drop_database(_TEST_DB_NAME)
        close_db()
        if prev_db_name is None:
            os.environ.pop("MONGODB_DB_NAME", None)
        else:
            os.environ["MONGODB_DB_NAME"] = prev_db_name
        shutil.rmtree(_TEST_TMP_DIR, ignore_errors=True)


def test_streak_timezone_daily_quests_and_dashboard_endpoints(client: TestClient):
    """Verify `/api/streak`, `/api/profile/timezone`, `/api/quests/daily`, and `/api/dashboard`."""
    # Unauthenticated access rejected with 401
    assert client.get("/api/streak").status_code == 401
    assert client.get("/api/quests/daily").status_code == 401
    assert client.post("/api/profile/timezone", json={"timezone": "UTC"}).status_code == 401

    headers, user = _register(client, "endpoints")
    assert user["streak"] == 0
    assert user["longest_streak"] == 0
    assert user["streak_status"] == "not_started"
    assert user["streak_freezes"] == 1
    assert user["max_streak_freezes"] == 2
    assert user["auto_freeze_enabled"] is True
    assert user["timezone"] == "UTC"
    assert user["qualified_today"] is False

    # GET /api/streak
    st = client.get("/api/streak", headers=headers)
    assert st.status_code == 200
    st_data = st.json()
    assert st_data["current_streak"] == 0
    assert st_data["longest_streak"] == 0
    assert st_data["status"] == "not_started"
    assert len(st_data["recent_days"]) == 7

    # POST /api/profile/timezone validation & cooldown
    bad_tz = client.post("/api/profile/timezone", headers=headers, json={"timezone": "GMT+5"})
    assert bad_tz.status_code == 422

    auto_tz = client.post(
        "/api/profile/timezone",
        headers=headers,
        json={"timezone": "Asia/Kolkata", "auto_detected": True},
    )
    assert auto_tz.status_code == 200
    assert auto_tz.json()["streak_summary"]["timezone"] == "Asia/Kolkata"
    assert auto_tz.json()["streak_summary"]["timezone_can_change_at"] is None
    assert auto_tz.json()["user"]["timezone"] == "Asia/Kolkata"

    manual_tz = client.post(
        "/api/profile/timezone",
        headers=headers,
        json={"timezone": "America/New_York", "auto_detected": False, "auto_freeze_enabled": False},
    )
    assert manual_tz.status_code == 200
    assert manual_tz.json()["streak_summary"]["timezone"] == "America/New_York"
    assert manual_tz.json()["streak_summary"]["auto_freeze_enabled"] is False
    assert manual_tz.json()["streak_summary"]["timezone_can_change_at"] is not None

    # Second manual timezone switch within 24h returns 429
    cooldown_res = client.post(
        "/api/profile/timezone",
        headers=headers,
        json={"timezone": "Europe/London", "auto_detected": False},
    )
    assert cooldown_res.status_code == 429

    # Toggling auto_freeze_enabled without changing timezone succeeds cleanly
    toggle_res = client.post(
        "/api/profile/timezone",
        headers=headers,
        json={"auto_freeze_enabled": True},
    )
    assert toggle_res.status_code == 200
    assert toggle_res.json()["streak_summary"]["auto_freeze_enabled"] is True

    # GET /api/quests/daily
    dq = client.get("/api/quests/daily", headers=headers)
    assert dq.status_code == 200
    dq_data = dq.json()
    assert dq_data["timezone"] == "America/New_York"
    assert dq_data["total_count"] == 3
    assert dq_data["total_raw_xp_possible"] == 125
    assert [q["xp_reward"] for q in dq_data["quests"]] == [25, 40, 60]

    # GET /api/dashboard includes streak_summary & daily_quests cleanly
    dash = client.get("/api/dashboard", headers=headers)
    assert dash.status_code == 200
    dash_data = dash.json()
    assert dash_data["streak_summary"]["timezone"] == "America/New_York"
    assert dash_data["daily_quests"]["total_count"] == 3
    assert [q["quest_id"] for q in dash_data["daily_quests"]["quests"]] == [
        q["quest_id"] for q in dq_data["quests"]
    ]


def test_failed_submissions_never_partially_award_xp_streak_or_quests(client: TestClient):
    """Failing submissions across lessons, chapter quizzes, assessments, and events must grant
    0 XP, 0 streak progress, and 0 quest progress.
    """
    headers, user = _register(client, "fail_iso")
    db = connect_db()
    uid = user["id"]
    _force_today_quests(db, uid, "UTC", ("complete_lesson_1", "solve_code_2", "ace_quiz_100"))

    # 1. Failed lesson submit
    ls = client.post("/api/quiz/start", headers=headers, json={"module_id": 1, "lesson_id": 1, "count": 1}).json()
    lq = DynamicQuestionDoc.model_validate(db["quiz_sessions"].find_one({"id": ls["session_id"]})["questions"][0])
    l_fail = client.post(
        "/api/lessons/submit",
        headers=headers,
        json={"module_id": 1, "lesson_id": 1, "session_id": ls["session_id"], "question_id": lq.id, **_wrong_payload(lq)},
    )
    assert l_fail.status_code == 200
    assert l_fail.json()["correct"] is False
    assert l_fail.json()["xp_earned"] == 0
    assert l_fail.json()["quest_xp_awarded"] == 0
    assert l_fail.json()["streak_update"] is None
    assert l_fail.json()["quests_updated"] == []

    # 2. Failed 3-question chapter quiz (0/3 correct)
    qs = client.post("/api/quiz/start", headers=headers, json={"module_id": 1, "count": 3}).json()
    qqs = [DynamicQuestionDoc.model_validate(x) for x in db["quiz_sessions"].find_one({"id": qs["session_id"]})["questions"]]
    q_fail = client.post(
        "/api/quiz/submit",
        headers=headers,
        json={"session_id": qs["session_id"], "answers": [{"question_id": q.id, **_wrong_payload(q)} for q in qqs]},
    )
    assert q_fail.status_code == 200
    assert q_fail.json()["passed"] is False
    assert q_fail.json()["xp_earned"] == 0
    assert q_fail.json()["quest_xp_awarded"] == 0
    assert q_fail.json()["streak_update"] is None
    assert q_fail.json()["quests_updated"] == []

    # 3. 0-correct assessment
    a_start = client.post("/api/assessment/start", headers=headers, json={"self_rating": "new"}).json()
    a_qs = [DynamicQuestionDoc.model_validate(x) for x in db["assessments"].find_one({"id": a_start["assessment_id"]})["questions"]]
    a_fail = client.post(
        "/api/assessment/submit",
        headers=headers,
        json={"assessment_id": a_start["assessment_id"], "answers": {q.id: _wrong_flexible(q) for q in a_qs}},
    )
    assert a_fail.status_code == 200
    assert a_fail.json()["xp_awarded"] == 0
    assert a_fail.json()["quest_xp_awarded"] == 0
    assert a_fail.json()["streak_update"] is None
    assert a_fail.json()["quests_updated"] == []

    # 4. 0-correct arena event
    events = client.get("/api/events", headers=headers).json()
    ev_id = events[0]["id"]
    ev_start = client.post(f"/api/events/{ev_id}/start", headers=headers).json()
    ev_qs = [DynamicQuestionDoc.model_validate(x) for x in db["quiz_sessions"].find_one({"id": ev_start["session_id"]})["questions"]]
    ev_fail = client.post(
        f"/api/events/{ev_id}/submit",
        headers=headers,
        json={
            "session_id": ev_start["session_id"],
            "answers": {q.id: _wrong_flexible(q) for q in ev_qs},
            "time_taken_seconds": 15,
        },
    )
    assert ev_fail.status_code == 200
    assert ev_fail.json()["xp_awarded"] == 0
    assert ev_fail.json()["quest_xp_awarded"] == 0
    assert ev_fail.json()["streak_update"] is None
    assert ev_fail.json()["quests_updated"] == []

    # Assert ZERO side effects across XP, streaks, activity log, and quests
    assert db["users"].find_one({"id": uid})["xp"] == 50
    assert db["users"].find_one({"id": uid})["streak"] == 0
    assert db["daily_activity_log"].count_documents({"user_id": uid}) == 0
    assert all(q["progress"] == 0 and q["status"] == "active" for q in db["user_daily_quests"].find({"user_id": uid}))
    assert verify_ledger_integrity(db)["ok"] is True


def test_verified_lesson_quiz_assessment_and_legacy_event_hash_flows(client: TestClient):
    """End-to-end verified wiring across lessons, chapter quizzes (<3 vs >=3 Qs), assessments,
    and arena events including legacy event questions lacking `question_hash`.
    """
    headers, user = _register(client, "e2e_flow")
    db = connect_db()
    uid = user["id"]
    _force_today_quests(db, uid, "UTC", ("complete_lesson_1", "solve_code_2", "ace_quiz_100"))

    # 1. Pass 2-question chapter quiz (<3 Qs): earns quiz XP, does NOT qualify for daily streak
    q2_start = client.post("/api/quiz/start", headers=headers, json={"module_id": 1, "count": 2}).json()
    q2_qs = [DynamicQuestionDoc.model_validate(x) for x in db["quiz_sessions"].find_one({"id": q2_start["session_id"]})["questions"]]
    q2_res = client.post(
        "/api/quiz/submit",
        headers=headers,
        json={"session_id": q2_start["session_id"], "answers": [{"question_id": q.id, **_solve(q)} for q in q2_qs]},
    )
    assert q2_res.status_code == 200
    assert q2_res.json()["passed"] is True
    assert q2_res.json()["streak_update"] is None  # <3 Qs must NOT qualify for streak!
    assert db["daily_activity_log"].count_documents({"user_id": uid}) == 0

    # 2. First-time Lesson 1 completion -> sets streak=1 & auto-completes Slot 1 (+25 quest XP)
    l1_start = client.post("/api/quiz/start", headers=headers, json={"module_id": 1, "lesson_id": 1, "count": 1}).json()
    l1_q = DynamicQuestionDoc.model_validate(db["quiz_sessions"].find_one({"id": l1_start["session_id"]})["questions"][0])
    l1_res = client.post(
        "/api/lessons/submit",
        headers=headers,
        json={"module_id": 1, "lesson_id": 1, "session_id": l1_start["session_id"], "question_id": l1_q.id, **_solve(l1_q)},
    )
    assert l1_res.status_code == 200
    l1_data = l1_res.json()
    assert l1_data["xp_earned"] == 25
    assert l1_data["quest_xp_awarded"] == 25
    assert l1_data["streak_update"]["current_streak"] == 1
    assert l1_data["streak_update"]["streak_incremented"] is True
    assert l1_data["user"]["streak"] == 1
    assert l1_data["user"]["qualified_today"] is True
    assert any(q["template_id"] == "complete_lesson_1" and q["just_completed"] for q in l1_data["quests_updated"])
    assert "daily_quest_first" in l1_data["user"]["achievements"]

    # 3. Pass 3-question 100% chapter quiz -> qualifies for streak (same-day count=2) & completes `ace_quiz_100` (+60 XP)
    q3_start = client.post("/api/quiz/start", headers=headers, json={"module_id": 1, "count": 3}).json()
    q3_qs = [DynamicQuestionDoc.model_validate(x) for x in db["quiz_sessions"].find_one({"id": q3_start["session_id"]})["questions"]]
    q3_res = client.post(
        "/api/quiz/submit",
        headers=headers,
        json={"session_id": q3_start["session_id"], "answers": [{"question_id": q.id, **_solve(q)} for q in q3_qs]},
    )
    assert q3_res.status_code == 200
    q3_data = q3_res.json()
    assert q3_data["streak_update"]["current_streak"] == 1
    assert q3_data["streak_update"]["streak_incremented"] is False
    assert any(q["template_id"] == "ace_quiz_100" and q["just_completed"] and q["xp_awarded"] == 60 for q in q3_data["quests_updated"])

    # 4. Event run with legacy questions lacking `question_hash` -> fallback deterministic hash works & dedups
    headers_ev, ev_user = _register(client, "ev_legacy_hash")
    ev_uid = ev_user["id"]
    _force_today_quests(db, ev_uid, "UTC", ("earn_xp_50", "solve_code_2", "arena_score_60"))

    events = client.get("/api/events", headers=headers_ev).json()
    ev_id = events[0]["id"]
    ev_start = client.post(f"/api/events/{ev_id}/start", headers=headers_ev).json()
    raw_sess = db["quiz_sessions"].find_one({"id": ev_start["session_id"]})
    # Strip `question_hash` from all event questions & convert first 2 to `code` to test legacy fallback hashing
    mutated_qs = []
    for idx, qd in enumerate(raw_sess["questions"]):
        qd["question_hash"] = ""
        if idx < 2:
            qd["question_type"] = "code"
            qd["expected_output"] = f"ok_{idx}"
            qd["expected_keywords"] = []
            qd["prompt"] = f"Legacy event coding prompt #{idx}"
        mutated_qs.append(qd)
    db["quiz_sessions"].update_one({"id": ev_start["session_id"]}, {"$set": {"questions": mutated_qs}})

    ev_qs = [DynamicQuestionDoc.model_validate(x) for x in mutated_qs]
    assert ensure_question_hash(ev_qs[0], scope_prefix=f"event:{ev_id}") != ensure_question_hash(ev_qs[1], scope_prefix=f"event:{ev_id}")

    ev_res = client.post(
        f"/api/events/{ev_id}/submit",
        headers=headers_ev,
        json={
            "session_id": ev_start["session_id"],
            "answers": {q.id: _solve_flexible(q) for q in ev_qs},
            "time_taken_seconds": 25,
        },
    )
    assert ev_res.status_code == 200
    ev_data = ev_res.json()
    assert ev_data["streak_update"]["current_streak"] == 1
    completed_tids = {q["template_id"] for q in ev_data["quests_updated"] if q["just_completed"]}
    assert "solve_code_2" in completed_tids
    assert "arena_score_60" in completed_tids
    assert verify_ledger_integrity(db)["ok"] is True

    # 5. Passed Skill Assessment advances streak & XP quests cleanly
    headers_a, a_user = _register(client, "assess_ok")
    a_uid = a_user["id"]
    _force_today_quests(db, a_uid, "UTC", ("earn_xp_50", "solve_code_2", "ace_quiz_100"))
    a_start = client.post("/api/assessment/start", headers=headers_a, json={"self_rating": "new"}).json()
    a_qs = [DynamicQuestionDoc.model_validate(x) for x in db["assessments"].find_one({"id": a_start["assessment_id"]})["questions"]]
    a_res = client.post(
        "/api/assessment/submit",
        headers=headers_a,
        json={"assessment_id": a_start["assessment_id"], "answers": {q.id: _solve_flexible(q) for q in a_qs}},
    )
    assert a_res.status_code == 200
    a_data = a_res.json()
    assert a_data["passed"] is True
    assert a_data["streak_update"]["current_streak"] == 1
    assert any(q["template_id"] == "earn_xp_50" and q["just_completed"] for q in a_data["quests_updated"])
    assert a_data["quest_xp_awarded"] >= 25
    assert verify_ledger_integrity(db)["ok"] is True


def test_http_transaction_rollback_and_concurrent_submit_consistency(client: TestClient, monkeypatch):
    """A mid-transaction failure rolls back XP, streak, progress, quests, and achievements together;
    parallel HTTP submissions never duplicate lesson XP, quest XP, or streak increments.
    """
    db = connect_db()

    # 1. Atomic mid-transaction rollback test across ALL collections
    headers_rb, u_rb = _register(client, "http_rollback")
    uid_rb = u_rb["id"]
    _force_today_quests(db, uid_rb, "UTC", ("complete_lesson_1", "solve_code_2", "conquer_milestone_1"))

    s_rb = client.post("/api/quiz/start", headers=headers_rb, json={"module_id": 1, "lesson_id": 1, "count": 1}).json()
    q_rb = DynamicQuestionDoc.model_validate(db["quiz_sessions"].find_one({"id": s_rb["session_id"]})["questions"][0])

    def _boom(*_args, **_kwargs):
        raise RuntimeError("Simulated crash right before commit")

    monkeypatch.setattr(main_mod, "save_idempotency_response_in_session", _boom)

    with pytest.raises(RuntimeError, match="Simulated crash right before commit"):
        client.post(
            "/api/lessons/submit",
            headers={**headers_rb, "Idempotency-Key": f"rb-key-{uuid.uuid4().hex[:6]}"},
            json={"module_id": 1, "lesson_id": 1, "session_id": s_rb["session_id"], "question_id": q_rb.id, **_solve(q_rb)},
        )

    monkeypatch.undo()

    # Every single collection MUST be 100% untouched after the rollback!
    assert db["users"].find_one({"id": uid_rb})["xp"] == 50
    assert db["users"].find_one({"id": uid_rb})["streak"] == 0
    assert db["user_progress"].count_documents({"user_id": uid_rb}) == 0
    assert db["daily_activity_log"].count_documents({"user_id": uid_rb}) == 0
    assert db["xp_transactions"].count_documents({"user_id": uid_rb}) == 1  # welcome only
    assert db["user_achievements"].count_documents({"user_id": uid_rb}) == 0
    q1_rb = db["user_daily_quests"].find_one({"user_id": uid_rb, "slot": 1})
    assert q1_rb["status"] == "active" and q1_rb["progress"] == 0 and q1_rb["xp_awarded"] == 0
    assert db["quiz_sessions"].find_one({"id": s_rb["session_id"]})["submitted_at"] is None
    assert verify_ledger_integrity(db)["ok"] is True

    # 2. 6 parallel HTTP retries with identical Idempotency-Key settling lesson + streak + quest atomically
    headers_c, u_c = _register(client, "http_concurrent")
    uid_c = u_c["id"]
    _force_today_quests(db, uid_c, "UTC", ("complete_lesson_1", "solve_code_2", "conquer_milestone_1"))

    s_c = client.post("/api/quiz/start", headers=headers_c, json={"module_id": 1, "lesson_id": 1, "count": 1}).json()
    q_c = DynamicQuestionDoc.model_validate(db["quiz_sessions"].find_one({"id": s_c["session_id"]})["questions"][0])
    shared_key = f"conc-lesson-{uuid.uuid4().hex[:8]}"
    payload = {"module_id": 1, "lesson_id": 1, "session_id": s_c["session_id"], "question_id": q_c.id, **_solve(q_c)}

    def _worker(_i: int):
        return client.post("/api/lessons/submit", headers={**headers_c, "Idempotency-Key": shared_key}, json=payload)

    with ThreadPoolExecutor(max_workers=6) as pool:
        resps = list(pool.map(_worker, range(6)))

    assert all(r.status_code == 200 for r in resps)
    assert all(r.json()["xp_earned"] == 25 for r in resps)
    assert all(r.json()["quest_xp_awarded"] == 25 for r in resps)
    assert db["xp_transactions"].count_documents({"user_id": uid_c, "source": "lesson"}) == 1
    assert db["xp_transactions"].count_documents({"user_id": uid_c, "source": "daily_quest"}) == 1
    assert db["daily_activity_log"].count_documents({"user_id": uid_c}) == 1
    assert db["users"].find_one({"id": uid_c})["xp"] == 100  # 50 welcome + 25 lesson + 25 quest
    assert db["users"].find_one({"id": uid_c})["streak"] == 1
    assert verify_ledger_integrity(db)["ok"] is True
