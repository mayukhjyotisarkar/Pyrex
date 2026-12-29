import os
import uuid
from pathlib import Path

import pytest
from dotenv import load_dotenv
from fastapi.testclient import TestClient

# Load backend/.env and point tests at an isolated temporary MongoDB database
load_dotenv(Path(__file__).resolve().parent / ".env", override=False)
_TEST_DB_NAME = f"pyrex_test_{uuid.uuid4().hex[:8]}"
os.environ["MONGODB_DB_NAME"] = _TEST_DB_NAME
os.environ["PYREX_SKIP_DEMO_SEED"] = "1"
os.environ["PYREX_DISABLE_GEMINI"] = "1"
os.environ["PYREX_DISABLE_RATE_LIMIT"] = "1"
_TEST_TMP_DIR = Path(__file__).resolve().parent / f"_test_content_{uuid.uuid4().hex[:6]}"
os.environ["PYREX_CURRICULUM_PDF_PATH"] = str(_TEST_TMP_DIR / "curriculum.pdf")
os.environ["PYREX_MODULES_PDF_DIR"] = str(_TEST_TMP_DIR / "modules")

from database import close_db, connect_db, get_mongodb_uri  # noqa: E402
from main import app  # noqa: E402
from models import DynamicQuestionDoc  # noqa: E402


