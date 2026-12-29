"""Phase 1 Verification Suite: Authoritative XP Ledger, ACID Transactions,
Concurrency/Idempotency, Anti-Farming, Migration/Rollback, and Leaderboard Consistency.
"""

from __future__ import annotations

import os
import shutil
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from dotenv import load_dotenv
from fastapi.testclient import TestClient

load_dotenv(Path(__file__).resolve().parent / ".env", override=False)
_TEST_DB_NAME = f"pyrex_xp_test_{uuid.uuid4().hex[:8]}"
os.environ["MONGODB_DB_NAME"] = _TEST_DB_NAME
os.environ["PYREX_SKIP_DEMO_SEED"] = "1"
os.environ["PYREX_DISABLE_GEMINI"] = "1"
os.environ["PYREX_DISABLE_RATE_LIMIT"] = "1"
_TEST_TMP_DIR = Path(__file__).resolve().parent / f"_test_xp_content_{uuid.uuid4().hex[:6]}"
os.environ["PYREX_CURRICULUM_PDF_PATH"] = str(_TEST_TMP_DIR / "curriculum.pdf")
os.environ["PYREX_MODULES_PDF_DIR"] = str(_TEST_TMP_DIR / "modules")

from database import _assert_replica_set_ready, close_db, connect_db, get_db, get_mongodb_uri  # noqa: E402
from main import app  # noqa: E402
from migrations.migrate_xp_ledger import run_migration, run_rollback  # noqa: E402
from models import DynamicQuestionDoc  # noqa: E402
from pymongo.errors import DuplicateKeyError  # noqa: E402
import xp_service  # noqa: E402
from xp_service import (  # noqa: E402
    compute_bracketed_diminished_xp,
    compute_chapter_quiz_quota,
    grant_xp,
    grant_xp_in_session,
    reconcile_user_xp,
    run_in_transaction,
    verify_ledger_integrity,
)


def _solve(q: DynamicQuestionDoc) -> dict[str, Any]:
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


def _wrong(q: DynamicQuestionDoc) -> dict[str, Any]:
    if q.question_type == "mcq" or (q.question_type == "output_prediction" and q.choices):
        return {"selected_choice_index": ((q.correct_choice_index or 0) + 1) % max(2, len(q.choices))}
    if q.question_type in ("fill_blank", "output_prediction"):
        return {"text_answer": "__wrong__"}
    return {"code": "print('__wrong__')"}


@pytest.fixture(scope="module")
def client():
    get_mongodb_uri()
    close_db()
    with TestClient(app) as test_client:
        yield test_client

    db = connect_db()
    db.client.drop_database(_TEST_DB_NAME)
    close_db()
    shutil.rmtree(_TEST_TMP_DIR, ignore_errors=True)


def _register_user(client: TestClient, suffix: str) -> tuple[dict[str, str], dict[str, Any]]:
    res = client.post(
        "/api/auth/register",
        json={
            "email": f"u_{suffix}@pyrex.dev",
            "username": f"user_{suffix}",
            "password": "secretpassword123",
        },
    )
    assert res.status_code == 201, res.text
    data = res.json()
    return {"Authorization": f"Bearer {data['access_token']}"}, data["user"]


def test_standalone_mongodb_rejected_with_clear_error():
    closed = {"flag": False}
    fake_client = SimpleNamespace(
        admin=SimpleNamespace(command=lambda _cmd: {"isWritablePrimary": True}),
        close=lambda: closed.__setitem__("flag", True),
    )
    with pytest.raises(RuntimeError, match="replica set"):
        _assert_replica_set_ready(fake_client)  # type: ignore[arg-type]
    assert closed["flag"] is True


def test_bracketed_diminishing_returns_and_quiz_quota_math():
    # Under 600 daily XP: 100%
    assert compute_bracketed_diminished_xp(50, 100) == (50, 1.0, False)
    # Straddling 600: 20 @ 1.0 + 30 @ 0.5 = 35
    awarded, mult, dim = compute_bracketed_diminished_xp(50, 580)
    assert awarded == 35
    assert dim is True
    assert mult == pytest.approx(0.7, rel=1e-2)
    # Inside 601-900 bracket: 50%
    assert compute_bracketed_diminished_xp(40, 600) == (20, 0.5, True)
    # Inside 901-1200 bracket: 25%
    assert compute_bracketed_diminished_xp(40, 950) == (10, 0.25, True)
    # Above 1200: 10%, minimum 1 XP (never 0 for legitimate positive XP!)
    awarded_high, _, dim_high = compute_bracketed_diminished_xp(5, 1500)
    assert awarded_high == 1
    assert dim_high is True

    # Chapter quiz quota: 1-2 full, 3-4 half, 5+ 0 XP
    assert compute_chapter_quiz_quota(60, 0)[0] == 60
    assert compute_chapter_quiz_quota(60, 1)[0] == 60
    assert compute_chapter_quiz_quota(60, 2)[0] == 30
    assert compute_chapter_quiz_quota(60, 3)[0] == 30
    assert compute_chapter_quiz_quota(60, 4)[0] == 0