def _build_minimal_pdf_bytes(pages_text: list[str]) -> bytes:
    """Build a valid multi-page PDF with selectable text using pure PDF syntax (no extra deps)."""
    objects: list[bytes] = []

    def add_obj(body: bytes) -> int:
        objects.append(body)
        return len(objects)

    catalog_id = add_obj(b"")  # placeholder 1
    pages_id = add_obj(b"")  # placeholder 2
    font_id = add_obj(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")

    page_ids: list[int] = []
    for text in pages_text:
        lines = text.splitlines()
        stream_parts = [b"BT /F1 11 Tf 40 760 Td 14 TL"]
        for idx, line in enumerate(lines):
            escaped = (
                line.replace("\\", "\\\\")
                .replace("(", "\\(")
                .replace(")", "\\)")
            )
            if idx == 0:
                stream_parts.append(f"({escaped}) Tj".encode("latin-1", errors="ignore"))
            else:
                stream_parts.append(f"T* ({escaped}) Tj".encode("latin-1", errors="ignore"))
        stream_parts.append(b"ET")
        stream_bytes = b"\n".join(stream_parts)
        content_id = add_obj(
            f"<< /Length {len(stream_bytes)} >>\nstream\n".encode("ascii")
            + stream_bytes
            + b"\nendstream"
        )
        page_id = add_obj(
            f"<< /Type /Page /Parent {pages_id} 0 R /MediaBox [0 0 612 792] "
            f"/Resources << /Font << /F1 {font_id} 0 R >> >> /Contents {content_id} 0 R >>".encode(
                "ascii"
            )
        )
        page_ids.append(page_id)

    kids = " ".join(f"{pid} 0 R" for pid in page_ids)
    objects[catalog_id - 1] = f"<< /Type /Catalog /Pages {pages_id} 0 R >>".encode("ascii")
    objects[pages_id - 1] = (
        f"<< /Type /Pages /Kids [{kids}] /Count {len(page_ids)} >>".encode("ascii")
    )

    buf = bytearray(b"%PDF-1.4\n")
    offsets: list[int] = [0]
    for i, obj in enumerate(objects, start=1):
        offsets.append(len(buf))
        buf.extend(f"{i} 0 obj\n".encode("ascii"))
        buf.extend(obj)
        buf.extend(b"\nendobj\n")

    xref_pos = len(buf)
    buf.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    buf.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        buf.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    buf.extend(
        f"trailer\n<< /Size {len(objects) + 1} /Root {catalog_id} 0 R >>\n"
        f"startxref\n{xref_pos}\n%%EOF\n".encode("ascii")
    )
    return bytes(buf)


def _solve_question_from_db(q: DynamicQuestionDoc) -> dict:
    """Build a guaranteed-correct answer payload from a server-stored DynamicQuestionDoc."""
    if q.question_type == "mcq":
        return {"selected_choice_index": q.correct_choice_index}
    if q.question_type == "fill_blank":
        ans = q.accepted_answers[0] if q.accepted_answers else q.expected_output
        return {"text_answer": ans}
    if q.question_type == "output_prediction":
        if q.choices and q.correct_choice_index is not None:
            return {"selected_choice_index": q.correct_choice_index}
        return {"text_answer": q.expected_output}
    # code or debugging: construct valid executable Python that outputs expected_output and satisfies keywords
    code_lines: list[str] = []
    kws = [kw for kw in q.expected_keywords if kw not in ("print(",)]
    if kws:
        # Emit real (non-comment) Python constructs inside an unreachable branch so
        # keyword verification passes genuinely without relying on comment bypasses.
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


def _wrong_answer_for_question(q: DynamicQuestionDoc):
    if q.question_type == "mcq" or (q.question_type == "output_prediction" and q.choices):
        return ((q.correct_choice_index or 0) + 1) % max(2, len(q.choices))
    if q.question_type in ("fill_blank", "output_prediction"):
        return "__definitely_wrong_answer__"
    return "print('__wrong__')"


@pytest.fixture(scope="module")
def client():
    try:
        get_mongodb_uri()
    except RuntimeError as exc:
        pytest.fail(str(exc))

    close_db()
    with TestClient(app) as test_client:
        yield test_client

    db = connect_db()
    db.client.drop_database(_TEST_DB_NAME)
    close_db()
    import shutil

    shutil.rmtree(_TEST_TMP_DIR, ignore_errors=True)


def test_curriculum_guest_access_and_source(client: TestClient):
    res = client.get("/api/curriculum")
    assert res.status_code == 200
    data = res.json()
    modules = data["modules"]
    assert len(modules) == 4
    assert modules[0]["order_index"] == 1
    assert modules[0]["is_locked"] is False
    assert any(l["is_milestone"] is True for l in modules[0]["lessons"])
    assert all(l["is_dynamic"] is True for l in modules[0]["lessons"])
    assert all(m["is_locked"] is True for m in modules[1:])

    src = client.get("/api/curriculum/source")
    assert src.status_code == 200
    src_data = src.json()
    assert len(src_data["chapters"]) == 4


def test_module_access_control(client: TestClient):
    res_m1 = client.get("/api/curriculum/modules/1")
    assert res_m1.status_code == 200
    assert res_m1.json()["is_locked"] is False

    res_m2 = client.get("/api/curriculum/modules/2")
    assert res_m2.status_code == 401


def test_auth_character_selection_and_prerequisites(client: TestClient):
    reg = client.post(
        "/api/auth/register",
        json={
            "email": "pip@pyrex.dev",
            "username": "pip_owl",
            "password": "secretpassword123",
        },
    )
    assert reg.status_code == 201
    reg_data = reg.json()
    token = reg_data["access_token"]
    assert reg_data["user"]["username"] == "pip_owl"
    assert reg_data["user"]["xp"] == 50
    assert reg_data["user"]["character_class"] is None
    assert reg_data["user"]["unlocked_modules"] == [1]

    # Duplicate email fails with 409
    dup_reg = client.post(
        "/api/auth/register",
        json={
            "email": "pip@pyrex.dev",
            "username": "pip_owl_2",
            "password": "secretpassword123",
        },
    )
    assert dup_reg.status_code == 409

    headers = {"Authorization": f"Bearer {token}"}

    # Locked module 2 must return 403 before prerequisites or assessment are met
    res_m2_locked = client.get("/api/curriculum/modules/2", headers=headers)
    assert res_m2_locked.status_code == 403

    # Character classes list includes 4 RPG classes + common wanderer
    chars = client.get("/api/characters")
    assert chars.status_code == 200
    char_ids = {c["id"] for c in chars.json()}
    assert {"mage", "swordmaster", "beast_tamer", "healer", "wanderer"}.issubset(char_ids)

    # Select Mage character
    sel = client.post(
        "/api/profile/character",
        headers=headers,
        json={"character_class": "mage"},
    )
    assert sel.status_code == 200
    assert sel.json()["character_class"] == "mage"
    assert "chosen_hero" in sel.json()["achievements"]


def test_dynamic_skill_assessment_evaluates_actual_proficiency(client: TestClient):
    login = client.post(
        "/api/auth/login",
        json={"email": "pip@pyrex.dev", "password": "secretpassword123"},
    )
    assert login.status_code == 200
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

    db = connect_db()

    # Start assessment claiming "master" — answer wrong -> must still place at Level 1!
    start_bad = client.post(
        "/api/assessment/start",
        headers=headers,
        json={"self_rating": "master"},
    )
    assert start_bad.status_code == 200
    s_data = start_bad.json()
    assert len(s_data["questions"]) == 7
    # Ensure answers are never leaked to the client
    for q in s_data["questions"]:
        assert "correct_choice_index" not in q
        assert "expected_output" not in q
        assert "accepted_answers" not in q

    raw_a1 = db["assessments"].find_one({"id": s_data["assessment_id"]})
    a1_qs = [DynamicQuestionDoc.model_validate(x) for x in raw_a1["questions"]]
    wrong_answers = {q.id: _wrong_answer_for_question(q) for q in a1_qs[:5]}

    sub_bad = client.post(
        "/api/assessment/submit",
        headers=headers,
        json={"assessment_id": s_data["assessment_id"], "answers": wrong_answers},
    )
    assert sub_bad.status_code == 200
    assert sub_bad.json()["recommended_level"] == 1
    assert sub_bad.json()["passed"] is True

    # Retake assessment — verify fresh questions are generated and answering all right unlocks levels!
    start_good = client.post(
        "/api/assessment/start",
        headers=headers,
        json={"self_rating": "skilled"},
    )
    assert start_good.status_code == 200
    g_data = start_good.json()
    raw_a2 = db["assessments"].find_one({"id": g_data["assessment_id"]})
    a2_qs = [DynamicQuestionDoc.model_validate(x) for x in raw_a2["questions"]]

    # Verify non-repetition: newly generated hashes differ from first attempt
    hashes_1 = {q.question_hash for q in a1_qs}
    hashes_2 = {q.question_hash for q in a2_qs}
    assert len(hashes_2 - hashes_1) >= 4

    correct_answers = {}
    for q in a2_qs:
        solved = _solve_question_from_db(q)
        if "selected_choice_index" in solved:
            correct_answers[q.id] = solved["selected_choice_index"]
        else:
            correct_answers[q.id] = solved.get("text_answer") or solved.get("code")

    sub_good = client.post(
        "/api/assessment/submit",
        headers=headers,
        json={"assessment_id": g_data["assessment_id"], "answers": correct_answers},
    )
    assert sub_good.status_code == 200
    assert sub_good.json()["recommended_level"] >= 3
    assert 2 in sub_good.json()["user"]["unlocked_modules"]
    assert 3 in sub_good.json()["user"]["unlocked_modules"]

    # Module 2 is now accessible!
    res_m2_auth = client.get("/api/curriculum/modules/2", headers=headers)
    assert res_m2_auth.status_code == 200
    assert res_m2_auth.json()["is_locked"] is False


def test_dynamic_quizzes_sandbox_progression_and_events(client: TestClient):
    db = connect_db()

    # Sandbox blocks dangerous imports
    unsafe = client.post("/api/lessons/run", json={"code": "import os\nprint(os.getcwd())"})
    assert unsafe.status_code == 200
    assert unsafe.json()["success"] is False
    assert "Disallowed" in (unsafe.json()["error"] or "")

    # Sandbox supports recursion, comprehensions, and Unicode output
    recursive = client.post(
        "/api/lessons/run",
        json={
            "code": (
                "def fact(n):\n"
                "    return 1 if n <= 1 else n * fact(n - 1)\n"
                "factor = 2\n"
                "print(fact(4), [x * factor for x in [1, 2, 3]], '🦉')\n"
            )
        },
    )
    assert recursive.status_code == 200
    assert recursive.json()["success"] is True
    assert recursive.json()["stdout"].strip() == "24 [2, 4, 6] 🦉"

    # Guest can start & solve a dynamic lesson in Module 1
    guest_q = client.post(
        "/api/quiz/start",
        json={"module_id": 1, "lesson_id": 1, "count": 1},
    )
    assert guest_q.status_code == 200
    gq_data = guest_q.json()
    assert len(gq_data["questions"]) == 1
    raw_sess = db["quiz_sessions"].find_one({"id": gq_data["session_id"]})
    q_doc = DynamicQuestionDoc.model_validate(raw_sess["questions"][0])
    ans = _solve_question_from_db(q_doc)

    res = client.post(
        "/api/lessons/submit",
        json={
            "module_id": 1,
            "lesson_id": 1,
            "session_id": gq_data["session_id"],
            "question_id": q_doc.id,
            **ans,
        },
    )
    assert res.status_code == 200
    assert res.json()["correct"] is True
    assert res.json()["xp_earned"] == 25

    # Authenticated user starts multi-question dynamic chapter quiz (all 5 types!)
    login = client.post(
        "/api/auth/login",
        json={"email": "pip@pyrex.dev", "password": "secretpassword123"},
    )
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
    xp_before = login.json()["user"]["xp"]

    # Solve authenticated dynamic lesson 1 & verify duplicate XP prevention
    auth_l1 = client.post(
        "/api/quiz/start",
        headers=headers,
        json={"module_id": 1, "lesson_id": 1, "count": 1},
    )
    assert auth_l1.status_code == 200
    raw_l1 = db["quiz_sessions"].find_one({"id": auth_l1.json()["session_id"]})
    l1_q = DynamicQuestionDoc.model_validate(raw_l1["questions"][0])
    l1_ans = _solve_question_from_db(l1_q)

    res_auth = client.post(
        "/api/lessons/submit",
        headers=headers,
        json={
            "module_id": 1,
            "lesson_id": 1,
            "session_id": auth_l1.json()["session_id"],
            "question_id": l1_q.id,
            **l1_ans,
        },
    )
    assert res_auth.status_code == 200
    assert res_auth.json()["correct"] is True
    assert res_auth.json()["xp_earned"] == 25
    xp_after_l1 = xp_before + 25 + res_auth.json().get("quest_xp_awarded", 0)
    assert res_auth.json()["total_xp"] == xp_after_l1

    # Replaying the exact same completed lesson session is rejected with 409
    res_replay = client.post(
        "/api/lessons/submit",
        headers=headers,
        json={
            "module_id": 1,
            "lesson_id": 1,
            "session_id": auth_l1.json()["session_id"],
            "question_id": l1_q.id,
            **l1_ans,
        },
    )
    assert res_replay.status_code == 409

    # Starting a fresh session for an already-completed lesson succeeds without awarding duplicate XP
    auth_l1_fresh = client.post(
        "/api/quiz/start",
        headers=headers,
        json={"module_id": 1, "lesson_id": 1, "count": 1},
    )
    assert auth_l1_fresh.status_code == 200
    raw_l1_fresh = db["quiz_sessions"].find_one({"id": auth_l1_fresh.json()["session_id"]})
    l1_q_fresh = DynamicQuestionDoc.model_validate(raw_l1_fresh["questions"][0])
    l1_ans_fresh = _solve_question_from_db(l1_q_fresh)

    res_repeat = client.post(
        "/api/lessons/submit",
        headers=headers,
        json={
            "module_id": 1,
            "lesson_id": 1,
            "session_id": auth_l1_fresh.json()["session_id"],
            "question_id": l1_q_fresh.id,
            **l1_ans_fresh,
        },
    )
    assert res_repeat.status_code == 200
    assert res_repeat.json()["xp_earned"] == 0
    assert res_repeat.json()["total_xp"] == xp_after_l1 + res_repeat.json().get("quest_xp_awarded", 0)

    # Full 5-question dynamic chapter quiz covering all 5 question types
    chap_quiz = client.post(
        "/api/quiz/start",
        headers=headers,
        json={"module_id": 2, "count": 5, "difficulty": "auto"},
    )
    assert chap_quiz.status_code == 200
    cq_data = chap_quiz.json()
    assert len(cq_data["questions"]) == 5
    returned_types = {q["question_type"] for q in cq_data["questions"]}
    assert returned_types == {"mcq", "fill_blank", "output_prediction", "debugging", "code"}

    raw_cq = db["quiz_sessions"].find_one({"id": cq_data["session_id"]})
    cq_qs = [DynamicQuestionDoc.model_validate(x) for x in raw_cq["questions"]]
    submit_answers = [
        {"question_id": q.id, **_solve_question_from_db(q)} for q in cq_qs
    ]
    cq_sub = client.post(
        "/api/quiz/submit",
        headers=headers,
        json={"session_id": cq_data["session_id"], "answers": submit_answers},
    )
    assert cq_sub.status_code == 200
    assert cq_sub.json()["correct_count"] == 5
    assert cq_sub.json()["passed"] is True
    assert cq_sub.json()["xp_earned"] > 0

    # Dashboard, Progression, and Leaderboard
    dash = client.get("/api/dashboard", headers=headers)
    assert dash.status_code == 200
    assert dash.json()["completed_lessons_count"] == 1
    assert dash.json()["character_info"]["id"] == "mage"

    prog = client.get("/api/progression", headers=headers)
    assert prog.status_code == 200
    assert len(prog.json()["mascot_stages"]) == 4

    lb_all = client.get("/api/leaderboard?period=all_time", headers=headers)
    assert lb_all.status_code == 200
    assert lb_all.json()["entries"][0]["username"] == "pip_owl"

    lb_week = client.get("/api/leaderboard?period=weekly", headers=headers)
    assert lb_week.status_code == 200
    assert lb_week.json()["entries"][0]["username"] == "pip_owl"

    # Dynamic Competitive Events: list, read-only detail, authenticated start, submit, unlock cosmetic & equip
    evs = client.get("/api/events", headers=headers)
    assert evs.status_code == 200
    assert len(evs.json()) == 4

    ev1_brief = client.get("/api/events/1", headers=headers)
    assert ev1_brief.status_code == 200
    assert ev1_brief.json()["session_id"] is None
    assert ev1_brief.json()["questions"] == []

    ev1 = client.post("/api/events/1/start", headers=headers)
    assert ev1.status_code == 200
    ev1_data = ev1.json()
    assert ev1_data["session_id"] > 0
    raw_ev_sess = db["quiz_sessions"].find_one({"id": ev1_data["session_id"]})
    ev_qs = [DynamicQuestionDoc.model_validate(x) for x in raw_ev_sess["questions"]]
    ev_answers = {}
    for q in ev_qs:
        s = _solve_question_from_db(q)
        ev_answers[q.id] = (
            s["selected_choice_index"]
            if "selected_choice_index" in s
            else s.get("text_answer") or s.get("code")
        )

    ev_sub = client.post(
        "/api/events/1/submit",
        headers=headers,
        json={
            "session_id": ev1_data["session_id"],
            "answers": ev_answers,
            "time_taken_seconds": 38,
        },
    )
    assert ev_sub.status_code == 200
    assert ev_sub.json()["correct_count"] == len(ev_qs)
    assert ev_sub.json()["unlocked_cosmetic"]["id"] == "starlight_cloak"

    equip = client.post(
        "/api/profile/cosmetics",
        headers=headers,
        json={"cosmetic_id": "starlight_cloak", "equip": True},
    )
    assert equip.status_code == 200
    assert "starlight_cloak" in equip.json()["equipped_cosmetics"]

    # Community post creation & like toggle
    post = client.post(
        "/api/community",
        headers=headers,
        json={
            "title": "First Dynamic Blitz Victory!",
            "body": "Cleared all dynamically generated syllabus questions in Python Quiz Blitz!",
            "tag": "Showcase",
        },
    )
    assert post.status_code == 201
    post_id = post.json()["id"]
    liked = client.post(f"/api/community/{post_id}/like", headers=headers)
    assert liked.status_code == 200
    assert liked.json()["likes"] == 0


def test_pdf_curriculum_upload_updates_modules_and_preserves_progress(client: TestClient):
    login = client.post(
        "/api/auth/login",
        json={"email": "pip@pyrex.dev", "password": "secretpassword123"},
    )
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

    sample_pdf = _build_minimal_pdf_bytes(
        [
            (
                "Chapter 1: Python Variables and Arithmetic\n"
                "- Variables and int/str types\n"
                "- Floor division and modulus operators\n"
                "Variables store values using assignment =. Floor division // drops decimals.\n"
                "xp = 15\n"
                "xp = xp + 10\n"
                "print(xp)\n"
            ),
            (
                "Chapter 2: Iteration and Loops\n"
                "- For loops with range()\n"
                "- Break and continue control\n"
                "A for loop iterates over range(start, stop). The continue keyword skips one iteration.\n"
                "total = 0\n"
                "for i in range(1, 5):\n"
                "    total += i\n"
                "print(total)\n"
            ),
            (
                "Chapter 3: Lists and Dictionaries\n"
                "- List slicing and append\n"
                "- Dictionary get() lookups\n"
                "Lists are mutable collections. Dictionaries map keys to values and support get() defaults.\n"
                "scores = [10, 20, 30]\n"
                "print(scores[1:3])\n"
            ),
        ]
    )

    # Save/restore any existing curriculum.pdf on disk just in case
    disk_pdf = Path(__file__).resolve().parent / "content" / "curriculum.pdf"
    prev_bytes = disk_pdf.read_bytes() if disk_pdf.exists() else None
    try:
        up = client.post(
            "/api/admin/curriculum/upload-pdf",
            headers=headers,
            files={"file": ("custom_study_guide.pdf", sample_pdf, "application/pdf")},
        )
        assert up.status_code == 200
        up_data = up.json()
        assert up_data["source_filename"] == "custom_study_guide.pdf"
        assert up_data["source_type"] == "pdf"
        assert len(up_data["chapters"]) == 3

        # Curriculum endpoint reflects the uploaded PDF chapters immediately
        curr = client.get("/api/curriculum", headers=headers)
        assert curr.status_code == 200
        mods = curr.json()["modules"]
        assert len(mods) == 3
        assert "Variables" in mods[0]["title"]
        assert "Iteration" in mods[1]["title"]
        # Previously completed lesson 1 progress is preserved!
        assert mods[0]["lessons"][0]["is_completed"] is True

        # Starting a quiz on uploaded chapter 1 generates PDF-grounded questions
        quiz = client.post(
            "/api/quiz/start",
            headers=headers,
            json={"module_id": mods[0]["id"], "count": 3},
        )
        assert quiz.status_code == 200
        assert quiz.json()["curriculum_source"] == "custom_study_guide.pdf"
        assert len(quiz.json()["questions"]) == 3
    finally:
        if prev_bytes is not None:
            disk_pdf.write_bytes(prev_bytes)
        elif disk_pdf.exists():
            disk_pdf.unlink()


def test_single_module_01_pdf_study_material_and_strict_scoping(client: TestClient):
    """Verify real Module 01 PDF provides study sections and strictly scopes all questions to Module 01."""
    login = client.post(
        "/api/auth/login",
        json={"email": "pip@pyrex.dev", "password": "secretpassword123"},
    )
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

    real_mod1_path = (
        Path(__file__).resolve().parent
        / "content"
        / "modules"
        / "module_01_introduction_to_python.pdf"
    )
    assert real_mod1_path.exists()

    up = client.post(
        "/api/admin/curriculum/upload-pdf",
        headers=headers,
        files={
            "file": (
                "module_01_introduction_to_python.pdf",
                real_mod1_path.read_bytes(),
                "application/pdf",
            )
        },
    )
    assert up.status_code == 200
    assert len(up.json()["chapters"]) == 1
    assert "Introduction to Python" in up.json()["chapters"][0]["title"]

    # Fetch structured study material for Module 01
    study = client.get("/api/curriculum/modules/1/study")
    assert study.status_code == 200
    s_data = study.json()
    assert len(s_data["learning_objectives"]) >= 5
    assert len(s_data["sections"]) >= 6
    assert len(s_data["key_terms"]) == 7

    # Generate 5 dynamic questions on Module 01 — MUST NOT leak OOP/loops/lists/functions!
    qres = client.post(
        "/api/quiz/start",
        headers=headers,
        json={"module_id": 1, "count": 5},
    )
    assert qres.status_code == 200
    for q in qres.json()["questions"]:
        combined = f"{q['prompt']} {q['code_snippet']} {q['starter_code']}".lower()
        assert "class hero" not in combined
        assert "for i in range" not in combined
        assert "def boost" not in combined
        assert "def tri" not in combined

    # Assessment for 'new' learner draws strictly from Module 01
    ares = client.post(
        "/api/assessment/start",
        headers=headers,
        json={"self_rating": "new"},
    )
    assert ares.status_code == 200
    assert len(ares.json()["questions"]) == 7
    for q in ares.json()["questions"]:
        combined = f"{q['prompt']} {q['code_snippet']}".lower()
        assert "class hero" not in combined
        assert "for i in range" not in combined

    # Uploading Module 02 adds Module 02 alongside Module 01!
    mod2_pdf = _build_minimal_pdf_bytes(
        [
            (
                "MODULE 02\n"
                "Python Fundamentals\n"
                "BEGINNER LEVEL\n"
                "This module introduces variables, data types, and operators in Python.\n"
                "2 Variables and Data Types\n"
                "Variables store values using =, such as score = 50.\n"
                "score = 50\n"
                "print(score + 10)\n"
            )
        ]
    )
    up2 = client.post(
        "/api/admin/curriculum/upload-pdf",
        headers=headers,
        files={"file": ("module_02_python_fundamentals.pdf", mod2_pdf, "application/pdf")},
    )
    assert up2.status_code == 200
    assert len(up2.json()["chapters"]) == 2
    assert "Introduction to Python" in up2.json()["chapters"][0]["title"]
    assert "Python Fundamentals" in up2.json()["chapters"][1]["title"]


def test_all_uploaded_modules_strict_pdf_questions_and_hints(client: TestClient):
    """Verify every uploaded module PDF (01-09) yields strictly scoped questions, PDF-sourced hints, and study theory."""
    login = client.post(
        "/api/auth/login",
        json={"email": "pip@pyrex.dev", "password": "secretpassword123"},
    )
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
    db = connect_db()

    # Upload all real module PDFs currently stored in backend/content/modules/
    real_dir = Path(__file__).resolve().parent / "content" / "modules"
    real_pdfs = sorted(real_dir.glob("*.pdf"))
    assert len(real_pdfs) >= 9

    for pdf_path in real_pdfs:
        resp = client.post(
            "/api/admin/curriculum/upload-pdf",
            headers=headers,
            files={"file": (pdf_path.name, pdf_path.read_bytes(), "application/pdf")},
        )
        assert resp.status_code == 200

    # Unlock all modules for this test user so we can audit every single module
    db["users"].update_one({"email": "pip@pyrex.dev"}, {"$set": {"assessed_level": len(real_pdfs)}})

    curr = client.get("/api/curriculum", headers=headers).json()
    assert len(curr["modules"]) == len(real_pdfs)

    for mod in curr["modules"]:
        mod_id = mod["id"]
        title_lower = mod["title"].lower()

        # 1. Theory study material & actual uploaded PDF preview are available before starting every module
        study_res = client.get(f"/api/curriculum/modules/{mod_id}/study", headers=headers)
        assert study_res.status_code == 200
        study = study_res.json()
        assert len(study["sections"]) >= 3
        assert len(study["key_terms"]) >= 5
        assert study["pdf_available"] is True
        assert study["pdf_filename"].endswith(".pdf")

        pdf_res = client.get(f"/api/curriculum/modules/{mod_id}/pdf", headers=headers)
        assert pdf_res.status_code == 200
        assert pdf_res.headers["content-type"].startswith("application/pdf")
        assert pdf_res.content.startswith(b"%PDF-")

        # 2. Generated questions & hints come strictly from this uploaded module
        qres = client.post(
            "/api/quiz/start",
            headers=headers,
            json={"module_id": mod_id, "count": 5},
        )
        assert qres.status_code == 200
        qs = qres.json()["questions"]
        assert len(qs) == 5

        for q in qs:
            # Every hint MUST be grounded in the uploaded module PDF (PDF Hint or From Module ...)
            assert q["hint"].startswith(("PDF Hint", "From ")), f"Non-PDF hint in {mod['title']}: {q['hint']}"
            assert mod["title"].split(":")[0].lower() in q["hint"].lower()

            combined = f"{q['prompt']} {q['code_snippet']} {q['starter_code']}".lower()
            # Never leak OOP into non-OOP modules
            assert "class hero" not in combined
            assert "class wizard" not in combined
            assert "class unit" not in combined
            # Never leak dictionary .get() into Sets or Tuples
            if "sets" in title_lower or "tuples" in title_lower:
                assert ".get(" not in combined
            # Never leak recursion into Functions if not taught
            if "functions" in title_lower:
                assert "def tri(" not in combined


def test_sandbox_security_hardening(client: TestClient):
    """Verify sandbox blocks format-string introspection, frame walking, and DoS bombs."""
    # 1. Direct format-string dunder traversal blocked by AST
    r1 = client.post("/api/lessons/run", json={"code": 'print("{0.__globals__}".format(range))'})
    assert r1.status_code == 200
    assert r1.json()["success"] is False

    # 2. Concatenated format-string traversal cannot leak sys/os/builtins from safe_range
    r2 = client.post(
        "/api/lessons/run",
        json={"code": 's = "{0." + "__globals__}"\nprint(s.format(range))'},
    )
    assert r2.status_code == 200
    combined_r2 = f"{r2.json()['stdout']} {r2.json()['error'] or ''}".lower()
    assert "mongodb" not in combined_r2
    assert "gemini" not in combined_r2
    assert "module 'sys'" not in combined_r2
    assert "module 'os'" not in combined_r2

    # 3. format_map & exception traceback frame walking blocked
    r3 = client.post(
        "/api/lessons/run",
        json={"code": 'print("{a}".format_map({"a": 1}))'},
    )
    assert r3.json()["success"] is False

    r4 = client.post(
        "/api/lessons/run",
        json={"code": "try:\n    1/0\nexcept Exception as e:\n    print(e.tb_frame)"},
    )
    assert r4.json()["success"] is False

    # 4. Exponentiation, sequence multiplication, and stdout bombs blocked
    r5 = client.post("/api/lessons/run", json={"code": "print(9 ** 999999)"})
    assert r5.json()["success"] is False

    r6 = client.post("/api/lessons/run", json={"code": 'x = "a" * 500000'})
    assert r6.json()["success"] is False

    r7 = client.post(
        "/api/lessons/run",
        json={"code": 'for _ in range(1000):\n    print("A" * 50)'},
    )
    assert r7.json()["success"] is False
    assert "Output limit exceeded" in (r7.json()["error"] or "")

    # 5. Legitimate Python formatting, OOP classes, type(), global, and exceptions work
    r8 = client.post(
        "/api/lessons/run",
        json={"code": 'print("Hello {}".format("Pyrex"), pow(2, 10))'},
    )
    assert r8.json()["success"] is True
    assert r8.json()["stdout"].strip() == "Hello Pyrex 1024"

    r_oop = client.post(
        "/api/lessons/run",
        json={
            "code": (
                "class Unit:\n"
                "    def __init__(self, hp):\n"
                "        self.hp = hp\n"
                "    def hit(self, dmg):\n"
                "        self.hp -= dmg\n"
                "u = Unit(47)\n"
                "u.hit(20)\n"
                "print(u.hp)\n"
            )
        },
    )
    assert r_oop.json()["success"] is True
    assert r_oop.json()["stdout"].strip() == "27"

    r_type = client.post("/api/lessons/run", json={"code": "print(type(42))"})
    assert r_type.json()["success"] is True
    assert "int" in r_type.json()["stdout"]

    r_type_3arg = client.post("/api/lessons/run", json={"code": 'type("Evil", (), {})'})
    assert r_type_3arg.json()["success"] is False

    r_global = client.post(
        "/api/lessons/run",
        json={"code": "x = 1\ndef f():\n    global x\n    x = 9\nf()\nprint(x)"},
    )
    assert r_global.json()["success"] is True
    assert r_global.json()["stdout"].strip() == "9"

    r_exc = client.post(
        "/api/lessons/run",
        json={"code": 'try:\n    1 / 0\nexcept ZeroDivisionError:\n    print("safe")'},
    )
    assert r_exc.json()["success"] is True
    assert r_exc.json()["stdout"].strip() == "safe"

    # 6. MatchClass, GeneratorExp, variable exponent/sequence bombs blocked
    r_match = client.post(
        "/api/lessons/run",
        json={"code": "match ():\n    case list(append=a):\n        print(a)"},
    )
    assert r_match.json()["success"] is False

    r_gen = client.post(
        "/api/lessons/run",
        json={"code": "g = (x for x in [1, 2])\nprint(g)"},
    )
    assert r_gen.json()["success"] is False

    r_vpow = client.post("/api/lessons/run", json={"code": "e = 1000000\nprint(2 ** e)"})
    assert r_vpow.json()["success"] is False

    r_vmul = client.post("/api/lessons/run", json={"code": 's = "a" * 100000\nprint(len(s * 100000))'})
    assert r_vmul.json()["success"] is False


def test_security_auth_headers_idor_replay_and_uploads(client: TestClient, monkeypatch):
    """Verify security headers, 72-byte password guard, IDOR/replay blocks, and PDF validation."""
    # Security headers present on responses
    health = client.get("/api/health")
    assert health.status_code == 200
    assert health.headers.get("x-content-type-options") == "nosniff"
    assert health.headers.get("x-frame-options") == "DENY"
    assert "strict-origin" in (health.headers.get("referrer-policy") or "")

    # Public curriculum source never leaks absolute OS paths
    src = client.get("/api/curriculum/source")
    assert src.status_code == 200
    cfg_path = src.json()["configured_pdf_path"]
    assert "\\" not in cfg_path and ":" not in cfg_path

    # >72-byte passwords return clean 422 instead of crashing bcrypt with 500
    long_pw = "a" * 80
    reg_long = client.post(
        "/api/auth/register",
        json={"email": "longpw@pyrex.dev", "username": "longpw_user", "password": long_pw},
    )
    assert reg_long.status_code == 422

    # Case-insensitive duplicate username rejected with 409
    dup_case = client.post(
        "/api/auth/register",
        json={"email": "other_pip@pyrex.dev", "username": "PIP_OWL", "password": "secretpassword123"},
    )
    assert dup_case.status_code == 409

    # Register a second distinct user to test cross-user IDOR
    reg_u2 = client.post(
        "/api/auth/register",
        json={"email": "rival@pyrex.dev", "username": "rival_owl", "password": "secretpassword123"},
    )
    assert reg_u2.status_code == 201
    h_u2 = {"Authorization": f"Bearer {reg_u2.json()['access_token']}"}

    login_u1 = client.post(
        "/api/auth/login",
        json={"email": "pip@pyrex.dev", "password": "secretpassword123"},
    )
    h_u1 = {"Authorization": f"Bearer {login_u1.json()['access_token']}"}

    # Cross-user event session submission returns 403; replay by owner returns 409
    ev1_brief = client.get("/api/events/1", headers=h_u1)
    assert ev1_brief.status_code == 200
    assert ev1_brief.json()["session_id"] is None

    ev1 = client.post("/api/events/1/start", headers=h_u1)
    assert ev1.status_code == 200
    ev1_sid = ev1.json()["session_id"]

    # Event session cannot be invalidated via /api/quiz/submit
    wrong_ep = client.post(
        "/api/quiz/submit",
        headers=h_u1,
        json={"session_id": ev1_sid, "answers": []},
    )
    assert wrong_ep.status_code == 403

    idor_ev = client.post(
        "/api/events/1/submit",
        headers=h_u2,
        json={"session_id": ev1_sid, "answers": {}, "time_taken_seconds": 10},
    )
    assert idor_ev.status_code == 403

    owner_sub = client.post(
        "/api/events/1/submit",
        headers=h_u1,
        json={"session_id": ev1_sid, "answers": {}, "time_taken_seconds": 10},
    )
    assert owner_sub.status_code == 200

    replay_ev = client.post(
        "/api/events/1/submit",
        headers=h_u1,
        json={"session_id": ev1_sid, "answers": {}, "time_taken_seconds": 10},
    )
    assert replay_ev.status_code == 409

    # Cross-module & reusable module_quiz -> lesson milestone bypass returns 403
    curr_mods = client.get("/api/curriculum", headers=h_u1).json()["modules"]
    mod1_id = curr_mods[0]["id"]
    mod1_lesson_id = curr_mods[0]["lessons"][0]["id"]
    mod1_milestone_id = curr_mods[0]["lessons"][-1]["id"]
    mod2_id = curr_mods[1]["id"]
    mod2_lesson_id = curr_mods[1]["lessons"][0]["id"]

    # A module_quiz session (lesson_id=None) must NOT be accepted by /api/lessons/submit
    mq = client.post(
        "/api/quiz/start",
        headers=h_u1,
        json={"module_id": mod1_id, "count": 1, "difficulty": "easy", "question_types": ["mcq"]},
    )
    assert mq.status_code == 200
    mq_bypass = client.post(
        "/api/lessons/submit",
        headers=h_u1,
        json={
            "module_id": mod1_id,
            "lesson_id": mod1_milestone_id,
            "session_id": mq.json()["session_id"],
            "question_id": mq.json()["questions"][0]["id"],
            "selected_choice_index": 0,
        },
    )
    assert mq_bypass.status_code == 403

    # Grading checks: code fill_blank is case-sensitive, output_prediction preserves quotes, comment keyword bypass fails
    from question_generator import grade_dynamic_question

    q_fb = DynamicQuestionDoc(
        id="t_fb",
        question_type="fill_blank",
        difficulty="easy",
        topic="Syntax",
        module_id=mod1_id,
        title="Case Check",
        prompt="Fill blank",
        code_snippet="____('hi')",
        accepted_answers=["print"],
        expected_output="print",
    )
    assert grade_dynamic_question(q_fb, text_answer="Print")["correct"] is False
    assert grade_dynamic_question(q_fb, text_answer="print")["correct"] is True

    q_out = DynamicQuestionDoc(
        id="t_out",
        question_type="output_prediction",
        difficulty="easy",
        topic="Strings",
        module_id=mod1_id,
        title="Quote Check",
        prompt="Output?",
        code_snippet='print("Hello")',
        expected_output="Hello",
        accepted_answers=["Hello"],
    )
    assert grade_dynamic_question(q_out, text_answer='"Hello"')["correct"] is False
    assert grade_dynamic_question(q_out, text_answer="Hello")["correct"] is True

    q_code = DynamicQuestionDoc(
        id="t_code",
        question_type="code",
        difficulty="medium",
        topic="Loops",
        module_id=mod1_id,
        title="Loop Check",
        prompt="Use for loop",
        expected_output="1",
        expected_keywords=["for "],
    )
    assert grade_dynamic_question(q_code, code="# for \nprint(1)")["correct"] is False
    assert grade_dynamic_question(q_code, code="for i in range(1):\n    print(1)")["correct"] is True

    mod1_q = client.post(
        "/api/quiz/start",
        headers=h_u1,
        json={"module_id": mod1_id, "lesson_id": mod1_lesson_id, "count": 1},
    )
    assert mod1_q.status_code == 200
    mod1_sid = mod1_q.json()["session_id"]
    mod1_qid = mod1_q.json()["questions"][0]["id"]

    spoof_sub = client.post(
        "/api/lessons/submit",
        headers=h_u1,
        json={
            "module_id": mod2_id,
            "lesson_id": mod2_lesson_id,
            "session_id": mod1_sid,
            "question_id": mod1_qid,
            "selected_choice_index": 0,
        },
    )
    assert spoof_sub.status_code == 403

    # Chapter quiz replay on /api/quiz/submit returns 409
    cq = client.post(
        "/api/quiz/start",
        headers=h_u1,
        json={"module_id": mod1_id, "count": 2},
    )
    assert cq.status_code == 200
    cq_sid = cq.json()["session_id"]
    cq_sub1 = client.post("/api/quiz/submit", headers=h_u1, json={"session_id": cq_sid, "answers": []})
    assert cq_sub1.status_code == 200
    cq_sub2 = client.post("/api/quiz/submit", headers=h_u1, json={"session_id": cq_sid, "answers": []})
    assert cq_sub2.status_code == 409

    # Fake non-PDF file rejected by %PDF- magic-byte validation
    fake_pdf = client.post(
        "/api/admin/curriculum/upload-pdf",
        headers=h_u1,
        files={"file": ("evil.pdf", b"<html>not a pdf</html>", "application/pdf")},
    )
    assert fake_pdf.status_code == 400

    # Admin allowlist enforced when configured (and fail-closed in production)
    monkeypatch.setenv("PYREX_ADMIN_EMAILS", "admin@pyrex.dev")
    non_admin = client.post(
        "/api/admin/curriculum/upload-pdf",
        headers=h_u1,
        files={"file": ("test.pdf", b"%PDF-1.4 dummy", "application/pdf")},
    )
    assert non_admin.status_code == 403