def test_transaction_failure_rolls_back_all_writes(client: TestClient):
    headers, user = _register_user(client, "rollback")
    db = connect_db()
    uid = user["id"]
    xp_before = user["xp"]
    tx_count_before = db["xp_transactions"].count_documents({"user_id": uid})
    ach_count_before = db["user_achievements"].count_documents({"user_id": uid})

    # Inject a crash AFTER grant_xp_in_session mutates xp_transactions, users.xp, and achievements
    def _failing_tx(sess):
        grant_xp_in_session(
            db,
            sess,
            user_id=uid,
            raw_amount=200,
            source="lesson",
            reference_id="lesson:999",
            idempotency_key=f"rollback_test:{uid}:1",
            description="Should roll back cleanly",
        )
        raise RuntimeError("simulated_mid_transaction_crash")

    with pytest.raises(RuntimeError, match="simulated_mid_transaction_crash"):
        run_in_transaction(db, _failing_tx)

    # Every single collection must be completely untouched
    fresh_u = db["users"].find_one({"id": uid})
    assert fresh_u["xp"] == xp_before
    assert db["xp_transactions"].count_documents({"user_id": uid}) == tx_count_before
    assert db["user_achievements"].count_documents({"user_id": uid}) == ach_count_before
    assert db["xp_transactions"].find_one({"idempotency_key": f"rollback_test:{uid}:1"}) is None
    assert verify_ledger_integrity(db)["ok"] is True

    # Also prove full lesson-completion rollback across quiz_sessions + user_progress + xp_transactions + users
    from main import _all_modules_sorted
    from progression_service import complete_lesson_in_session

    s_rb = client.post("/api/quiz/start", headers=headers, json={"module_id": 1, "lesson_id": 1, "count": 1}).json()
    mods = _all_modules_sorted(db)
    mod1 = mods[0]
    l1 = next(l for l in mod1.lessons if l.id == 1)

    def _failing_lesson_tx(sess):
        complete_lesson_in_session(
            db,
            sess,
            user_id=uid,
            module=mod1,
            lesson=l1,
            modules=mods,
            unlocked_ids_before={mod1.id},
            quiz_session_id=s_rb["session_id"],
        )
        raise RuntimeError("simulated_lesson_tx_crash")

    with pytest.raises(RuntimeError, match="simulated_lesson_tx_crash"):
        run_in_transaction(db, _failing_lesson_tx)

    assert db["users"].find_one({"id": uid})["xp"] == xp_before
    assert db["user_progress"].count_documents({"user_id": uid, "lesson_id": 1}) == 0
    assert db["quiz_sessions"].find_one({"id": s_rb["session_id"]})["submitted_at"] is None
    assert db["xp_transactions"].count_documents({"user_id": uid}) == tx_count_before
    assert verify_ledger_integrity(db)["ok"] is True

    # Confirm the user's ledger endpoint reports full consistency
    ledger = client.get("/api/xp/ledger", headers=headers)
    assert ledger.status_code == 200
    assert ledger.json()["is_consistent"] is True
    assert ledger.json()["cached_xp"] == xp_before


def test_welcome_xp_excluded_from_weekly_and_fair_tiebreak(client: TestClient):
    h_early, u_early = _register_user(client, "early_tie")
    h_late, u_late = _register_user(client, "late_tie")
    db = connect_db()

    # Brand-new accounts have 50 welcome XP on all-time, NOT on weekly leaderboard!
    lb_all = client.get("/api/leaderboard?period=all_time", headers=h_early).json()
    assert any(e["user_id"] == u_early["id"] and e["xp"] == 50 for e in lb_all["entries"])
    lb_week = client.get("/api/leaderboard?period=weekly", headers=h_early).json()
    assert not any(e["user_id"] == u_early["id"] for e in lb_week["entries"])

    # Give HIGHER user_id (`u_late`) 150 XP EARLIER than LOWER user_id (`u_early`) ->
    # fair tie-breaking must rank `u_late` ABOVE `u_early` on both weekly and all-time!
    import time

    grant_xp(
        db,
        user_id=u_late["id"],
        raw_amount=150,
        source="lesson",
        reference_id="tie:late",
        idempotency_key=f"tie_test:{u_late['id']}",
        description="Reached 200 XP first",
    )
    time.sleep(0.05)
    grant_xp(
        db,
        user_id=u_early["id"],
        raw_amount=150,
        source="lesson",
        reference_id="tie:early",
        idempotency_key=f"tie_test:{u_early['id']}",
        description="Reached 200 XP second",
    )

    # Both crossed 180 (Pip Stage 2) and 200 (Hero Stage 2) -> verify evolution & achievements!
    me_late = client.get("/api/auth/me", headers=h_late).json()
    assert me_late["xp"] == 200
    assert me_late["evolution_stage"] == 2
    assert me_late["mascot_stage"] == 2
    assert "evolution_2" in me_late["achievements"]
    assert "mascot_awakened" in me_late["achievements"]

    # Fair tie-break: u_late ranks strictly ahead of u_early on BOTH all-time and weekly!
    lb_all_after = client.get("/api/leaderboard?period=all_time", headers=h_late).json()
    ranks_all = {e["user_id"]: e["rank"] for e in lb_all_after["entries"]}
    assert ranks_all[u_late["id"]] < ranks_all[u_early["id"]]

    lb_week_after = client.get("/api/leaderboard?period=weekly", headers=h_late).json()
    ranks_week = {e["user_id"]: e["rank"] for e in lb_week_after["entries"]}
    assert ranks_week[u_late["id"]] < ranks_week[u_early["id"]]

    # Dashboard rank matches all-time leaderboard rank identically
    dash_late = client.get("/api/dashboard", headers=h_late).json()
    assert dash_late["rank_all_time"] == ranks_all[u_late["id"]]


def test_first_completion_retry_repeat_and_http_idempotency(client: TestClient):
    headers, user = _register_user(client, "flow")
    db = connect_db()
    uid = user["id"]

    # Start Lesson 1 session
    s1 = client.post("/api/quiz/start", headers=headers, json={"module_id": 1, "lesson_id": 1, "count": 1}).json()
    raw_s1 = db["quiz_sessions"].find_one({"id": s1["session_id"]})
    q1 = DynamicQuestionDoc.model_validate(raw_s1["questions"][0])

    # 1. Failed attempt -> 0 XP, retryable (submitted_at remains None)
    fail_res = client.post(
        "/api/lessons/submit",
        headers=headers,
        json={
            "module_id": 1,
            "lesson_id": 1,
            "session_id": s1["session_id"],
            "question_id": q1.id,
            **_wrong(q1),
        },
    )
    assert fail_res.status_code == 200
    assert fail_res.json()["correct"] is False
    assert fail_res.json()["xp_earned"] == 0
    assert fail_res.json()["reward_kind"] == "failed_attempt"
    assert db["quiz_sessions"].find_one({"id": s1["session_id"]})["submitted_at"] is None

    # 2. Retry same session with correct answer + Idempotency-Key -> first-time completion XP!
    idem_headers = {**headers, "Idempotency-Key": f"idem-l1-{uuid.uuid4().hex[:8]}"}
    ok_res = client.post(
        "/api/lessons/submit",
        headers=idem_headers,
        json={
            "module_id": 1,
            "lesson_id": 1,
            "session_id": s1["session_id"],
            "question_id": q1.id,
            **_solve(q1),
        },
    )
    assert ok_res.status_code == 200
    ok_data = ok_res.json()
    assert ok_data["correct"] is True
    assert ok_data["xp_earned"] == 25
    assert ok_data["already_completed"] is False
    assert ok_data["reward_kind"] == "first_completion"
    expected_xp_l1 = 75 + ok_data.get("quest_xp_awarded", 0)
    assert ok_data["user"]["xp"] == expected_xp_l1
    assert 1 in ok_data["user"]["completed_lesson_ids"]

    # 3. Retrying the EXACT same HTTP request with the SAME Idempotency-Key returns 200 with no extra XP
    retry_idem = client.post(
        "/api/lessons/submit",
        headers=idem_headers,
        json={
            "module_id": 1,
            "lesson_id": 1,
            "session_id": s1["session_id"],
            "question_id": q1.id,
            **_solve(q1),
        },
    )
    assert retry_idem.status_code == 200
    assert retry_idem.json()["xp_earned"] == 25
    assert retry_idem.json()["total_xp"] == expected_xp_l1
    assert db["users"].find_one({"id": uid})["xp"] == expected_xp_l1

    # 4. Replaying the same session WITHOUT matching Idempotency-Key returns 409 Conflict
    replay_no_key = client.post(
        "/api/lessons/submit",
        headers=headers,
        json={
            "module_id": 1,
            "lesson_id": 1,
            "session_id": s1["session_id"],
            "question_id": q1.id,
            **_solve(q1),
        },
    )
    assert replay_no_key.status_code == 409

    # 5. Fresh session on ALREADY-COMPLETED Lesson 1 -> repeat_practice, 0 XP, completion_count=2
    s2 = client.post("/api/quiz/start", headers=headers, json={"module_id": 1, "lesson_id": 1, "count": 1}).json()
    q2 = DynamicQuestionDoc.model_validate(db["quiz_sessions"].find_one({"id": s2["session_id"]})["questions"][0])
    rep_res = client.post(
        "/api/lessons/submit",
        headers=headers,
        json={
            "module_id": 1,
            "lesson_id": 1,
            "session_id": s2["session_id"],
            "question_id": q2.id,
            **_solve(q2),
        },
    )
    assert rep_res.status_code == 200
    assert rep_res.json()["xp_earned"] == 0
    assert rep_res.json()["already_completed"] is True
    assert rep_res.json()["reward_kind"] == "repeat_practice"
    assert db["user_progress"].find_one({"user_id": uid, "lesson_id": 1})["completion_count"] == 2

    # 6. Submitting a lesson session via `/api/quiz/submit` uses the exact same unified path & claims session
    s3 = client.post("/api/quiz/start", headers=headers, json={"module_id": 1, "lesson_id": 1, "count": 1}).json()
    q3 = DynamicQuestionDoc.model_validate(db["quiz_sessions"].find_one({"id": s3["session_id"]})["questions"][0])
    via_quiz = client.post(
        "/api/quiz/submit",
        headers=headers,
        json={"session_id": s3["session_id"], "answers": [{"question_id": q3.id, **_solve(q3)}]},
    )
    assert via_quiz.status_code == 200
    assert via_quiz.json()["xp_earned"] == 0
    assert via_quiz.json()["already_completed"] is True
    assert db["quiz_sessions"].find_one({"id": s3["session_id"]})["submitted_at"] is not None
    # Replaying s3 via /api/quiz/submit now properly rejects with 409!
    via_quiz_replay = client.post(
        "/api/quiz/submit",
        headers=headers,
        json={"session_id": s3["session_id"], "answers": [{"question_id": q3.id, **_solve(q3)}]},
    )
    assert via_quiz_replay.status_code == 409
    assert verify_ledger_integrity(db)["ok"] is True


def test_concurrency_direct_ledger_and_parallel_http_submissions(client: TestClient):
    headers, user = _register_user(client, "concurrent")
    db = connect_db()
    uid = user["id"]

    # 1. 8 concurrent direct grant_xp() calls with identical idempotency_key
    shared_key = f"concurrent_grant:{uid}:1"

    def _call_grant(_i: int):
        return grant_xp(
            db,
            user_id=uid,
            raw_amount=40,
            source="coding_challenge",
            reference_id="cc:1",
            idempotency_key=shared_key,
            description="Concurrent coding drill",
        )

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(_call_grant, range(8)))

    awarded_list = [r.xp_awarded for r in results]
    assert sum(awarded_list) == 40
    assert awarded_list.count(40) == 1
    assert db["xp_transactions"].count_documents({"idempotency_key": shared_key}) == 1
    assert db["users"].find_one({"id": uid})["xp"] == 90  # 50 welcome + 40

    # 2. 2 concurrent HTTP lesson completions on TWO distinct sessions for the SAME uncompleted lesson
    mod1 = client.get("/api/curriculum/modules/1", headers=headers).json()
    lesson2_xp = next(l["xp_reward"] for l in mod1["lessons"] if l["id"] == 2)
    sa = client.post("/api/quiz/start", headers=headers, json={"module_id": 1, "lesson_id": 2, "count": 1}).json()
    sb = client.post("/api/quiz/start", headers=headers, json={"module_id": 1, "lesson_id": 2, "count": 1}).json()
    qa = DynamicQuestionDoc.model_validate(db["quiz_sessions"].find_one({"id": sa["session_id"]})["questions"][0])
    qb = DynamicQuestionDoc.model_validate(db["quiz_sessions"].find_one({"id": sb["session_id"]})["questions"][0])

    def _submit_lesson_sess(pair):
        sid, qdoc = pair
        return client.post(
            "/api/lessons/submit",
            headers=headers,
            json={"module_id": 1, "lesson_id": 2, "session_id": sid, "question_id": qdoc.id, **_solve(qdoc)},
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        lesson_resps = list(pool.map(_submit_lesson_sess, [(sa["session_id"], qa), (sb["session_id"], qb)]))

    assert all(r.status_code == 200 for r in lesson_resps)
    xp_awarded_lesson = sorted(r.json()["xp_earned"] for r in lesson_resps)
    assert xp_awarded_lesson == [0, lesson2_xp]
    quest_xp_l2 = sum(r.json().get("quest_xp_awarded", 0) for r in lesson_resps)
    expected_xp_after_l2 = 90 + lesson2_xp + quest_xp_l2
    assert db["users"].find_one({"id": uid})["xp"] == expected_xp_after_l2  # NEVER 2x lesson2_xp!

    # 3. 5 concurrent HTTP retries with identical Idempotency-Key on a chapter quiz
    cq = client.post("/api/quiz/start", headers=headers, json={"module_id": 1, "count": 2}).json()
    cq_qs = [
        DynamicQuestionDoc.model_validate(q)
        for q in db["quiz_sessions"].find_one({"id": cq["session_id"]})["questions"]
    ]
    cq_answers = [{"question_id": q.id, **_solve(q)} for q in cq_qs]
    shared_http_key = f"quiz-retry-{uuid.uuid4().hex[:8]}"

    def _submit_quiz(_i: int):
        return client.post(
            "/api/quiz/submit",
            headers={**headers, "Idempotency-Key": shared_http_key},
            json={"session_id": cq["session_id"], "answers": cq_answers},
        )

    with ThreadPoolExecutor(max_workers=5) as pool:
        quiz_resps = list(pool.map(_submit_quiz, range(5)))

    assert all(r.status_code == 200 for r in quiz_resps)
    assert len({r.json()["xp_earned"] for r in quiz_resps}) == 1
    assert len({r.json().get("quest_xp_awarded", 0) for r in quiz_resps}) == 1
    quiz_quest_xp = quiz_resps[0].json().get("quest_xp_awarded", 0)
    assert db["xp_transactions"].count_documents({"idempotency_key": f"quiz_session:{uid}:{cq['session_id']}"}) == 1
    assert db["users"].find_one({"id": uid})["xp"] == expected_xp_after_l2 + 30 + quiz_quest_xp
    assert verify_ledger_integrity(db)["ok"] is True


def test_anti_farming_chapter_quizzes_diminishing_returns_and_zero_correct_rules(client: TestClient):
    headers, user = _register_user(client, "antifarm")
    db = connect_db()
    uid = user["id"]

    # 1. Chapter quiz daily limits: quizzes 1-2 (100%), 3-4 (50%), 5+ (0 XP + notice)
    awarded_seq: list[int] = []
    notices_seq: list[str | None] = []
    for _ in range(5):
        cq = client.post("/api/quiz/start", headers=headers, json={"module_id": 1, "count": 2}).json()
        cq_qs = [
            DynamicQuestionDoc.model_validate(q)
            for q in db["quiz_sessions"].find_one({"id": cq["session_id"]})["questions"]
        ]
        sub = client.post(
            "/api/quiz/submit",
            headers=headers,
            json={
                "session_id": cq["session_id"],
                "answers": [{"question_id": q.id, **_solve(q)} for q in cq_qs],
            },
        )
        assert sub.status_code == 200
        assert sub.json()["passed"] is True
        awarded_seq.append(sub.json()["xp_earned"])
        notices_seq.append(sub.json()["xp_cap_notice"])

    # Base XP for 2 correct = 30 XP -> [30, 30, 15, 15, 0]
    assert awarded_seq == [30, 30, 15, 15, 0]
    assert notices_seq[0] is None and notices_seq[1] is None
    assert notices_seq[2] and "50%" in notices_seq[2]
    assert notices_seq[3] and "50%" in notices_seq[3]
    assert notices_seq[4] and "cap reached" in notices_seq[4].lower()

    # 2. 0-correct assessment gives 0 XP and does NOT burn one-time assessment reward
    a1 = client.post("/api/assessment/start", headers=headers, json={"self_rating": "new"}).json()
    a1_qs = [DynamicQuestionDoc.model_validate(q) for q in db["assessments"].find_one({"id": a1["assessment_id"]})["questions"]]
    wrong_map = {}
    for q in a1_qs[:5]:
        w = _wrong(q)
        wrong_map[q.id] = w.get("selected_choice_index", w.get("text_answer", w.get("code")))
    a1_sub = client.post(
        "/api/assessment/submit",
        headers=headers,
        json={"assessment_id": a1["assessment_id"], "answers": wrong_map},
    )
    assert a1_sub.status_code == 200
    assert a1_sub.json()["xp_awarded"] == 0

    # Retaking assessment and answering correctly STILL grants the one-time assessment reward!
    a2 = client.post("/api/assessment/start", headers=headers, json={"self_rating": "new"}).json()
    a2_qs = [DynamicQuestionDoc.model_validate(q) for q in db["assessments"].find_one({"id": a2["assessment_id"]})["questions"]]
    right_map = {}
    for q in a2_qs:
        s = _solve(q)
        right_map[q.id] = s.get("selected_choice_index", s.get("text_answer", s.get("code")))
    a2_sub = client.post(
        "/api/assessment/submit",
        headers=headers,
        json={"assessment_id": a2["assessment_id"], "answers": right_map},
    )
    assert a2_sub.status_code == 200
    assert a2_sub.json()["xp_awarded"] > 0

    # 3. 0-correct event grants 0 XP and does NOT burn event reward; valid run grants XP once
    ev_run1 = client.post("/api/events/1/start", headers=headers).json()
    ev_sub0 = client.post(
        "/api/events/1/submit",
        headers=headers,
        json={"session_id": ev_run1["session_id"], "answers": {}, "time_taken_seconds": 15},
    )
    assert ev_sub0.status_code == 200
    assert ev_sub0.json()["xp_awarded"] == 0

    ev_run2 = client.post("/api/events/1/start", headers=headers).json()
    ev2_qs = [
        DynamicQuestionDoc.model_validate(q)
        for q in db["quiz_sessions"].find_one({"id": ev_run2["session_id"]})["questions"]
    ]
    ev2_ans = {}
    for q in ev2_qs:
        s = _solve(q)
        ev2_ans[q.id] = s.get("selected_choice_index", s.get("text_answer", s.get("code")))
    ev_sub_ok = client.post(
        "/api/events/1/submit",
        headers=headers,
        json={"session_id": ev_run2["session_id"], "answers": ev2_ans, "time_taken_seconds": 20},
    )
    assert ev_sub_ok.status_code == 200
    assert ev_sub_ok.json()["xp_awarded"] > 0

    # 4. Daily 600 XP soft cap applies diminishing returns without ever stopping legitimate XP
    # Push user's daily weekly-eligible XP to 590, then award 40 raw XP -> 10 @ 1.0 + 30 @ 0.5 = 25 XP
    h_cap, u_cap = _register_user(client, "softcap")
    cap_uid = u_cap["id"]
    grant_xp(
        db,
        user_id=cap_uid,
        raw_amount=590,
        source="lesson",
        reference_id="setup:590",
        idempotency_key=f"softcap_setup:{cap_uid}",
        description="Earned 590 daily XP",
    )
    g_straddle = grant_xp(
        db,
        user_id=cap_uid,
        raw_amount=40,
        source="lesson",
        reference_id="setup:straddle",
        idempotency_key=f"softcap_straddle:{cap_uid}",
        description="Straddling 600 soft cap",
    )
    assert g_straddle.xp_awarded == 25
    assert g_straddle.diminished is True
    assert g_straddle.xp_cap_notice and "600" in g_straddle.xp_cap_notice

    # Even far past 1200 daily XP, legitimate rewards still grant >= 1 XP
    grant_xp(
        db,
        user_id=cap_uid,
        raw_amount=700,
        source="lesson",
        reference_id="setup:push_high",
        idempotency_key=f"softcap_high:{cap_uid}",
        description="Push above 1200",
        apply_daily_cap=False,
    )
    g_floor = grant_xp(
        db,
        user_id=cap_uid,
        raw_amount=5,
        source="lesson",
        reference_id="setup:floor",
        idempotency_key=f"softcap_floor:{cap_uid}",
        description="Legitimate small reward above 1200",
    )
    assert g_floor.xp_awarded == 1
    assert g_floor.diminished is True

    ledger_cap = client.get("/api/xp/ledger", headers=h_cap).json()
    assert ledger_cap["is_consistent"] is True
    assert ledger_cap["daily_weekly_xp_today"] > 600
    assert verify_ledger_integrity(db)["ok"] is True


def test_migration_preserves_xp_resolves_drift_and_rolls_back():
    """Verify migration script preserves existing user XP, fixes drift, is idempotent, and rolls back."""
    base_db = connect_db()
    mig_db_name = f"pyrex_mig_test_{uuid.uuid4().hex[:8]}"
    mig_db = base_db.client[mig_db_name]
    backup_file: Path | None = None
    try:
        # Simulate pre-Phase-1 legacy database:
        # - user 1 has cached xp=315, ledger sum=145 (drift=+170), missing last_xp_at/xp_version
        # - legacy xp_transactions lack idempotency_key, counts_for_weekly, week_key, day_key
        now = datetime.now(timezone.utc)
        mig_db["users"].insert_one(
            {
                "id": 1,
                "email": "legacy@pyrex.dev",
                "username": "legacy_hero",
                "username_lower": "legacy_hero",
                "hashed_password": "x",
                "xp": 315,
                "streak": 1,
                "created_at": now - timedelta(days=5),
            }
        )
        mig_db["xp_transactions"].insert_many(
            [
                {
                    "id": 1,
                    "user_id": 1,
                    "amount": 90,
                    "source": "assessment",
                    "reference_id": "1",
                    "description": "Legacy assessment",
                    "created_at": now - timedelta(days=4),
                },
                {
                    "id": 2,
                    "user_id": 1,
                    "amount": 55,
                    "source": "lesson",
                    "reference_id": "lesson:28",
                    "description": "Legacy lesson",
                    "created_at": now - timedelta(days=1),
                },
            ]
        )
        mig_db["user_progress"].insert_one(
            {
                "user_id": 1,
                "lesson_id": 28,
                "module_id": 7,
                "completed": True,
                "xp_earned": 55,
                "completed_at": now - timedelta(days=1),
            }
        )
        mig_db["counters"].insert_one({"_id": "xp_transactions", "seq": 2})

        # 1. Dry-run makes ZERO modifications
        dry = run_migration(mig_db, apply=False)
        assert dry["before_audit"]["ok"] is False
        assert dry["before_audit"]["drifts"][0]["diff"] == 170
        assert mig_db["xp_transactions"].count_documents({}) == 2

        # 2. Apply preserves user's exact 315 XP and closes drift via non-weekly reconcile entry
        applied = run_migration(mig_db, apply=True)
        backup_file = Path(applied["backup_path"])
        assert backup_file.exists()
        assert applied["after_audit"]["ok"] is True
        assert mig_db["users"].find_one({"id": 1})["xp"] == 315
        rec_tx = mig_db["xp_transactions"].find_one({"idempotency_key": "migration_reconcile:1"})
        assert rec_tx is not None
        assert rec_tx["amount"] == 170
        assert rec_tx["counts_for_weekly"] is False

        # 3. Re-running migration is 100% idempotent
        second = run_migration(mig_db, apply=True)
        second_backup = Path(second["backup_path"])
        if second_backup.exists():
            second_backup.unlink()
        assert second["legacy_xp_tx_updated"] == 0
        assert second["reconciled_users"] == []
        assert mig_db["users"].find_one({"id": 1})["xp"] == 315
        assert mig_db["xp_transactions"].count_documents({"user_id": 1}) == 3

        # 4. Ongoing ledger_truth reconciliation repairs any forced cache corruption cleanly
        mig_db["users"].update_one({"id": 1}, {"$set": {"xp": 9999}})
        repaired = reconcile_user_xp(mig_db, 1, mode="ledger_truth")
        assert repaired["cached_xp"] == 315
        assert mig_db["users"].find_one({"id": 1})["xp"] == 315

        # 5. Rollback restores exact pre-migration state cleanly
        rb = run_rollback(mig_db, backup_file, drop_indexes=True)
        assert rb["restored_counts"]["xp_transactions"] == 2
        assert mig_db["users"].find_one({"id": 1})["xp"] == 315
        assert mig_db["xp_transactions"].find_one({"idempotency_key": "migration_reconcile:1"}) is None
    finally:
        if backup_file is not None and backup_file.exists():
            backup_file.unlink()
        base_db.client.drop_database(mig_db_name)


def test_idempotency_key_payload_mismatch_returns_409_across_endpoints(client: TestClient):
    """Reusing an Idempotency-Key with a different payload must return HTTP 409 on all 4 submit endpoints."""
    headers, user = _register_user(client, "idem_hash")
    db = connect_db()
    uid = user["id"]

    # 1. /api/lessons/submit
    ls1 = client.post("/api/quiz/start", headers=headers, json={"module_id": 1, "lesson_id": 1, "count": 1}).json()
    lq1 = DynamicQuestionDoc.model_validate(db["quiz_sessions"].find_one({"id": ls1["session_id"]})["questions"][0])
    l_key = f"lesson-hash-{uuid.uuid4().hex[:8]}"
    l_payload = {"module_id": 1, "lesson_id": 1, "session_id": ls1["session_id"], "question_id": lq1.id, **_solve(lq1)}
    r1 = client.post("/api/lessons/submit", headers={**headers, "Idempotency-Key": l_key}, json=l_payload)
    assert r1.status_code == 200
    # Same key + same payload -> idempotent 200
    r1_same = client.post("/api/lessons/submit", headers={**headers, "Idempotency-Key": l_key}, json=l_payload)
    assert r1_same.status_code == 200
    # Same key + different payload -> 409 Conflict
    r1_diff = client.post(
        "/api/lessons/submit",
        headers={**headers, "Idempotency-Key": l_key},
        json={**l_payload, "lesson_id": 2},
    )
    assert r1_diff.status_code == 409
    assert "different request payload" in r1_diff.json()["detail"].lower()

    # 2. /api/quiz/submit
    qs1 = client.post("/api/quiz/start", headers=headers, json={"module_id": 1, "count": 2}).json()
    q_docs = [DynamicQuestionDoc.model_validate(q) for q in db["quiz_sessions"].find_one({"id": qs1["session_id"]})["questions"]]
    q_key = f"quiz-hash-{uuid.uuid4().hex[:8]}"
    q_payload = {"session_id": qs1["session_id"], "answers": [{"question_id": q.id, **_solve(q)} for q in q_docs]}
    rq1 = client.post("/api/quiz/submit", headers={**headers, "Idempotency-Key": q_key}, json=q_payload)
    assert rq1.status_code == 200
    rq1_diff = client.post(
        "/api/quiz/submit",
        headers={**headers, "Idempotency-Key": q_key},
        json={"session_id": qs1["session_id"] + 999, "answers": []},
    )
    assert rq1_diff.status_code == 409
    assert "different request payload" in rq1_diff.json()["detail"].lower()

    # 3. /api/assessment/submit
    a1 = client.post("/api/assessment/start", headers=headers, json={"self_rating": "new"}).json()
    a_docs = [DynamicQuestionDoc.model_validate(q) for q in db["assessments"].find_one({"id": a1["assessment_id"]})["questions"]]
    a_ans = {}
    for q in a_docs:
        s = _solve(q)
        a_ans[q.id] = s.get("selected_choice_index", s.get("text_answer", s.get("code")))
    a_key = f"assess-hash-{uuid.uuid4().hex[:8]}"
    a_payload = {"assessment_id": a1["assessment_id"], "answers": a_ans}
    ra1 = client.post("/api/assessment/submit", headers={**headers, "Idempotency-Key": a_key}, json=a_payload)
    assert ra1.status_code == 200
    ra1_diff = client.post(
        "/api/assessment/submit",
        headers={**headers, "Idempotency-Key": a_key},
        json={"assessment_id": a1["assessment_id"], "answers": {}},
    )
    assert ra1_diff.status_code == 409
    assert "different request payload" in ra1_diff.json()["detail"].lower()

    # 4. /api/events/{id}/submit
    e1 = client.post("/api/events/1/start", headers=headers).json()
    e_docs = [DynamicQuestionDoc.model_validate(q) for q in db["quiz_sessions"].find_one({"id": e1["session_id"]})["questions"]]
    e_ans = {}
    for q in e_docs:
        s = _solve(q)
        e_ans[q.id] = s.get("selected_choice_index", s.get("text_answer", s.get("code")))
    e_key = f"event-hash-{uuid.uuid4().hex[:8]}"
    e_payload = {"session_id": e1["session_id"], "answers": e_ans, "time_taken_seconds": 15}
    re1 = client.post("/api/events/1/submit", headers={**headers, "Idempotency-Key": e_key}, json=e_payload)
    assert re1.status_code == 200
    re1_diff = client.post(
        "/api/events/1/submit",
        headers={**headers, "Idempotency-Key": e_key},
        json={**e_payload, "time_taken_seconds": 99},
    )
    assert re1_diff.status_code == 409
    assert "different request payload" in re1_diff.json()["detail"].lower()

    assert db["users"].find_one({"id": uid})["xp"] > 50
    assert verify_ledger_integrity(db)["ok"] is True


def test_duplicate_key_race_handled_gracefully_across_all_four_endpoints(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
):
    """Simulated snapshot DuplicateKeyError races never leak HTTP 500 and preserve ledger consistency."""
    headers, user = _register_user(client, "dupkey_race")
    db = connect_db()
    uid = user["id"]
    real_run_in_tx = xp_service.run_in_transaction

    # Case A: First tx attempt raises DuplicateKeyError, retry succeeds cleanly on all 4 endpoints
    def _fail_once_runner():
        state = {"count": 0}

        def _wrapped(db_arg, cb, **kwargs):
            state["count"] += 1
            if state["count"] == 1:
                raise DuplicateKeyError("simulated_snapshot_race_once")
            return real_run_in_tx(db_arg, cb, **kwargs)

        return _wrapped

    # A1: /api/lessons/submit
    ls = client.post("/api/quiz/start", headers=headers, json={"module_id": 1, "lesson_id": 1, "count": 1}).json()
    lq = DynamicQuestionDoc.model_validate(db["quiz_sessions"].find_one({"id": ls["session_id"]})["questions"][0])
    monkeypatch.setattr(xp_service, "run_in_transaction", _fail_once_runner())
    r_l = client.post(
        "/api/lessons/submit",
        headers=headers,
        json={"module_id": 1, "lesson_id": 1, "session_id": ls["session_id"], "question_id": lq.id, **_solve(lq)},
    )
    assert r_l.status_code == 200 and r_l.json()["xp_earned"] > 0

    # A2: /api/quiz/submit
    qs = client.post("/api/quiz/start", headers=headers, json={"module_id": 1, "count": 2}).json()
    q_docs = [DynamicQuestionDoc.model_validate(q) for q in db["quiz_sessions"].find_one({"id": qs["session_id"]})["questions"]]
    monkeypatch.setattr(xp_service, "run_in_transaction", _fail_once_runner())
    r_q = client.post(
        "/api/quiz/submit",
        headers=headers,
        json={"session_id": qs["session_id"], "answers": [{"question_id": q.id, **_solve(q)} for q in q_docs]},
    )
    assert r_q.status_code == 200 and r_q.json()["xp_earned"] > 0

    # A3: /api/assessment/submit
    a1 = client.post("/api/assessment/start", headers=headers, json={"self_rating": "new"}).json()
    a_docs = [DynamicQuestionDoc.model_validate(q) for q in db["assessments"].find_one({"id": a1["assessment_id"]})["questions"]]
    a_ans = {q.id: _solve(q).get("selected_choice_index", _solve(q).get("text_answer", _solve(q).get("code"))) for q in a_docs}
    monkeypatch.setattr(xp_service, "run_in_transaction", _fail_once_runner())
    r_a = client.post(
        "/api/assessment/submit",
        headers=headers,
        json={"assessment_id": a1["assessment_id"], "answers": a_ans},
    )
    assert r_a.status_code == 200 and r_a.json()["xp_awarded"] > 0

    # A4: /api/events/1/submit
    ev1 = client.post("/api/events/1/start", headers=headers).json()
    ev_docs = [DynamicQuestionDoc.model_validate(q) for q in db["quiz_sessions"].find_one({"id": ev1["session_id"]})["questions"]]
    ev_ans = {q.id: _solve(q).get("selected_choice_index", _solve(q).get("text_answer", _solve(q).get("code"))) for q in ev_docs}
    monkeypatch.setattr(xp_service, "run_in_transaction", _fail_once_runner())
    r_e = client.post(
        "/api/events/1/submit",
        headers=headers,
        json={"session_id": ev1["session_id"], "answers": ev_ans, "time_taken_seconds": 18},
    )
    assert r_e.status_code == 200 and r_e.json()["xp_awarded"] > 0

    # Case B: Persistent DuplicateKeyError without cached idempotency record returns 409 (NEVER 500!)
    xp_before_b = db["users"].find_one({"id": uid})["xp"]
    ls2 = client.post("/api/quiz/start", headers=headers, json={"module_id": 1, "lesson_id": 2, "count": 1}).json()
    lq2 = DynamicQuestionDoc.model_validate(db["quiz_sessions"].find_one({"id": ls2["session_id"]})["questions"][0])

    def _always_dup(_db_arg, _cb, **_kwargs):
        raise DuplicateKeyError("persistent_duplicate_race")

    monkeypatch.setattr(xp_service, "run_in_transaction", _always_dup)
    r_dup_409 = client.post(
        "/api/lessons/submit",
        headers=headers,
        json={"module_id": 1, "lesson_id": 2, "session_id": ls2["session_id"], "question_id": lq2.id, **_solve(lq2)},
    )
    assert r_dup_409.status_code == 409
    assert db["users"].find_one({"id": uid})["xp"] == xp_before_b

    # Case C: DuplicateKeyError after competing request committed Idempotency-Key returns cached 200!
    monkeypatch.setattr(xp_service, "run_in_transaction", real_run_in_tx)
    idem_k = f"race-idem-{uuid.uuid4().hex[:8]}"
    payload_c = {"module_id": 1, "lesson_id": 2, "session_id": ls2["session_id"], "question_id": lq2.id, **_solve(lq2)}
    first_ok = client.post("/api/lessons/submit", headers={**headers, "Idempotency-Key": idem_k}, json=payload_c)
    assert first_ok.status_code == 200

    # Force tx path to hit DuplicateKeyError even if pre-check were bypassed -> returns cached 200
    from schemas import LessonSubmitRequest

    canonical_payload_c = LessonSubmitRequest(**payload_c).model_dump(mode="json")
    cached_rec = xp_service.execute_submit_transaction(
        db,
        lambda _s: (_ for _ in ()).throw(DuplicateKeyError("race_after_commit")),
        user_id=uid,
        endpoint="lesson_submit",
        idempotency_key=idem_k,
        request_hash=xp_service.compute_request_hash(canonical_payload_c),
        response_validator=lambda d: d,
    )
    assert cached_rec["xp_earned"] == first_ok.json()["xp_earned"]
    assert verify_ledger_integrity(db)["ok"] is True


def test_all_time_leaderboard_uses_index_and_weekly_tiebreak_ignores_negative_tx(client: TestClient):
    """Verify all-time sort uses idx_users_xp_leaderboard (IXSCAN, no SORT) and weekly tie-break ignores debits."""
    db = connect_db()

    # 1. Inspect MongoDB winning query plan for all-time leaderboard sort
    plan = (
        db["users"]
        .find({})
        .sort([("xp", -1), ("last_xp_at", 1), ("id", 1)])
        .limit(30)
        .explain()
    )
    plan_text = str(plan.get("queryPlanner", {}).get("winningPlan", {}))
    assert "idx_users_xp_leaderboard" in plan_text
    assert "'stage': 'SORT'" not in plan_text

    # 2. Weekly tie-break ignores negative admin_adjustment timestamps
    h_a, u_a = _register_user(client, "neg_tie_a")
    h_b, u_b = _register_user(client, "neg_tie_b")
    now = datetime.now(timezone.utc)

    # User A earns +150 at T1, User B earns +100 at T2, User A gets -50 debit at T3 (T1 < T2 < T3).
    # Both now have 100 weekly XP; User A's positive attainment timestamp is T1 < T2 so A ranks ahead of B!
    grant_xp(
        db,
        user_id=u_a["id"],
        raw_amount=150,
        source="lesson",
        reference_id="neg_tie:a_gain",
        idempotency_key=f"neg_tie_a_gain:{u_a['id']}",
        description="User A earned 150 XP at T1",
        counts_for_weekly=True,
        created_at=now - timedelta(hours=3),
    )
    grant_xp(
        db,
        user_id=u_b["id"],
        raw_amount=100,
        source="lesson",
        reference_id="neg_tie:b_gain",
        idempotency_key=f"neg_tie_b_gain:{u_b['id']}",
        description="User B earned 100 XP at T2",
        counts_for_weekly=True,
        created_at=now - timedelta(hours=2),
    )
    grant_xp(
        db,
        user_id=u_a["id"],
        raw_amount=-50,
        source="admin_adjustment",
        reference_id="neg_tie:a_debit",
        idempotency_key=f"neg_tie_a_debit:{u_a['id']}",
        description="Admin correction at T3",
        counts_for_weekly=True,
        apply_daily_cap=False,
        created_at=now - timedelta(hours=1),
    )

    lb_week = client.get("/api/leaderboard?period=weekly", headers=h_a).json()
    entries_by_id = {e["user_id"]: e for e in lb_week["entries"]}
    assert entries_by_id[u_a["id"]]["xp"] == 100
    assert entries_by_id[u_b["id"]]["xp"] == 100
    assert entries_by_id[u_a["id"]]["rank"] < entries_by_id[u_b["id"]]["rank"]
    assert verify_ledger_integrity(db)["ok"] is True


def test_concurrent_connect_db_is_thread_safe():
    """Verify concurrent calls to connect_db()/get_db() share a single MongoClient without leaks."""
    close_db()
    with ThreadPoolExecutor(max_workers=8) as pool:
        dbs = list(pool.map(lambda _i: get_db(), range(8)))
    clients = {id(d.client) for d in dbs}
    assert len(clients) == 1

