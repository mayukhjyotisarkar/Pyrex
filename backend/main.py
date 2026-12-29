import logging
import os
import re
import threading
import time
from collections import deque
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, File, HTTPException, Query, Request, UploadFile, status
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pymongo import ASCENDING, DESCENDING, ReturnDocument
from pymongo.client_session import ClientSession
from pymongo.database import Database
from pymongo.errors import DuplicateKeyError

from auth import (
    create_access_token,
    get_current_user,
    get_optional_user,
    hash_password,
    validate_auth_config,
    verify_password,
)
from curriculum_pdf import (
    ensure_curriculum_synced,
    get_active_curriculum_document,
    get_configured_pdf_path,
    get_modules_pdf_dir,
    ingest_pdf_bytes,
    list_module_pdf_files,
    resolve_chapter_pdf_path,
)
from database import close_db, connect_db, get_db, get_next_sequence
from game_data import (
    ACHIEVEMENTS_CATALOG,
    CHARACTER_CLASSES,
    COSMETICS_CATALOG,
    MASCOT_STAGES,
    compute_level_info,
    evaluate_dynamic_assessment,
    get_evolution_progress,
)
from models import (
    AssessmentDoc,
    CommunityPostDoc,
    CurriculumDocumentDoc,
    DynamicQuestionDoc,
    EventDoc,
    EventEntryDoc,
    LessonDoc,
    ModuleDoc,
    QuizSessionDoc,
    UserAchievementDoc,
    UserDoc,
)
from progression_service import complete_lesson_in_session, compute_unlocked_module_ids
from quest_service import (
    DailyQuestsSnapshot,
    QuestActivityEvent,
    QuestProgressDelta,
    ensure_question_hash,
    get_or_assign_daily_quests,
    record_quest_progress_in_session,
)
from question_generator import (
    generate_dynamic_questions,
    grade_dynamic_question,
    is_gemini_configured,
)
from sandbox import execute_python_safely
from schemas import (
    AchievementOut,
    AssessmentQuestionOut,
    AssessmentStartRequest,
    AssessmentStartResponse,
    AssessmentSubmitRequest,
    AssessmentSubmitResponse,
    CharacterClassOut,
    CharacterSelectRequest,
    CharacterStageOut,
    CodeRunRequest,
    CodeRunResponse,
    CommunityPostCreate,
    CommunityPostOut,
    CosmeticEquipRequest,
    CosmeticOut,
    CurriculumChapterSummaryOut,
    CurriculumOut,
    CurriculumSourceOut,
    DailyQuestOut,
    DailyQuestsOut,
    DashboardOut,
    DynamicQuestionGradeOut,
    DynamicQuestionOut,
    DynamicQuizStartRequest,
    DynamicQuizStartResponse,
    DynamicQuizSubmitRequest,
    DynamicQuizSubmitResponse,
    EventDetailOut,
    EventQuestionOut,
    EventRankingOut,
    EventSubmitRequest,
    EventSubmitResponse,
    EventSummaryOut,
    KeyTermOut,
    LeaderboardEntryOut,
    LeaderboardOut,
    LessonOut,
    LessonSubmitRequest,
    LessonSubmitResponse,
    MascotStageOut,
    ModuleOut,
    ModuleStudyMaterialOut,
    ProgressionOut,
    QuestProgressDeltaOut,
    RecentDayStatusOut,
    StreakSummaryOut,
    StreakUpdateOut,
    StudySectionOut,
    TimezonePreferencesRequest,
    TimezonePreferencesResponse,
    TokenResponse,
    UserLogin,
    UserOut,
    UserRegister,
    XPLedgerSummaryOut,
    XPTransactionOut,
)
from seed import seed_curriculum, seed_demo_ecosystem, seed_events
from streak_service import (
    InvalidTimezoneError,
    StreakActivityOutcome,
    StreakStatus,
    TimezoneCooldownError,
    evaluate_streak_status,
    get_streak_status,
    is_qualifying_activity,
    record_qualifying_activity_in_session,
    update_user_streak_preferences,
)
from xp_service import (
    CHAPTER_QUIZ_FULL_XP_LIMIT,
    CHAPTER_QUIZ_HALF_XP_LIMIT,
    DAILY_SOFT_CAP_XP,
    IdempotencyConflictError,
    compute_bracketed_diminished_xp,
    compute_ledger_sum,
    compute_request_hash,
    ensure_utc,
    execute_submit_transaction,
    get_daily_xp_stats,
    grant_achievement_in_session,
    grant_xp_in_session,
    load_idempotency_response,
    run_in_transaction,
    save_idempotency_response_in_session,
)


logger = logging.getLogger("pyrex.api")

MAX_PDF_UPLOAD_BYTES = 25 * 1024 * 1024
_RATE_LOCK = threading.Lock()
_RATE_BUCKETS: dict[tuple[str, str], deque[float]] = {}


def _client_ip_for_rate_limit(request: Request) -> str:
    if os.getenv("PYREX_TRUST_PROXY_HEADERS", "").lower() in ("1", "true", "yes"):
        forwarded = request.headers.get("x-forwarded-for", "").strip()
        if forwarded:
            first_ip = forwarded.split(",", 1)[0].strip()
            if first_ip:
                return first_ip
    return request.client.host if request.client else "unknown"


def _enforce_rate_limit(
    request: Request,
    bucket: str,
    max_requests: int,
    window_seconds: int = 60,
) -> None:
    """Thread-safe sliding-window per-IP rate limiter for sensitive endpoints."""
    if os.getenv("PYREX_DISABLE_RATE_LIMIT", "").lower() in ("1", "true", "yes"):
        return
    client_ip = _client_ip_for_rate_limit(request)
    key = (bucket, client_ip)
    now = time.monotonic()
    cutoff = now - window_seconds
    with _RATE_LOCK:
        # Periodically prune expired buckets to bound memory usage
        if len(_RATE_BUCKETS) > 1000:
            stale_keys = [
                k for k, dq in _RATE_BUCKETS.items() if not dq or dq[-1] <= now - 300
            ]
            for sk in stale_keys:
                _RATE_BUCKETS.pop(sk, None)

        hits = _RATE_BUCKETS.get(key)
        if hits is None:
            hits = deque()
            _RATE_BUCKETS[key] = hits
        while hits and hits[0] <= cutoff:
            hits.popleft()
        if len(hits) >= max_requests:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many requests. Please wait a moment and try again.",
            )
        hits.append(now)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Validate config, connect to MongoDB, ensure indexes, and seed curriculum & events."""
    validate_auth_config()
    db = connect_db()
    seed_curriculum(db)
    seed_events(db)
    seed_demo_ecosystem(db)
    try:
        yield
    finally:
        close_db()


app = FastAPI(
    title="Pyrex API",
    description="Gamified RPG Python learning backend for Pyrex",
    version="2.0.0",
    lifespan=lifespan,
)

cors_origins = os.getenv(
    "PYREX_CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173"
).split(",")

app.add_middleware(
    CORSMiddleware,
    allow_origins=[origin.strip() for origin in cors_origins if origin.strip()],
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "Accept", "Idempotency-Key"],
)


@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault(
        "Permissions-Policy", "camera=(), microphone=(), geolocation=()"
    )
    return response


# ---------------------------------------------------------------------------
# Internal Helpers (Progression, Unlocking, Achievements, XP Transactions)
# ---------------------------------------------------------------------------


def _extract_idempotency_key(request: Request) -> str | None:
    raw = (request.headers.get("Idempotency-Key") or "").strip()
    if not raw:
        return None
    if len(raw) > 128:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Idempotency-Key header must be 128 characters or fewer.",
        )
    return raw


def _serialize_xp_tx(tx: dict[str, Any]) -> XPTransactionOut:
    return XPTransactionOut(
        id=int(tx["id"]),
        amount=int(tx["amount"]),
        raw_amount=int(tx["raw_amount"]) if tx.get("raw_amount") is not None else int(tx["amount"]),
        multiplier=float(tx.get("multiplier", 1.0)),
        source=tx["source"],
        counts_for_weekly=bool(tx.get("counts_for_weekly", tx["source"] != "welcome")),
        idempotency_key=str(tx.get("idempotency_key", "")),
        description=tx.get("description", ""),
        created_at=tx["created_at"],
    )


def _completed_lesson_ids(
    db: Database[dict[str, Any]],
    user: UserDoc | None,
    *,
    session: ClientSession | None = None,
) -> set[int]:
    if user is None:
        return set()
    cursor = db["user_progress"].find(
        {"user_id": user.id, "completed": True},
        {"_id": 0, "lesson_id": 1},
        session=session,
    )
    return {int(doc["lesson_id"]) for doc in cursor}


def _all_modules_sorted(db: Database[dict[str, Any]]) -> list[ModuleDoc]:
    return [
        ModuleDoc.model_validate(doc)
        for doc in db["modules"].find({}).sort("order_index", ASCENDING)
    ]


_compute_unlocked_module_ids = compute_unlocked_module_ids


def _grant_achievement(
    db: Database[dict[str, Any]], user_id: int, achievement_id: str
) -> AchievementOut | None:
    meta = ACHIEVEMENTS_CATALOG.get(achievement_id)
    if not meta:
        return None
    doc = UserAchievementDoc(
        user_id=user_id,
        achievement_id=meta["id"],
        title=meta["title"],
        description=meta["description"],
        icon=meta["icon"],
    )
    try:
        db["user_achievements"].insert_one(doc.model_dump())
    except DuplicateKeyError:
        return None
    return AchievementOut(
        id=doc.achievement_id,
        title=doc.title,
        description=doc.description,
        icon=doc.icon,
        unlocked=True,
        unlocked_at=doc.unlocked_at,
    )


def _grant_cosmetic_in_session(
    db: Database[dict[str, Any]],
    session: ClientSession,
    user_id: int,
    cosmetic_id: str | None,
) -> CosmeticOut | None:
    if not cosmetic_id or cosmetic_id not in COSMETICS_CATALOG:
        return None
    meta = COSMETICS_CATALOG[cosmetic_id]
    user_doc = db["users"].find_one(
        {"id": user_id},
        {"unlocked_cosmetics": 1, "equipped_cosmetics": 1},
        session=session,
    )
    already = cosmetic_id in (user_doc.get("unlocked_cosmetics", []) if user_doc else [])
    if not already:
        db["users"].update_one(
            {"id": user_id},
            {"$addToSet": {"unlocked_cosmetics": cosmetic_id}},
            session=session,
        )
    equipped = cosmetic_id in (user_doc.get("equipped_cosmetics", []) if user_doc else [])
    return CosmeticOut(**meta, unlocked=True, equipped=equipped)


def _all_time_rank_for_user(db: Database[dict[str, Any]], user: UserDoc) -> int:
    """Compute exact all-time rank using the indexed (xp DESC, last_xp_at ASC, id ASC) order."""
    my_last = ensure_utc(user.last_xp_at or user.created_at)
    ahead = db["users"].count_documents(
        {
            "$or": [
                {"xp": {"$gt": user.xp}},
                {"xp": user.xp, "last_xp_at": {"$lt": my_last}},
                {"xp": user.xp, "last_xp_at": my_last, "id": {"$lt": user.id}},
            ]
        }
    )
    return ahead + 1


def _user_achievements_list(db: Database[dict[str, Any]], user_id: int) -> list[AchievementOut]:
    unlocked_map: dict[str, datetime] = {}
    for doc in db["user_achievements"].find({"user_id": user_id}):
        unlocked_map[doc["achievement_id"]] = doc["unlocked_at"]

    result: list[AchievementOut] = []
    for meta in ACHIEVEMENTS_CATALOG.values():
        is_unlocked = meta["id"] in unlocked_map
        result.append(
            AchievementOut(
                id=meta["id"],
                title=meta["title"],
                description=meta["description"],
                icon=meta["icon"],
                unlocked=is_unlocked,
                unlocked_at=unlocked_map.get(meta["id"]),
            )
        )
    return result


def _build_character_out(class_id: str | None) -> CharacterClassOut:
    data = CHARACTER_CLASSES.get(class_id or "wanderer", CHARACTER_CLASSES["wanderer"])
    return CharacterClassOut(
        id=data["id"],
        name=data["name"],
        title=data["title"],
        is_common=data["is_common"],
        personality=data["personality"],
        description=data["description"],
        theme_color=data["theme_color"],
        accent_color=data["accent_color"],
        trait=data["trait"],
        stages=[CharacterStageOut(**s) for s in data["stages"]],
    )


def _build_mascot_stage(stage_num: int) -> MascotStageOut:
    idx = max(0, min(len(MASCOT_STAGES) - 1, stage_num - 1))
    return MascotStageOut(**MASCOT_STAGES[idx])


def _serialize_streak_summary(st: StreakStatus) -> StreakSummaryOut:
    return StreakSummaryOut(
        current_streak=st.current_streak,
        longest_streak=st.longest_streak,
        status=st.status,
        at_risk=st.at_risk,
        qualified_today=st.qualified_today,
        last_qualifying_date=st.last_qualifying_date,
        timezone=st.timezone,
        timezone_manually_set=st.timezone_manually_set,
        timezone_can_change_at=st.timezone_can_change_at,
        streak_freezes=st.streak_freezes,
        max_streak_freezes=st.max_streak_freezes,
        auto_freeze_enabled=st.auto_freeze_enabled,
        freezes_needed_to_save=st.freezes_needed_to_save,
        pending_freeze_date=st.pending_freeze_date,
        pending_freeze_timezone=st.pending_freeze_timezone,
        next_freeze_refill_at_streak=st.next_freeze_refill_at_streak,
        recent_days=[
            RecentDayStatusOut(date=d.date, weekday=d.weekday, state=d.state)
            for d in st.recent_days
        ],
    )


def _serialize_streak_update(out: StreakActivityOutcome) -> StreakUpdateOut:
    return StreakUpdateOut(
        qualified_today=out.qualified_today,
        current_streak=out.current_streak,
        longest_streak=out.longest_streak,
        previous_streak=out.previous_streak,
        streak_incremented=out.streak_incremented,
        streak_reset=out.streak_reset,
        freeze_used=out.freeze_used,
        freeze_protected_date=out.freeze_protected_date,
        freeze_protected_timezone=out.freeze_protected_timezone,
        freeze_refilled=out.freeze_refilled,
        streak_freezes=out.streak_freezes,
        max_streak_freezes=out.max_streak_freezes,
    )


def _serialize_daily_quests(snap: DailyQuestsSnapshot) -> DailyQuestsOut:
    return DailyQuestsOut(
        local_date=snap.local_date,
        timezone=snap.timezone,
        resets_at=snap.resets_at,
        seconds_until_reset=snap.seconds_until_reset,
        completed_count=snap.completed_count,
        total_count=snap.total_count,
        total_raw_xp_possible=snap.total_raw_xp_possible,
        total_xp_awarded=snap.total_xp_awarded,
        quests=[DailyQuestOut(**q.model_dump()) for q in snap.quests],
        recent_expired=[DailyQuestOut(**q.model_dump()) for q in snap.recent_expired],
    )


def _serialize_quest_deltas(deltas: list[QuestProgressDelta]) -> list[QuestProgressDeltaOut]:
    return [
        QuestProgressDeltaOut(
            quest_id=d.quest_id,
            slot=d.slot,
            template_id=d.template_id,
            difficulty=d.difficulty,
            title=d.title,
            progress_before=d.progress_before,
            progress_after=d.progress_after,
            target=d.target,
            just_completed=d.just_completed,
            raw_xp_reward=d.raw_xp_reward,
            xp_awarded=d.xp_awarded,
            xp_cap_notice=d.xp_cap_notice,
            xp_transaction_id=d.xp_transaction_id,
        )
        for d in deltas
    ]


def _merge_achievements(
    existing: list[AchievementOut], additions: list[AchievementOut]
) -> list[AchievementOut]:
    seen = {a.id for a in existing}
    merged = list(existing)
    for item in additions:
        if item.id not in seen:
            seen.add(item.id)
            merged.append(item)
    return merged


def _build_user_out(
    db: Database[dict[str, Any]],
    user: UserDoc,
    *,
    session: ClientSession | None = None,
    now_utc: datetime | None = None,
) -> UserOut:
    completed_ids = _completed_lesson_ids(db, user, session=session)
    modules = _all_modules_sorted(db)
    active_lesson_ids = {l.id for m in modules for l in m.lessons}
    active_completed_ids = completed_ids & active_lesson_ids
    unlocked_ids = sorted(compute_unlocked_module_ids(modules, user, active_completed_ids))
    lvl = compute_level_info(user.xp)
    ach_ids = [
        doc["achievement_id"]
        for doc in db["user_achievements"].find(
            {"user_id": user.id},
            {"_id": 0, "achievement_id": 1},
            session=session,
        )
    ]
    activity_logs = list(
        db["daily_activity_log"]
        .find({"user_id": user.id}, {"_id": 0}, session=session)
        .sort("local_date", DESCENDING)
    )
    streak_st = evaluate_streak_status(user, activity_logs, now_utc=now_utc)

    return UserOut(
        id=user.id,
        email=user.email,
        username=user.username,
        xp=user.xp,
        streak=streak_st.current_streak,
        longest_streak=streak_st.longest_streak,
        streak_status=streak_st.status,
        streak_freezes=streak_st.streak_freezes,
        max_streak_freezes=streak_st.max_streak_freezes,
        auto_freeze_enabled=streak_st.auto_freeze_enabled,
        timezone=streak_st.timezone,
        timezone_manually_set=streak_st.timezone_manually_set,
        qualified_today=streak_st.qualified_today,
        avatar_color=user.avatar_color,
        character_class=user.character_class,
        skill_self_rating=user.skill_self_rating,
        assessed_level=user.assessed_level,
        assessment_completed=user.assessment_completed,
        character_level=lvl["character_level"],
        evolution_stage=lvl["evolution_stage"],
        mascot_stage=lvl["mascot_stage"],
        current_level_xp=lvl["current_level_xp"],
        next_level_xp=lvl["next_level_xp"],
        level_progress_pct=lvl["level_progress_pct"],
        unlocked_modules=unlocked_ids,
        completed_lesson_ids=sorted(active_completed_ids),
        unlocked_cosmetics=list(user.unlocked_cosmetics),
        equipped_cosmetics=list(user.equipped_cosmetics),
        achievements=ach_ids,
        is_admin=_is_curriculum_admin(user),
    )


def _serialize_module(
    module: ModuleDoc,
    unlocked_ids: set[int],
    completed_ids: set[int],
    user: UserDoc | None,
) -> ModuleOut:
    is_locked = module.id not in unlocked_ids
    unlock_req = ""
    if is_locked:
        if user is None:
            unlock_req = "Sign in and complete the Skill Assessment or Level 1 Star Trial to unlock."
        else:
            unlock_req = f"Complete the Level {module.order_index - 1} Star Trial (or pass the Skill Assessment) to unlock."

    lessons_out = [
        LessonOut(
            id=lesson.id,
            module_id=lesson.module_id,
            order_index=lesson.order_index,
            title=lesson.title,
            lesson_type=lesson.lesson_type,
            is_milestone=lesson.is_milestone,
            topic=lesson.topic,
            difficulty=lesson.difficulty,
            preferred_question_types=list(lesson.preferred_question_types),
            is_dynamic=lesson.is_dynamic,
            concept_intro=lesson.concept_intro,
            mascot_tip=lesson.mascot_tip,
            prompt=lesson.prompt,
            starter_code=lesson.starter_code if not is_locked else "",
            choices=list(lesson.choices) if not is_locked else [],
            xp_reward=lesson.xp_reward,
            is_completed=lesson.id in completed_ids,
        )
        for lesson in sorted(module.lessons, key=lambda item: item.order_index)
    ]
    return ModuleOut(
        id=module.id,
        order_index=module.order_index,
        title=module.title,
        slug=module.slug,
        subtitle=module.subtitle,
        description=module.description,
        difficulty=module.difficulty,
        xp_reward=module.xp_reward,
        badge_title=module.badge_title,
        theme_color=module.theme_color,
        topics=list(module.topics),
        is_locked=is_locked,
        unlock_requirement=unlock_req,
        lessons=lessons_out,
    )


def _serialize_dynamic_question(q: DynamicQuestionDoc) -> DynamicQuestionOut:
    """Strip all server-side answer keys before returning a dynamic question to the client."""
    return DynamicQuestionOut(
        id=q.id,
        question_type=q.question_type,
        difficulty=q.difficulty,
        topic=q.topic,
        module_id=q.module_id,
        lesson_id=q.lesson_id,
        title=q.title,
        concept_intro=q.concept_intro,
        prompt=q.prompt,
        code_snippet=q.code_snippet,
        starter_code=q.starter_code,
        choices=list(q.choices),
        hint=q.hint,
        points=q.points,
        xp_reward=q.xp_reward,
        source=q.source,
    )


def _serialize_curriculum_source(doc: CurriculumDocumentDoc) -> CurriculumSourceOut:
    pdf_path = get_configured_pdf_path()
    mod_pdfs = list_module_pdf_files()
    has_disk_pdfs = bool(mod_pdfs) or (pdf_path.exists() and pdf_path.is_file())
    # Never expose full server filesystem paths to public API callers
    configured_loc = "content/modules" if mod_pdfs else f"content/{pdf_path.name}"
    return CurriculumSourceOut(
        source_filename=doc.source_filename,
        source_type=doc.source_type,
        content_hash=doc.content_hash,
        page_count=doc.page_count,
        raw_text_length=doc.raw_text_length,
        uploaded_at=doc.uploaded_at,
        gemini_enabled=is_gemini_configured(),
        pdf_exists_on_disk=has_disk_pdfs,
        configured_pdf_path=configured_loc,
        chapters=[
            CurriculumChapterSummaryOut(
                order_index=ch.order_index,
                slug=ch.slug,
                title=ch.title,
                subtitle=ch.subtitle,
                difficulty=ch.difficulty,
                topics=list(ch.topics),
                code_example_count=len(ch.code_examples),
                page_start=ch.page_start,
                page_end=ch.page_end,
            )
            for ch in doc.chapters
        ],
    )


def _is_curriculum_admin(current_user: UserDoc) -> bool:
    """Check whether a user is allowed to upload/reload curriculum PDFs."""
    raw = os.getenv("PYREX_ADMIN_EMAILS", "").strip()
    env_mode = os.getenv("PYREX_ENV", "development").strip().lower()
    if not raw:
        return env_mode != "production"
    allowed = {e.strip().lower() for e in raw.split(",") if e.strip()}
    return current_user.email.lower() in allowed


def _require_curriculum_admin(current_user: UserDoc) -> None:
    """Enforce PYREX_ADMIN_EMAILS; fail closed in production when unset."""
    if not _is_curriculum_admin(current_user):
        raw = os.getenv("PYREX_ADMIN_EMAILS", "").strip()
        detail = (
            "Admin email allowlist (PYREX_ADMIN_EMAILS) is not configured."
            if not raw
            else "Admin privileges required to modify the curriculum PDF."
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=detail,
        )


def _extract_flexible_answer(
    raw_ans: Any, question_type: str, *, has_choices: bool = False
) -> tuple[int | None, str | None, str | None]:
    """Parse flexible answer payloads (int choice index, string answer/code, or structured dict)."""
    if isinstance(raw_ans, dict):
        return (
            raw_ans.get("selected_choice_index"),
            raw_ans.get("text_answer"),
            raw_ans.get("code"),
        )
    if isinstance(raw_ans, int) and not isinstance(raw_ans, bool):
        if has_choices or question_type == "mcq":
            return raw_ans, None, None
        return None, str(raw_ans), None
    if raw_ans is None:
        return None, None, None
    sval = str(raw_ans)
    if question_type in ("code", "debugging"):
        return None, None, sval
    return None, sval, None


def _user_event_standing(
    db: Database[dict[str, Any]],
    event_id: int,
    user_id: int,
    *,
    session: ClientSession | None = None,
) -> tuple[int | None, int | None]:
    """Return `(best_score, exact_rank)` for a user in an event even outside Top 25."""
    entry = db["event_entries"].find_one(
        {"event_id": event_id, "user_id": user_id},
        session=session,
    )
    if entry is None:
        return None, None
    my_score = int(entry["score"])
    my_time = int(entry["time_taken_seconds"])
    better_count = db["event_entries"].count_documents(
        {
            "event_id": event_id,
            "$or": [
                {"score": {"$gt": my_score}},
                {"score": my_score, "time_taken_seconds": {"$lt": my_time}},
                {
                    "score": my_score,
                    "time_taken_seconds": my_time,
                    "user_id": {"$lt": user_id},
                },
            ],
        },
        session=session,
    )
    return my_score, better_count + 1


def _event_leaderboard(
    db: Database[dict[str, Any]],
    event_id: int,
    *,
    session: ClientSession | None = None,
) -> list[EventRankingOut]:
    entries = list(
        db["event_entries"]
        .find({"event_id": event_id}, session=session)
        .sort([("score", DESCENDING), ("time_taken_seconds", ASCENDING), ("user_id", ASCENDING)])
        .limit(25)
    )
    if not entries:
        return []

    user_ids = [int(e["user_id"]) for e in entries]
    users_map = {
        int(u["id"]): u
        for u in db["users"].find(
            {"id": {"$in": user_ids}},
            {"id": 1, "username": 1, "character_class": 1},
            session=session,
        )
    }

    rankings: list[EventRankingOut] = []
    for idx, entry in enumerate(entries, start=1):
        uid = int(entry["user_id"])
        u = users_map.get(uid, {})
        rankings.append(
            EventRankingOut(
                rank=idx,
                user_id=uid,
                username=u.get("username", f"Adventurer#{uid}"),
                character_class=u.get("character_class") or "wanderer",
                score=int(entry["score"]),
                correct_count=int(entry["correct_count"]),
                total_questions=int(entry["total_questions"]),
                time_taken_seconds=int(entry["time_taken_seconds"]),
            )
        )
    return rankings


# ---------------------------------------------------------------------------
# Health & Auth Endpoints
# ---------------------------------------------------------------------------


@app.get("/api/health")
def health_check():
    return {"status": "ok", "service": "pyrex-api", "database": "mongodb", "version": "2.0.0"}


@app.post("/api/auth/register", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
def register(
    payload: UserRegister,
    request: Request,
    db: Database[dict[str, Any]] = Depends(get_db),
):
    _enforce_rate_limit(request, "auth_register", max_requests=15, window_seconds=60)
    normalized_email = payload.email.lower().strip()
    normalized_username = payload.username.strip()

    if db["users"].find_one({"email": normalized_email}, {"_id": 1}):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists.",
        )
    normalized_username_lower = normalized_username.lower()
    if db["users"].find_one(
        {"$or": [{"username_lower": normalized_username_lower}, {"username": normalized_username}]},
        {"_id": 1},
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This username is already taken.",
        )

    try:
        pw_hash = hash_password(payload.password)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc

    now = datetime.now(timezone.utc)
    user_id = get_next_sequence(db, "users")
    tx_id_holder: list[int] = []

    def _register_tx(sess: ClientSession) -> tuple[UserDoc, UserOut]:
        user_doc = UserDoc(
            id=user_id,
            email=normalized_email,
            username=normalized_username,
            username_lower=normalized_username_lower,
            hashed_password=pw_hash,
            xp=0,
            last_xp_at=now,
            streak=0,
            longest_streak=0,
            created_at=now,
        )
        db["users"].insert_one(user_doc.model_dump(), session=sess)
        # Welcome bonus is recorded atomically in the ledger and excluded from weekly leagues
        grant = grant_xp_in_session(
            db,
            sess,
            user_id=user_id,
            raw_amount=50,
            source="welcome",
            reference_id="signup",
            idempotency_key=f"welcome:{user_id}",
            description="Joined the Pyrex Guild (+50 Welcome XP)",
            counts_for_weekly=False,
            apply_daily_cap=False,
            created_at=now,
            tx_id_holder=tx_id_holder,
        )
        return grant.user, _build_user_out(db, grant.user, session=sess)

    try:
        user, user_out = run_in_transaction(db, _register_tx)
    except DuplicateKeyError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email or username already exists.",
        ) from exc

    token = create_access_token(user.id, user.email)
    return TokenResponse(access_token=token, user=user_out)


@app.post("/api/auth/login", response_model=TokenResponse)
def login(
    payload: UserLogin,
    request: Request,
    db: Database[dict[str, Any]] = Depends(get_db),
):
    _enforce_rate_limit(request, "auth_login", max_requests=25, window_seconds=60)
    normalized_email = payload.email.lower().strip()
    doc = db["users"].find_one({"email": normalized_email})
    user = UserDoc.model_validate(doc) if doc is not None else None
    if user is None or not verify_password(payload.password, user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password.",
        )

    token = create_access_token(user.id, user.email)
    return TokenResponse(access_token=token, user=_build_user_out(db, user))


@app.get("/api/auth/me", response_model=UserOut)
def get_me(
    current_user: UserDoc = Depends(get_current_user),
    db: Database[dict[str, Any]] = Depends(get_db),
):
    return _build_user_out(db, current_user)


# ---------------------------------------------------------------------------
# Character Selection & Cosmetics Endpoints
# ---------------------------------------------------------------------------


@app.get("/api/characters", response_model=list[CharacterClassOut])
def list_characters():
    return [_build_character_out(cid) for cid in CHARACTER_CLASSES]


@app.post("/api/profile/character", response_model=UserOut)
def select_character(
    payload: CharacterSelectRequest,
    current_user: UserDoc = Depends(get_current_user),
    db: Database[dict[str, Any]] = Depends(get_db),
):
    class_id = payload.character_class.strip().lower()
    if class_id not in CHARACTER_CLASSES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid character class. Choose from: {', '.join(CHARACTER_CLASSES.keys())}.",
        )

    theme_color = CHARACTER_CLASSES[class_id]["theme_color"]
    updated_doc = db["users"].find_one_and_update(
        {"id": current_user.id},
        {"$set": {"character_class": class_id, "avatar_color": theme_color}},
        return_document=ReturnDocument.AFTER,
    )
    user = UserDoc.model_validate(updated_doc) if updated_doc else current_user
    _grant_achievement(db, user.id, "chosen_hero")
    return _build_user_out(db, user)


@app.post("/api/profile/cosmetics", response_model=UserOut)
def toggle_cosmetic(
    payload: CosmeticEquipRequest,
    current_user: UserDoc = Depends(get_current_user),
    db: Database[dict[str, Any]] = Depends(get_db),
):
    cid = payload.cosmetic_id.strip()
    if cid not in COSMETICS_CATALOG:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Cosmetic not found.")
    if cid not in current_user.unlocked_cosmetics:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Unlock this cosmetic by participating in Pyrex Events or Trials first.",
        )

    slot = COSMETICS_CATALOG[cid]["slot"]
    equipped = [
        item
        for item in current_user.equipped_cosmetics
        if item != cid and COSMETICS_CATALOG.get(item, {}).get("slot") != slot
    ]
    if payload.equip:
        equipped.append(cid)

    updated_doc = db["users"].find_one_and_update(
        {"id": current_user.id},
        {"$set": {"equipped_cosmetics": equipped}},
        return_document=ReturnDocument.AFTER,
    )
    user = UserDoc.model_validate(updated_doc) if updated_doc else current_user
    return _build_user_out(db, user)


# ---------------------------------------------------------------------------
# Timed Skill Level Assessment Endpoints
# ---------------------------------------------------------------------------


@app.post("/api/assessment/start", response_model=AssessmentStartResponse)
def start_assessment(
    payload: AssessmentStartRequest,
    request: Request,
    current_user: UserDoc = Depends(get_current_user),
    db: Database[dict[str, Any]] = Depends(get_db),
):
    _enforce_rate_limit(request, "assessment_start", max_requests=20, window_seconds=60)
    curr_doc = get_active_curriculum_document(db)
    chapter_orders = [ch.order_index for ch in curr_doc.chapters] or [1]

    # Calibrate difficulty mix across the active curriculum based on self-rating
    if payload.self_rating == "new":
        # Complete beginners are tested strictly on Module 1 (the material they just studied!)
        diff_batches = [("easy", 4), ("medium", 2), ("hard", 1)]
    elif payload.self_rating == "skilled":
        diff_batches = [("easy", 2), ("medium", 3), ("hard", 2)]
    else:
        diff_batches = [("easy", 1), ("medium", 2), ("hard", 4)]

    generated: list[DynamicQuestionDoc] = []
    sources_used: set[str] = set()
    preferred_types = ["mcq", "output_prediction", "fill_blank"]

    for diff, cnt in diff_batches:
        if payload.self_rating == "new":
            target_ch = [chapter_orders[0]]
        elif diff == "easy":
            target_ch = chapter_orders[: max(1, len(chapter_orders) // 2)]
        elif diff == "medium":
            target_ch = chapter_orders
        else:
            target_ch = chapter_orders[len(chapter_orders) // 2 :] or chapter_orders

        qs, src, _ = generate_dynamic_questions(
            db,
            chapter_orders=target_ch,
            count=cnt,
            difficulty=diff,
            preferred_types=preferred_types,
            allow_code_execution=False,
            user=current_user,
            scope="assessment",
            xp_reward=15,
            points=15,
        )
        generated.extend(qs)
        sources_used.add(src)

    gen_source = "gemini" if sources_used == {"gemini"} else "+".join(sorted(sources_used))
    assessment_id = get_next_sequence(db, "assessments")

    doc = AssessmentDoc(
        id=assessment_id,
        user_id=current_user.id,
        self_rating=payload.self_rating,
        question_ids=[q.id for q in generated],
        questions=generated,
        generation_source=gen_source,
        time_limit_seconds=180,
        min_answers_required=min(5, max(1, len(generated))),
        total_questions=len(generated),
    )
    db["assessments"].insert_one(doc.model_dump())

    return AssessmentStartResponse(
        assessment_id=assessment_id,
        self_rating=payload.self_rating,
        time_limit_seconds=doc.time_limit_seconds,
        min_answers_required=doc.min_answers_required,
        generation_source=gen_source,
        questions=[
            AssessmentQuestionOut(
                id=q.id,
                question_type=q.question_type,
                difficulty=q.difficulty,
                topic=q.topic,
                prompt=q.prompt,
                code_snippet=q.code_snippet,
                starter_code=q.starter_code,
                choices=list(q.choices),
                hint=q.hint,
            )
            for q in generated
        ],
    )


@app.post("/api/assessment/submit", response_model=AssessmentSubmitResponse)
def submit_assessment(
    payload: AssessmentSubmitRequest,
    request: Request,
    current_user: UserDoc = Depends(get_current_user),
    db: Database[dict[str, Any]] = Depends(get_db),
):
    _enforce_rate_limit(request, "assessment_submit", max_requests=25, window_seconds=60)
    idem_key = _extract_idempotency_key(request)
    req_hash = compute_request_hash(payload.model_dump(mode="json"))
    if idem_key:
        try:
            cached = load_idempotency_response(
                db,
                user_id=current_user.id,
                endpoint="assessment_submit",
                key=idem_key,
                request_hash=req_hash,
            )
        except IdempotencyConflictError as exc:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
        if cached is not None:
            return AssessmentSubmitResponse.model_validate(cached)

    raw = db["assessments"].find_one({"id": payload.assessment_id, "user_id": current_user.id})
    if raw is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Assessment session not found."
        )
    assessment = AssessmentDoc.model_validate(raw)
    if assessment.submitted_at is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This assessment session has already been submitted.",
        )

    now = datetime.now(timezone.utc)
    started = ensure_utc(assessment.started_at)
    elapsed = (now - started).total_seconds()
    timed_out = elapsed > (assessment.time_limit_seconds + 10)

    modules = _all_modules_sorted(db)
    valid_qids = {q.id for q in assessment.questions}
    valid_answers = {qid: ans for qid, ans in payload.answers.items() if qid in valid_qids}
    # Complete beginners are tested strictly on Module 1, so cap placement at Level 2
    max_placement_level = (
        min(2, max(1, len(modules)))
        if assessment.self_rating == "new"
        else max(1, len(modules))
    )
    # Grade outside transaction so sandbox/CPU work never holds DB locks
    evaluation = evaluate_dynamic_assessment(
        assessment.questions,
        valid_answers,
        max_level=max_placement_level,
    )

    passed = evaluation["passed"] and not timed_out
    recommended_level = evaluation["recommended_level"] if passed else 1
    proficiency_label = (
        evaluation["proficiency_label"]
        if passed
        else "Trial Incomplete — Starting at Level 1 (Python Fundamentals)"
    )

    if timed_out:
        mascot_msg = (
            "Time slipped away! No worries—I've unlocked Level 1 so we can build speed together."
        )
    elif not evaluation["passed"]:
        mascot_msg = (
            f"You answered {evaluation['answered_count']}/{assessment.min_answers_required} required questions. "
            "Let's begin at Level 1 and rekindle our powers step by step!"
        )
    elif recommended_level >= 3:
        mascot_msg = (
            f"Whoa—{evaluation['score']}/{evaluation['total_questions']} correct! "
            f"My astral feathers are tingling! Levels 1–{recommended_level} are unlocked for you."
        )
    else:
        mascot_msg = (
            f"Solid trial ({evaluation['score']}/{evaluation['total_questions']})! "
            f"I've calibrated your path starting at Level {recommended_level} and gifted you the Wayfarer Scarf."
        )

    tx_id_holder: list[int] = []
    quest_tx_id_holders: dict[str, list[int]] = {}

    def _assessment_tx(sess: ClientSession) -> AssessmentSubmitResponse:
        if idem_key:
            cached_in_tx = load_idempotency_response(
                db,
                user_id=current_user.id,
                endpoint="assessment_submit",
                key=idem_key,
                request_hash=req_hash,
                session=sess,
            )
            if cached_in_tx is not None:
                return AssessmentSubmitResponse.model_validate(cached_in_tx)

        claim = db["assessments"].update_one(
            {"id": assessment.id, "user_id": current_user.id, "submitted_at": None},
            {"$set": {"submitted_at": now}},
            session=sess,
        )
        if claim.matched_count == 0:
            raise PermissionError("ALREADY_SUBMITTED")

        xp_awarded = 0
        xp_cap_notice: str | None = None
        assessment_xp_tx_id: int | None = None
        new_achievements: list[AchievementOut] = []

        # Only award first-time assessment XP when passed with at least 1 correct answer;
        # failed or 0-correct trials grant 0 XP and do NOT burn the one-time assessment reward.
        if passed and evaluation["score"] > 0:
            raw_assessment_xp = 40 + (evaluation["score"] * 10)
            grant = grant_xp_in_session(
                db,
                sess,
                user_id=current_user.id,
                raw_amount=raw_assessment_xp,
                source="assessment",
                reference_id=str(assessment.id),
                idempotency_key=f"assessment_complete:{current_user.id}",
                description=f"Completed Skill Assessment ({evaluation['score']}/{evaluation['total_questions']})",
                counts_for_weekly=True,
                apply_daily_cap=True,
                created_at=now,
                metadata={
                    "assessment_id": assessment.id,
                    "score": evaluation["score"],
                    "total_questions": evaluation["total_questions"],
                },
                tx_id_holder=tx_id_holder,
            )
            xp_awarded = grant.xp_awarded
            xp_cap_notice = grant.xp_cap_notice
            assessment_xp_tx_id = grant.transaction_id
            new_achievements = _merge_achievements(new_achievements, grant.new_achievements)

        db["users"].update_one(
            {"id": current_user.id},
            {
                "$set": {
                    "skill_self_rating": assessment.self_rating,
                    "assessment_completed": True,
                    "assessment_score": evaluation["score"],
                },
                "$max": {"assessed_level": recommended_level},
            },
            session=sess,
        )

        if passed:
            _grant_cosmetic_in_session(db, sess, current_user.id, "emerald_scarf")
            ach = grant_achievement_in_session(db, sess, current_user.id, "trial_tested")
            if ach:
                new_achievements = _merge_achievements(new_achievements, [ach])

        db["assessments"].update_one(
            {"id": assessment.id},
            {
                "$set": {
                    "submitted_at": now,
                    "score": evaluation["score"],
                    "answered_count": evaluation["answered_count"],
                    "passed": passed,
                    "recommended_level": recommended_level,
                    "xp_awarded": xp_awarded,
                }
            },
            session=sess,
        )

        streak_update_out: StreakUpdateOut | None = None
        quests_updated_out: list[QuestProgressDeltaOut] = []
        quest_xp_awarded = 0

        if passed and evaluation["score"] > 0:
            if is_qualifying_activity("assessment", passed=True, score=evaluation["score"]):
                s_out = record_qualifying_activity_in_session(
                    db,
                    sess,
                    user_id=current_user.id,
                    activity_type="assessment",
                    activity_ref=f"assessment:{assessment.id}",
                    now_utc=now,
                )
                streak_update_out = _serialize_streak_update(s_out)
                new_achievements = _merge_achievements(new_achievements, s_out.new_achievements)

            q_out = record_quest_progress_in_session(
                db,
                sess,
                user_id=current_user.id,
                event=QuestActivityEvent(
                    activity_type="assessment",
                    activity_ref=f"assessment:{assessment.id}",
                    passed=True,
                    total_questions=evaluation["total_questions"],
                    correct_count=evaluation["score"],
                    question_results=tuple(evaluation.get("question_results", ())),
                    xp_earned=xp_awarded,
                    xp_source="assessment" if xp_awarded > 0 else "",
                    xp_transaction_id=assessment_xp_tx_id,
                ),
                now_utc=now,
                tx_id_holders=quest_tx_id_holders,
            )
            quests_updated_out = _serialize_quest_deltas(q_out.deltas)
            quest_xp_awarded = q_out.total_quest_xp_awarded
            new_achievements = _merge_achievements(new_achievements, q_out.new_achievements)

        refreshed = db["users"].find_one({"id": current_user.id}, session=sess)
        updated_user = UserDoc.model_validate(refreshed)
        response = AssessmentSubmitResponse(
            assessment_id=assessment.id,
            passed=passed,
            timed_out=timed_out,
            score=evaluation["score"],
            total_questions=evaluation["total_questions"],
            answered_count=evaluation["answered_count"],
            accuracy_pct=evaluation["accuracy_pct"],
            self_rating=assessment.self_rating,
            recommended_level=recommended_level,
            proficiency_label=proficiency_label,
            xp_awarded=xp_awarded,
            xp_cap_notice=xp_cap_notice,
            mascot_message=mascot_msg,
            user=_build_user_out(db, updated_user, session=sess, now_utc=now),
            new_achievements=new_achievements,
            streak_update=streak_update_out,
            quests_updated=quests_updated_out,
            quest_xp_awarded=quest_xp_awarded,
        )
        if idem_key:
            save_idempotency_response_in_session(
                db,
                sess,
                user_id=current_user.id,
                endpoint="assessment_submit",
                key=idem_key,
                request_hash=req_hash,
                response_body=response.model_dump(mode="json"),
            )
        return response

    try:
        return execute_submit_transaction(
            db,
            _assessment_tx,
            user_id=current_user.id,
            endpoint="assessment_submit",
            idempotency_key=idem_key,
            request_hash=req_hash,
            response_validator=AssessmentSubmitResponse.model_validate,
            tx_id_holder=tx_id_holder,
            quest_tx_id_holders=quest_tx_id_holders,
        )
    except IdempotencyConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This assessment session has already been submitted.",
        ) from exc


# ---------------------------------------------------------------------------
# Phase 2D: Daily Streak & Daily Quests Endpoints
# ---------------------------------------------------------------------------


@app.get("/api/streak", response_model=StreakSummaryOut)
def get_my_streak(
    current_user: UserDoc = Depends(get_current_user),
    db: Database[dict[str, Any]] = Depends(get_db),
):
    """Return read-only live streak status, 7-day activity calendar, freezes, and timezone state."""
    return _serialize_streak_summary(get_streak_status(db, current_user.id))


@app.post("/api/profile/timezone", response_model=TimezonePreferencesResponse)
def update_my_timezone_preferences(
    payload: TimezonePreferencesRequest,
    request: Request,
    current_user: UserDoc = Depends(get_current_user),
    db: Database[dict[str, Any]] = Depends(get_db),
):
    """Atomically update validated IANA timezone and/or auto-freeze preference."""
    _enforce_rate_limit(request, "profile_timezone", max_requests=30, window_seconds=60)
    try:
        updated_streak = update_user_streak_preferences(
            db,
            user_id=current_user.id,
            timezone_name=payload.timezone,
            auto_detected=payload.auto_detected,
            auto_freeze_enabled=payload.auto_freeze_enabled,
        )
    except InvalidTimezoneError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc
    except TimezoneCooldownError as exc:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"{exc} Next manual change allowed after {exc.can_change_at.isoformat()}.",
        ) from exc

    refreshed_raw = db["users"].find_one({"id": current_user.id})
    refreshed_user = UserDoc.model_validate(refreshed_raw) if refreshed_raw else current_user
    return TimezonePreferencesResponse(
        streak_summary=_serialize_streak_summary(updated_streak),
        user=_build_user_out(db, refreshed_user),
    )


@app.get("/api/quests/daily", response_model=DailyQuestsOut)
def get_my_daily_quests(
    include_recent_expired: bool = Query(default=True),
    current_user: UserDoc = Depends(get_current_user),
    db: Database[dict[str, Any]] = Depends(get_db),
):
    """Return today's 3 server-assigned daily quests (lazily initialized per local calendar day)."""
    snapshot = get_or_assign_daily_quests(
        db,
        user_id=current_user.id,
        include_recent_expired=include_recent_expired,
    )
    return _serialize_daily_quests(snapshot)


# ---------------------------------------------------------------------------
# Dashboard & Character/Mascot Progression Endpoints
# ---------------------------------------------------------------------------


@app.get("/api/dashboard", response_model=DashboardOut)
def get_dashboard(
    current_user: UserDoc = Depends(get_current_user),
    db: Database[dict[str, Any]] = Depends(get_db),
):
    modules = _all_modules_sorted(db)
    completed_ids = _completed_lesson_ids(db, current_user)
    unlocked_ids = _compute_unlocked_module_ids(modules, current_user, completed_ids)

    all_lessons = [lesson for mod in modules for lesson in mod.lessons]
    total_lessons = len(all_lessons)
    completed_count = sum(1 for lesson in all_lessons if lesson.id in completed_ids)
    overall_pct = int(round((completed_count / max(1, total_lessons)) * 100))

    # Find the next uncompleted lesson in an unlocked module
    next_lesson_out: LessonOut | None = None
    for mod in modules:
        if mod.id not in unlocked_ids:
            continue
        for lesson in sorted(mod.lessons, key=lambda l: l.order_index):
            if lesson.id not in completed_ids:
                next_lesson_out = LessonOut(
                    id=lesson.id,
                    module_id=lesson.module_id,
                    order_index=lesson.order_index,
                    title=lesson.title,
                    lesson_type=lesson.lesson_type,
                    is_milestone=lesson.is_milestone,
                    topic=lesson.topic,
                    difficulty=lesson.difficulty,
                    preferred_question_types=list(lesson.preferred_question_types),
                    is_dynamic=lesson.is_dynamic,
                    concept_intro=lesson.concept_intro,
                    mascot_tip=lesson.mascot_tip,
                    prompt=lesson.prompt,
                    starter_code=lesson.starter_code,
                    choices=list(lesson.choices),
                    xp_reward=lesson.xp_reward,
                    is_completed=False,
                )
                break
        if next_lesson_out is not None:
            break

    recent_txs = [
        _serialize_xp_tx(tx)
        for tx in db["xp_transactions"]
        .find({"user_id": current_user.id})
        .sort("created_at", DESCENDING)
        .limit(8)
    ]

    # Compute current all-time rank using the exact same tie-break as /api/leaderboard
    rank_all_time = _all_time_rank_for_user(db, current_user)
    streak_summary = _serialize_streak_summary(get_streak_status(db, current_user.id))
    daily_quests = _serialize_daily_quests(
        get_or_assign_daily_quests(db, user_id=current_user.id, include_recent_expired=True)
    )

    user_out = _build_user_out(db, current_user)
    return DashboardOut(
        user=user_out,
        character_info=_build_character_out(current_user.character_class),
        mascot_current=_build_mascot_stage(user_out.mascot_stage),
        total_lessons=total_lessons,
        completed_lessons_count=completed_count,
        overall_progress_pct=overall_pct,
        next_lesson=next_lesson_out,
        recent_xp=recent_txs,
        achievements=_user_achievements_list(db, current_user.id),
        rank_all_time=rank_all_time,
        streak_summary=streak_summary,
        daily_quests=daily_quests,
    )


@app.get("/api/progression", response_model=ProgressionOut)
def get_progression(
    current_user: UserDoc = Depends(get_current_user),
    db: Database[dict[str, Any]] = Depends(get_db),
):
    user_out = _build_user_out(db, current_user)
    evo = get_evolution_progress(current_user.xp)

    cosmetics = [
        CosmeticOut(
            **meta,
            unlocked=cid in current_user.unlocked_cosmetics,
            equipped=cid in current_user.equipped_cosmetics,
        )
        for cid, meta in COSMETICS_CATALOG.items()
    ]

    recent_txs = [
        _serialize_xp_tx(tx)
        for tx in db["xp_transactions"]
        .find({"user_id": current_user.id})
        .sort("created_at", DESCENDING)
        .limit(12)
    ]

    return ProgressionOut(
        user=user_out,
        character_info=_build_character_out(current_user.character_class),
        current_evolution_stage=evo["stage"],
        next_evolution_xp=evo["next_stage_xp"],
        evolution_progress_pct=evo["progress_pct"],
        mascot_current=_build_mascot_stage(user_out.mascot_stage),
        mascot_stages=[MascotStageOut(**m) for m in MASCOT_STAGES],
        cosmetics=cosmetics,
        achievements=_user_achievements_list(db, current_user.id),
        recent_xp=recent_txs,
    )


@app.get("/api/xp/ledger", response_model=XPLedgerSummaryOut)
def get_xp_ledger(
    limit: int = Query(default=30, ge=1, le=100),
    current_user: UserDoc = Depends(get_current_user),
    db: Database[dict[str, Any]] = Depends(get_db),
):
    """Return the authenticated learner's authoritative XP ledger, balance audit, and daily cap state."""
    ledger_sum, _ = compute_ledger_sum(db, current_user.id)
    daily_stats = get_daily_xp_stats(db, current_user.id)
    daily_xp = daily_stats["weekly_eligible_xp"]
    _, current_mult, _ = compute_bracketed_diminished_xp(100, daily_xp)
    txs = [
        _serialize_xp_tx(tx)
        for tx in db["xp_transactions"]
        .find({"user_id": current_user.id})
        .sort([("created_at", DESCENDING), ("id", DESCENDING)])
        .limit(limit)
    ]
    return XPLedgerSummaryOut(
        cached_xp=current_user.xp,
        ledger_sum=ledger_sum,
        is_consistent=current_user.xp == ledger_sum,
        daily_weekly_xp_today=daily_xp,
        daily_soft_cap=DAILY_SOFT_CAP_XP,
        current_daily_multiplier=current_mult,
        rewarded_chapter_quizzes_today=daily_stats["rewarded_chapter_quizzes"],
        chapter_quiz_full_limit=CHAPTER_QUIZ_FULL_XP_LIMIT,
        chapter_quiz_half_limit=CHAPTER_QUIZ_HALF_XP_LIMIT,
        transactions=txs,
    )


# ---------------------------------------------------------------------------
# Curriculum & Lesson Endpoints (With Strict Prerequisite Enforcement)
# ---------------------------------------------------------------------------


@app.get("/api/curriculum", response_model=CurriculumOut)
def get_curriculum(
    user: UserDoc | None = Depends(get_optional_user),
    db: Database[dict[str, Any]] = Depends(get_db),
):
    modules = _all_modules_sorted(db)
    completed_ids = _completed_lesson_ids(db, user)
    unlocked_ids = _compute_unlocked_module_ids(modules, user, completed_ids)
    serialized = [_serialize_module(m, unlocked_ids, completed_ids, user) for m in modules]
    total_xp = sum(m.xp_reward for m in modules)
    return CurriculumOut(modules=serialized, total_xp_available=total_xp)


@app.get("/api/curriculum/source", response_model=CurriculumSourceOut)
def get_curriculum_source(db: Database[dict[str, Any]] = Depends(get_db)):
    """Return metadata and parsed chapters of the active curriculum PDF / syllabus."""
    doc = get_active_curriculum_document(db)
    return _serialize_curriculum_source(doc)


@app.post("/api/admin/curriculum/upload-pdf", response_model=CurriculumSourceOut)
async def upload_curriculum_pdf(
    request: Request,
    file: UploadFile = File(...),
    current_user: UserDoc = Depends(get_current_user),
    db: Database[dict[str, Any]] = Depends(get_db),
):
    """Upload a study material PDF, parse chapters into MongoDB, and sync curriculum modules."""
    _enforce_rate_limit(request, "admin_curriculum", max_requests=20, window_seconds=60)
    _require_curriculum_admin(current_user)
    filename = Path((file.filename or "curriculum.pdf").strip()).name
    if not filename or not filename.lower().endswith(".pdf"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Please upload a valid .pdf study material file.",
        )

    # Read bounded bytes to prevent OOM from oversized uploads
    pdf_bytes = await file.read(MAX_PDF_UPLOAD_BYTES + 1)
    if len(pdf_bytes) > MAX_PDF_UPLOAD_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail="PDF file exceeds the 25 MB limit.",
        )
    if not pdf_bytes.startswith(b"%PDF-"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded file is not a valid PDF document.",
        )

    try:
        synced = await run_in_threadpool(
            ingest_pdf_bytes,
            db,
            pdf_bytes,
            source_filename=filename,
            save_to_disk=True,
            force=True,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("PDF curriculum ingestion failed for %s", filename)
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Failed to parse the uploaded PDF. Ensure it is a valid, unencrypted text PDF.",
        ) from exc

    return _serialize_curriculum_source(synced)


@app.post("/api/admin/curriculum/reload", response_model=CurriculumSourceOut)
def reload_curriculum_pdf(
    request: Request,
    current_user: UserDoc = Depends(get_current_user),
    db: Database[dict[str, Any]] = Depends(get_db),
):
    """Re-ingest PDFs from backend/content/modules/ (or backend/content/curriculum.pdf) into MongoDB."""
    _enforce_rate_limit(request, "admin_curriculum", max_requests=20, window_seconds=60)
    _require_curriculum_admin(current_user)
    mod_pdfs = list_module_pdf_files()
    pdf_path = get_configured_pdf_path()
    if not mod_pdfs and not (pdf_path.exists() and pdf_path.is_file()):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No curriculum PDFs found on disk to reload.",
        )
    try:
        synced = ensure_curriculum_synced(db, force=True)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return _serialize_curriculum_source(synced)


# ---------------------------------------------------------------------------
# Dynamic Quiz Session Endpoints (Curriculum-Grounded, Multi-Type, Non-Repeating)
# ---------------------------------------------------------------------------


@app.post("/api/quiz/start", response_model=DynamicQuizStartResponse)
def start_dynamic_quiz(
    payload: DynamicQuizStartRequest,
    request: Request,
    user: UserDoc | None = Depends(get_optional_user),
    db: Database[dict[str, Any]] = Depends(get_db),
):
    """Generate a fresh, curriculum-grounded dynamic quiz session for a module or specific lesson."""
    _enforce_rate_limit(request, "quiz_start", max_requests=40, window_seconds=60)
    modules = _all_modules_sorted(db)
    module = next((m for m in modules if m.id == payload.module_id), None)
    if module is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Module not found.")

    if module.order_index > 1 and user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Sign in to generate quizzes beyond Level 1.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    completed_ids = _completed_lesson_ids(db, user)
    unlocked_ids = _compute_unlocked_module_ids(modules, user, completed_ids)
    if module.id not in unlocked_ids:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Level {module.order_index} is locked. Complete the Level {module.order_index - 1} Star Trial first!",
        )

    lesson: LessonDoc | None = None
    if payload.lesson_id is not None:
        lesson = next((l for l in module.lessons if l.id == payload.lesson_id), None)
        if lesson is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Lesson not found.")

    count = 1 if (lesson is not None and payload.count == 1) else payload.count
    preferred_types = payload.question_types
    topic_focus = ""
    difficulty = payload.difficulty
    xp_reward = 25

    if lesson is not None:
        # Enforce the lesson's server-defined difficulty and question types so callers cannot
        # downgrade a Hard Coding Star Milestone to an Easy MCQ.
        count = 1
        preferred_types = (
            list(lesson.preferred_question_types)
            if lesson.preferred_question_types
            else preferred_types
        )
        topic_focus = lesson.topic or lesson.title
        difficulty = (
            lesson.difficulty
            if lesson.difficulty in ("easy", "medium", "hard")
            else difficulty
        )
        xp_reward = lesson.xp_reward

    questions, gen_source, curr_doc = generate_dynamic_questions(
        db,
        chapter_orders=[module.order_index],
        count=count,
        difficulty=difficulty,
        preferred_types=preferred_types,
        allow_code_execution=True,
        user=user,
        scope=f"module:{module.id}",
        topic_focus=topic_focus,
        lesson_id=lesson.id if lesson else None,
        xp_reward=xp_reward,
        points=20,
    )

    session_id = get_next_sequence(db, "quiz_sessions")
    session_doc = QuizSessionDoc(
        id=session_id,
        session_type="lesson" if lesson is not None and count == 1 else "module_quiz",
        user_id=user.id if user else None,
        module_id=module.id,
        lesson_id=lesson.id if lesson else None,
        difficulty=difficulty,
        curriculum_hash=curr_doc.content_hash,
        generation_source=gen_source,
        questions=questions,
        total_questions=len(questions),
    )
    db["quiz_sessions"].insert_one(session_doc.model_dump())

    return DynamicQuizStartResponse(
        session_id=session_id,
        module_id=module.id,
        lesson_id=lesson.id if lesson else None,
        module_title=module.title,
        difficulty=difficulty,
        generation_source=gen_source,
        curriculum_source=curr_doc.source_filename,
        questions=[_serialize_dynamic_question(q) for q in questions],
    )


@app.post("/api/quiz/submit", response_model=DynamicQuizSubmitResponse)
def submit_dynamic_quiz(
    payload: DynamicQuizSubmitRequest,
    request: Request,
    user: UserDoc | None = Depends(get_optional_user),
    db: Database[dict[str, Any]] = Depends(get_db),
):
    """Grade a dynamically generated quiz session server-side and atomically award XP/progress."""
    _enforce_rate_limit(request, "quiz_submit", max_requests=60, window_seconds=60)
    idem_key = _extract_idempotency_key(request)
    req_hash = compute_request_hash(payload.model_dump(mode="json"))
    if user is not None and idem_key:
        try:
            cached = load_idempotency_response(
                db,
                user_id=user.id,
                endpoint="quiz_submit",
                key=idem_key,
                request_hash=req_hash,
            )
        except IdempotencyConflictError as exc:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
        if cached is not None:
            return DynamicQuizSubmitResponse.model_validate(cached)

    raw = db["quiz_sessions"].find_one({"id": payload.session_id})
    if raw is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Quiz session not found.")

    session = QuizSessionDoc.model_validate(raw)
    if session.session_type not in ("lesson", "module_quiz"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This session cannot be submitted via the chapter quiz endpoint.",
        )
    if session.user_id is not None and (user is None or user.id != session.user_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have access to submit this quiz session.",
        )
    if session.user_id is None and user is not None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Guest quiz sessions cannot be submitted by an authenticated account.",
        )
    if session.submitted_at is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This quiz session has already been submitted. Start a fresh quiz!",
        )

    modules = _all_modules_sorted(db)
    module = next((m for m in modules if m.id == session.module_id), None)
    if module is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Module not found.")

    lesson: LessonDoc | None = (
        next((l for l in module.lessons if l.id == session.lesson_id), None)
        if session.lesson_id is not None
        else None
    )

    # Grade all questions outside transaction so sandbox execution never holds DB locks
    ans_map = {a.question_id: a for a in payload.answers}
    results: list[DynamicQuestionGradeOut] = []
    quiz_q_results: list[dict[str, Any]] = []
    correct_count = 0
    for q in session.questions:
        ans = ans_map.get(q.id)
        graded = grade_dynamic_question(
            q,
            selected_choice_index=ans.selected_choice_index if ans else None,
            text_answer=ans.text_answer if ans else None,
            code=ans.code if ans else None,
        )
        is_ok = bool(graded["correct"])
        if is_ok:
            correct_count += 1
        quiz_q_results.append(
            {
                "question_type": q.question_type,
                "question_hash": ensure_question_hash(q, scope_prefix=f"quiz:{session.id}"),
                "correct": is_ok,
            }
        )
        results.append(DynamicQuestionGradeOut(**graded))

    total_questions = len(session.questions)
    accuracy_pct = int(round((correct_count / max(1, total_questions)) * 100))
    passed = accuracy_pct >= 60 if total_questions > 1 else correct_count == total_questions
    now = datetime.now(timezone.utc)
    tx_id_holder: list[int] = []
    quest_tx_id_holders: dict[str, list[int]] = {}

    def _quiz_submit_tx(sess: ClientSession) -> DynamicQuizSubmitResponse:
        if user is not None and idem_key:
            cached_in_tx = load_idempotency_response(
                db,
                user_id=user.id,
                endpoint="quiz_submit",
                key=idem_key,
                request_hash=req_hash,
                session=sess,
            )
            if cached_in_tx is not None:
                return DynamicQuizSubmitResponse.model_validate(cached_in_tx)

        xp_earned = 0
        raw_xp = 0
        already_completed = False
        reward_kind = "failed_attempt"
        xp_cap_notice: str | None = None
        leveled_up = False
        new_level: int | None = None
        evolved = False
        evolution_stage: int | None = None
        mascot_stage: int | None = None
        unlocked_next_module: int | None = None
        new_achievements: list[AchievementOut] = []
        updated_user: UserDoc | None = user
        streak_update_out: StreakUpdateOut | None = None
        quests_updated_out: list[QuestProgressDeltaOut] = []
        quest_xp_awarded = 0

        if session.lesson_id is not None and lesson is not None:
            if passed:
                if user is not None:
                    completed_before = _completed_lesson_ids(db, user, session=sess)
                    unlocked_before = _compute_unlocked_module_ids(modules, user, completed_before)
                    outcome = complete_lesson_in_session(
                        db,
                        sess,
                        user_id=user.id,
                        module=module,
                        lesson=lesson,
                        modules=modules,
                        unlocked_ids_before=unlocked_before,
                        quiz_session_id=session.id,
                        quiz_session_score=accuracy_pct,
                        quiz_session_correct_count=correct_count,
                        now=now,
                        tx_id_holder=tx_id_holder,
                    )
                    updated_user = outcome.user
                    xp_earned = outcome.xp_earned
                    raw_xp = outcome.raw_xp
                    already_completed = outcome.already_completed
                    reward_kind = outcome.reward_kind
                    xp_cap_notice = outcome.xp_cap_notice
                    leveled_up = outcome.leveled_up
                    new_level = outcome.new_level
                    evolved = outcome.evolved
                    evolution_stage = outcome.evolution_stage
                    mascot_stage = outcome.mascot_stage
                    unlocked_next_module = outcome.unlocked_next_module
                    new_achievements = list(outcome.new_achievements)

                    first_comp = not outcome.already_completed
                    solved_types = [
                        r["question_type"] for r in quiz_q_results if r["correct"]
                    ]
                    qualifies_lesson_streak = first_comp or any(
                        is_qualifying_activity(
                            "lesson",
                            passed=True,
                            first_completion=False,
                            question_type=qt,
                        )
                        for qt in solved_types
                    )
                    if qualifies_lesson_streak:
                        s_out = record_qualifying_activity_in_session(
                            db,
                            sess,
                            user_id=user.id,
                            activity_type="lesson",
                            activity_ref=(
                                f"lesson:{lesson.id}"
                                if first_comp
                                else f"lesson_practice:{lesson.id}:{session.id}"
                            ),
                            now_utc=now,
                        )
                        streak_update_out = _serialize_streak_update(s_out)
                        new_achievements = _merge_achievements(
                            new_achievements, s_out.new_achievements
                        )

                    q_out = record_quest_progress_in_session(
                        db,
                        sess,
                        user_id=user.id,
                        event=QuestActivityEvent(
                            activity_type="lesson",
                            activity_ref=f"lesson:{lesson.id}:{session.id}",
                            passed=True,
                            first_completion=first_comp,
                            is_milestone=lesson.is_milestone,
                            lesson_id=lesson.id,
                            total_questions=total_questions,
                            correct_count=correct_count,
                            question_results=tuple(quiz_q_results),
                            xp_earned=outcome.xp_earned,
                            xp_source="lesson" if outcome.xp_earned > 0 else "",
                            xp_transaction_id=outcome.transaction_id,
                        ),
                        now_utc=now,
                        tx_id_holders=quest_tx_id_holders,
                    )
                    updated_user = q_out.user
                    quests_updated_out = _serialize_quest_deltas(q_out.deltas)
                    quest_xp_awarded = q_out.total_quest_xp_awarded
                    leveled_up = leveled_up or q_out.leveled_up
                    evolved = evolved or q_out.evolved
                    new_level = q_out.new_level
                    evolution_stage = q_out.evolution_stage
                    mascot_stage = q_out.mascot_stage
                    new_achievements = _merge_achievements(
                        new_achievements, q_out.new_achievements
                    )
                else:
                    claim = db["quiz_sessions"].update_one(
                        {"id": session.id, "submitted_at": None},
                        {
                            "$set": {
                                "submitted_at": now,
                                "score": accuracy_pct,
                                "correct_count": correct_count,
                                "passed": True,
                                "xp_awarded": lesson.xp_reward,
                                "reward_status": "guest",
                            }
                        },
                        session=sess,
                    )
                    if claim.matched_count == 0:
                        raise PermissionError("ALREADY_SUBMITTED")
                    xp_earned = lesson.xp_reward
                    raw_xp = lesson.xp_reward
                    reward_kind = "guest"
            else:
                # Failed lesson attempt stays retryable (submitted_at remains None)
                db["quiz_sessions"].update_one(
                    {"id": session.id, "submitted_at": None},
                    {
                        "$inc": {"attempt_count": 1},
                        "$set": {
                            "score": accuracy_pct,
                            "correct_count": correct_count,
                            "passed": False,
                            "reward_status": "failed_attempt",
                        },
                    },
                    session=sess,
                )
        else:
            # Full dynamic chapter quiz: atomically claim single-use session
            claim = db["quiz_sessions"].update_one(
                {"id": session.id, "submitted_at": None},
                {
                    "$set": {
                        "submitted_at": now,
                        "score": accuracy_pct,
                        "correct_count": correct_count,
                        "passed": passed,
                    }
                },
                session=sess,
            )
            if claim.matched_count == 0:
                raise PermissionError("ALREADY_SUBMITTED")

            if passed:
                base_quiz_xp = max(15, correct_count * 15)
                raw_xp = base_quiz_xp
                if user is not None:
                    grant = grant_xp_in_session(
                        db,
                        sess,
                        user_id=user.id,
                        raw_amount=base_quiz_xp,
                        source="quiz",
                        reference_id=f"quiz_session:{session.id}",
                        idempotency_key=f"quiz_session:{user.id}:{session.id}",
                        description=f"Dynamic Quiz: {module.title} ({correct_count}/{total_questions})",
                        counts_for_weekly=True,
                        apply_daily_cap=True,
                        apply_chapter_quiz_limit=True,
                        created_at=now,
                        metadata={
                            "module_id": module.id,
                            "session_id": session.id,
                            "correct_count": correct_count,
                            "total_questions": total_questions,
                        },
                        tx_id_holder=tx_id_holder,
                    )
                    updated_user = grant.user
                    xp_earned = grant.xp_awarded
                    xp_cap_notice = grant.xp_cap_notice
                    leveled_up = grant.leveled_up
                    new_level = grant.new_level
                    evolved = grant.evolved
                    evolution_stage = grant.evolution_stage
                    mascot_stage = grant.mascot_stage
                    new_achievements = list(grant.new_achievements)
                    reward_kind = (
                        "capped"
                        if grant.capped
                        else ("diminished" if grant.diminished else "chapter_quiz")
                    )
                    db["quiz_sessions"].update_one(
                        {"id": session.id},
                        {
                            "$set": {
                                "xp_awarded": xp_earned,
                                "xp_transaction_id": grant.transaction_id,
                                "xp_cap_notice": xp_cap_notice or "",
                                "reward_status": reward_kind,
                            }
                        },
                        session=sess,
                    )

                    if is_qualifying_activity(
                        "quiz", passed=True, total_questions=total_questions
                    ):
                        s_out = record_qualifying_activity_in_session(
                            db,
                            sess,
                            user_id=user.id,
                            activity_type="quiz",
                            activity_ref=f"quiz_session:{session.id}",
                            now_utc=now,
                        )
                        streak_update_out = _serialize_streak_update(s_out)
                        new_achievements = _merge_achievements(
                            new_achievements, s_out.new_achievements
                        )

                    q_out = record_quest_progress_in_session(
                        db,
                        sess,
                        user_id=user.id,
                        event=QuestActivityEvent(
                            activity_type="quiz",
                            activity_ref=f"quiz_session:{session.id}",
                            passed=True,
                            total_questions=total_questions,
                            correct_count=correct_count,
                            question_results=tuple(quiz_q_results),
                            xp_earned=xp_earned,
                            xp_source="quiz" if xp_earned > 0 else "",
                            xp_transaction_id=grant.transaction_id,
                        ),
                        now_utc=now,
                        tx_id_holders=quest_tx_id_holders,
                    )
                    updated_user = q_out.user
                    quests_updated_out = _serialize_quest_deltas(q_out.deltas)
                    quest_xp_awarded = q_out.total_quest_xp_awarded
                    leveled_up = leveled_up or q_out.leveled_up
                    evolved = evolved or q_out.evolved
                    new_level = q_out.new_level
                    evolution_stage = q_out.evolution_stage
                    mascot_stage = q_out.mascot_stage
                    new_achievements = _merge_achievements(
                        new_achievements, q_out.new_achievements
                    )
                else:
                    xp_earned = base_quiz_xp
                    reward_kind = "guest"
                    db["quiz_sessions"].update_one(
                        {"id": session.id},
                        {"$set": {"xp_awarded": xp_earned, "reward_status": "guest"}},
                        session=sess,
                    )
            else:
                db["quiz_sessions"].update_one(
                    {"id": session.id},
                    {"$set": {"xp_awarded": 0, "reward_status": "failed_attempt"}},
                    session=sess,
                )

        if passed:
            mascot_feedback = (
                f"Brilliant mastery! {correct_count}/{total_questions} ({accuracy_pct}%) on {module.title}!"
            )
            if already_completed:
                mascot_feedback = (
                    "Already mastered—and still sharp! Keep advancing along the quest path."
                )
            elif unlocked_next_module:
                mascot_feedback += " You also unlocked the next chapter!"
        else:
            mascot_feedback = (
                f"You scored {correct_count}/{total_questions} ({accuracy_pct}%). Review the feedback and try a fresh set of questions!"
            )

        user_out = _build_user_out(db, updated_user, session=sess, now_utc=now) if updated_user else None
        response = DynamicQuizSubmitResponse(
            session_id=session.id,
            module_id=module.id,
            lesson_id=session.lesson_id,
            correct_count=correct_count,
            total_questions=total_questions,
            accuracy_pct=accuracy_pct,
            passed=passed,
            xp_earned=xp_earned,
            raw_xp=raw_xp,
            total_xp=updated_user.xp if updated_user else None,
            already_completed=already_completed,
            reward_kind=reward_kind,
            xp_cap_notice=xp_cap_notice,
            mascot_feedback=mascot_feedback,
            results=results,
            leveled_up=leveled_up,
            new_level=new_level,
            evolved=evolved,
            evolution_stage=evolution_stage,
            mascot_stage=mascot_stage,
            unlocked_next_module=unlocked_next_module,
            new_achievements=new_achievements,
            streak_update=streak_update_out,
            quests_updated=quests_updated_out,
            quest_xp_awarded=quest_xp_awarded,
            user=user_out,
        )
        if user is not None and idem_key and (passed or session.lesson_id is None):
            save_idempotency_response_in_session(
                db,
                sess,
                user_id=user.id,
                endpoint="quiz_submit",
                key=idem_key,
                request_hash=req_hash,
                response_body=response.model_dump(mode="json"),
            )
        return response

    try:
        return execute_submit_transaction(
            db,
            _quiz_submit_tx,
            user_id=user.id if user else None,
            endpoint="quiz_submit",
            idempotency_key=idem_key,
            request_hash=req_hash,
            response_validator=DynamicQuizSubmitResponse.model_validate,
            tx_id_holder=tx_id_holder,
            quest_tx_id_holders=quest_tx_id_holders,
        )
    except IdempotencyConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This quiz session has already been submitted. Start a fresh quiz!",
        ) from exc


@app.get("/api/curriculum/modules/{module_id}/study", response_model=ModuleStudyMaterialOut)
def get_module_study_material(
    module_id: int,
    user: UserDoc | None = Depends(get_optional_user),
    db: Database[dict[str, Any]] = Depends(get_db),
):
    """Return structured study material (sections, code examples, objectives, key terms) from the PDF."""
    modules = _all_modules_sorted(db)
    module = next((m for m in modules if m.id == module_id), None)
    if module is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Module not found.")

    if module.order_index > 1:
        if user is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Sign in to study modules beyond Module 1.",
                headers={"WWW-Authenticate": "Bearer"},
            )
        completed_ids = _completed_lesson_ids(db, user)
        unlocked_ids = _compute_unlocked_module_ids(modules, user, completed_ids)
        if module.id not in unlocked_ids:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Module {module.order_index} is locked. Complete Module {module.order_index - 1} first!",
            )

    curr_doc = get_active_curriculum_document(db)
    chapter = next((ch for ch in curr_doc.chapters if ch.order_index == module.order_index), None)
    if chapter is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Study material not found.")

    pdf_path = resolve_chapter_pdf_path(chapter, curr_doc)
    key_terms_list = chapter.key_term_definitions or [
        {"term": q["term"], "definition": q["definition"]}
        for q in chapter.extracted_questions
        if q.get("kind") == "key_term" and q.get("term")
    ]

    return ModuleStudyMaterialOut(
        module_id=module.id,
        order_index=module.order_index,
        title=chapter.title,
        subtitle=chapter.subtitle,
        difficulty=chapter.difficulty,
        description=chapter.description,
        source_filename=curr_doc.source_filename,
        pdf_available=pdf_path is not None,
        pdf_filename=pdf_path.name if pdf_path is not None else "",
        learning_objectives=list(chapter.learning_objectives),
        sections=[
            StudySectionOut(
                number=sec.number,
                title=sec.title,
                body=sec.body,
                bullets=list(sec.bullets),
                code_examples=list(sec.code_examples),
            )
            for sec in chapter.study_sections
        ],
        key_terms=[KeyTermOut(term=kt["term"], definition=kt["definition"]) for kt in key_terms_list],
    )


@app.get("/api/curriculum/modules/{module_id}/pdf")
def get_module_pdf_file(
    module_id: int,
    user: UserDoc | None = Depends(get_optional_user),
    db: Database[dict[str, Any]] = Depends(get_db),
):
    """Stream the actual uploaded PDF file for a module so learners can preview it inline."""
    modules = _all_modules_sorted(db)
    module = next((m for m in modules if m.id == module_id), None)
    if module is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Module not found.")

    if module.order_index > 1:
        if user is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Sign in to preview PDFs beyond Module 1.",
                headers={"WWW-Authenticate": "Bearer"},
            )
        completed_ids = _completed_lesson_ids(db, user)
        unlocked_ids = _compute_unlocked_module_ids(modules, user, completed_ids)
        if module.id not in unlocked_ids:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Module {module.order_index} is locked. Complete Module {module.order_index - 1} first!",
            )

    curr_doc = get_active_curriculum_document(db)
    chapter = next((ch for ch in curr_doc.chapters if ch.order_index == module.order_index), None)
    if chapter is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Module chapter not found.")

    pdf_path = resolve_chapter_pdf_path(chapter, curr_doc)
    if pdf_path is None or not pdf_path.exists():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No uploaded PDF file is available for this module.",
        )

    safe_pdf_name = re.sub(r"[^A-Za-z0-9._-]", "_", pdf_path.name) or f"module_{module_id}.pdf"
    return FileResponse(
        path=str(pdf_path),
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'inline; filename="{safe_pdf_name}"',
            "Cache-Control": "no-cache",
        },
    )


@app.get("/api/curriculum/modules/{module_id}", response_model=ModuleOut)
def get_module_detail(
    module_id: int,
    user: UserDoc | None = Depends(get_optional_user),
    db: Database[dict[str, Any]] = Depends(get_db),
):
    modules = _all_modules_sorted(db)
    module = next((m for m in modules if m.id == module_id), None)
    if module is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Module not found.")

    if module.order_index > 1 and user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Create a free account or sign in to unlock modules beyond Level 1.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    completed_ids = _completed_lesson_ids(db, user)
    unlocked_ids = _compute_unlocked_module_ids(modules, user, completed_ids)

    if module.id not in unlocked_ids:
        if user is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Authentication required for this level.",
                headers={"WWW-Authenticate": "Bearer"},
            )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Level {module.order_index} is locked. Complete the Level {module.order_index - 1} Star Trial first!",
        )

    return _serialize_module(module, unlocked_ids, completed_ids, user)


@app.post("/api/lessons/run", response_model=CodeRunResponse)
def run_code_snippet(payload: CodeRunRequest, request: Request):
    _enforce_rate_limit(request, "sandbox_run", max_requests=45, window_seconds=60)
    result = execute_python_safely(payload.code)
    return CodeRunResponse(success=result.success, stdout=result.stdout, error=result.error)


@app.post("/api/lessons/submit", response_model=LessonSubmitResponse)
def submit_lesson(
    payload: LessonSubmitRequest,
    request: Request,
    user: UserDoc | None = Depends(get_optional_user),
    db: Database[dict[str, Any]] = Depends(get_db),
):
    _enforce_rate_limit(request, "lesson_submit", max_requests=60, window_seconds=60)
    idem_key = _extract_idempotency_key(request)
    req_hash = compute_request_hash(payload.model_dump(mode="json"))
    if user is not None and idem_key:
        try:
            cached = load_idempotency_response(
                db,
                user_id=user.id,
                endpoint="lesson_submit",
                key=idem_key,
                request_hash=req_hash,
            )
        except IdempotencyConflictError as exc:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
        if cached is not None:
            return LessonSubmitResponse.model_validate(cached)

    modules = _all_modules_sorted(db)
    module = next((m for m in modules if m.id == payload.module_id), None)
    if module is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Lesson not found.")

    if module.order_index > 1 and user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Please sign in to submit lessons beyond Level 1.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    completed_ids = _completed_lesson_ids(db, user)
    unlocked_ids = _compute_unlocked_module_ids(modules, user, completed_ids)
    if module.id not in unlocked_ids:
        if user is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Please sign in to submit lessons beyond Level 1.",
                headers={"WWW-Authenticate": "Bearer"},
            )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Level {module.order_index} is locked. Complete the Level {module.order_index - 1} Star Trial first!",
        )

    lesson: LessonDoc | None = next(
        (item for item in module.lessons if item.id == payload.lesson_id), None
    )
    if lesson is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Lesson not found.")

    stdout = ""
    error = None
    correct = False
    mascot_feedback = ""
    explanation = ""
    target_q: DynamicQuestionDoc | None = None

    # Grade answer outside transaction so sandbox execution never holds DB locks
    if payload.session_id is not None:
        raw_session = db["quiz_sessions"].find_one({"id": payload.session_id})
        if raw_session is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Quiz session not found."
            )
        session = QuizSessionDoc.model_validate(raw_session)
        if session.user_id is not None and (user is None or user.id != session.user_id):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You do not have access to this quiz session.",
            )
        if session.user_id is None and user is not None:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Guest quiz sessions cannot be submitted by an authenticated account.",
            )
        # Strictly bind lesson submission to a single-lesson session for this exact lesson
        if (
            session.session_type != "lesson"
            or session.module_id != module.id
            or session.lesson_id != lesson.id
        ):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="This quiz session does not match the submitted lesson.",
            )
        if session.submitted_at is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="This lesson session has already been completed. Start a fresh question!",
            )
        target_q = (
            next((q for q in session.questions if q.id == payload.question_id), None)
            if payload.question_id
            else (session.questions[0] if session.questions else None)
        )
        if target_q is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Dynamic question not found in session."
            )
        graded = grade_dynamic_question(
            target_q,
            selected_choice_index=payload.selected_choice_index,
            text_answer=payload.text_answer,
            code=payload.code,
        )
        correct = bool(graded["correct"])
        stdout = str(graded["stdout"])
        error = graded["error"]
        mascot_feedback = str(graded["feedback"])
        explanation = str(graded.get("explanation", ""))
    elif lesson.lesson_type == "quiz" and lesson.choices:
        if payload.selected_choice_index is None:
            return LessonSubmitResponse(
                correct=False,
                xp_earned=0,
                raw_xp=0,
                reward_kind="failed_attempt",
                total_xp=user.xp if user else None,
                mascot_feedback="Pick one of the answer choices before checking!",
                user=_build_user_out(db, user) if user else None,
            )
        correct = payload.selected_choice_index == lesson.correct_choice_index
        mascot_feedback = (
            "Hoot-ray! Nailed it—your Python instincts are razor sharp!"
            if correct
            else f"Not quite! Hint: {lesson.mascot_tip}"
        )
    elif lesson.expected_output:
        code = (payload.code or "").strip()
        if not code:
            return LessonSubmitResponse(
                correct=False,
                xp_earned=0,
                raw_xp=0,
                reward_kind="failed_attempt",
                total_xp=user.xp if user else None,
                mascot_feedback="Your editor is empty! Write a Python spell and run it.",
                user=_build_user_out(db, user) if user else None,
            )
        result = execute_python_safely(code)
        stdout = result.stdout
        error = result.error

        if not result.success:
            return LessonSubmitResponse(
                correct=False,
                xp_earned=0,
                raw_xp=0,
                reward_kind="failed_attempt",
                total_xp=user.xp if user else None,
                mascot_feedback="Whoops, Python hit a snag! Check the error console and try again.",
                stdout=stdout,
                error=error,
                user=_build_user_out(db, user) if user else None,
            )

        missing_kw = [kw for kw in lesson.expected_keywords if kw not in code]
        actual_out = stdout.strip()
        expected_out = lesson.expected_output.strip()

        if missing_kw:
            correct = False
            mascot_feedback = (
                f"Your code ran, but make sure you use `{missing_kw[0]}` in your solution!"
            )
        elif actual_out == expected_out:
            correct = True
            mascot_feedback = (
                "Pure Python magic! Output matched perfectly—my spiritual aura grows brighter!"
            )
        else:
            correct = False
            mascot_feedback = (
                f"Almost there! Expected `{expected_out}` but got `{actual_out or '(nothing)'}`."
            )
    else:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This lesson uses dynamically generated questions. Start a session via POST /api/quiz/start and pass session_id.",
        )

    if not correct:
        # Track failed attempt without closing session so learners can retry immediately
        if payload.session_id is not None:
            db["quiz_sessions"].update_one(
                {"id": payload.session_id, "submitted_at": None},
                {"$inc": {"attempt_count": 1}, "$set": {"reward_status": "failed_attempt"}},
            )
        return LessonSubmitResponse(
            correct=False,
            xp_earned=0,
            raw_xp=0,
            reward_kind="failed_attempt",
            total_xp=user.xp if user else None,
            mascot_feedback=mascot_feedback,
            explanation=explanation,
            stdout=stdout,
            error=error,
            user=_build_user_out(db, user) if user else None,
        )

    now = datetime.now(timezone.utc)
    if user is None:
        if payload.session_id is not None:
            claimed = db["quiz_sessions"].update_one(
                {"id": payload.session_id, "submitted_at": None},
                {
                    "$set": {
                        "submitted_at": now,
                        "correct_count": 1,
                        "passed": True,
                        "xp_awarded": lesson.xp_reward,
                        "reward_status": "guest",
                    }
                },
            )
            if claimed.matched_count == 0:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="This lesson session has already been completed.",
                )
        return LessonSubmitResponse(
            correct=True,
            xp_earned=lesson.xp_reward,
            raw_xp=lesson.xp_reward,
            total_xp=None,
            already_completed=False,
            reward_kind="guest",
            mascot_feedback=mascot_feedback + " Sign in to save this XP to your Pyrex profile!",
            explanation=explanation,
            stdout=stdout,
            error=error,
        )

    tx_id_holder: list[int] = []
    quest_tx_id_holders: dict[str, list[int]] = {}

    if target_q is not None:
        lesson_q_type = target_q.question_type
        lesson_q_results = (
            {
                "question_type": target_q.question_type,
                "question_hash": ensure_question_hash(target_q, scope_prefix=f"lesson:{lesson.id}"),
                "correct": True,
            },
        )
    else:
        lesson_q_type = "code" if lesson.expected_output else lesson.lesson_type
        lesson_q_results = (
            {
                "question_type": lesson_q_type,
                "question_hash": ensure_question_hash(lesson, scope_prefix=f"static_lesson:{lesson.id}"),
                "correct": True,
            },
        )

    def _lesson_submit_tx(sess: ClientSession) -> LessonSubmitResponse:
        if idem_key:
            cached_in_tx = load_idempotency_response(
                db,
                user_id=user.id,
                endpoint="lesson_submit",
                key=idem_key,
                request_hash=req_hash,
                session=sess,
            )
            if cached_in_tx is not None:
                return LessonSubmitResponse.model_validate(cached_in_tx)

        completed_before = _completed_lesson_ids(db, user, session=sess)
        unlocked_before = _compute_unlocked_module_ids(modules, user, completed_before)
        outcome = complete_lesson_in_session(
            db,
            sess,
            user_id=user.id,
            module=module,
            lesson=lesson,
            modules=modules,
            unlocked_ids_before=unlocked_before,
            quiz_session_id=payload.session_id,
            quiz_session_score=100,
            quiz_session_correct_count=1,
            now=now,
            tx_id_holder=tx_id_holder,
        )

        new_achievements = list(outcome.new_achievements)
        streak_update_out: StreakUpdateOut | None = None
        first_comp = not outcome.already_completed
        if is_qualifying_activity(
            "lesson",
            passed=True,
            first_completion=first_comp,
            question_type=lesson_q_type,
        ):
            s_out = record_qualifying_activity_in_session(
                db,
                sess,
                user_id=user.id,
                activity_type="lesson",
                activity_ref=(
                    f"lesson:{lesson.id}"
                    if first_comp
                    else f"lesson_practice:{lesson.id}:{payload.session_id or int(now.timestamp())}"
                ),
                now_utc=now,
            )
            streak_update_out = _serialize_streak_update(s_out)
            new_achievements = _merge_achievements(new_achievements, s_out.new_achievements)

        q_out = record_quest_progress_in_session(
            db,
            sess,
            user_id=user.id,
            event=QuestActivityEvent(
                activity_type="lesson",
                activity_ref=f"lesson:{lesson.id}:{payload.session_id or 'static'}",
                passed=True,
                first_completion=first_comp,
                is_milestone=lesson.is_milestone,
                lesson_id=lesson.id,
                total_questions=1,
                correct_count=1,
                question_results=lesson_q_results,
                xp_earned=outcome.xp_earned,
                xp_source="lesson" if outcome.xp_earned > 0 else "",
                xp_transaction_id=outcome.transaction_id,
            ),
            now_utc=now,
            tx_id_holders=quest_tx_id_holders,
        )
        final_user = q_out.user
        quests_updated_out = _serialize_quest_deltas(q_out.deltas)
        quest_xp_awarded = q_out.total_quest_xp_awarded
        new_achievements = _merge_achievements(new_achievements, q_out.new_achievements)

        feedback_msg = mascot_feedback
        if outcome.already_completed:
            feedback_msg = (
                "Already mastered—and still sharp! Keep advancing along the quest path."
            )
        elif outcome.unlocked_next_module is not None:
            next_mod = next(
                (m for m in modules if m.id == outcome.unlocked_next_module), None
            )
            if next_mod is not None:
                feedback_msg = f"Star Milestone conquered! You unlocked {next_mod.title}!"

        response = LessonSubmitResponse(
            correct=True,
            xp_earned=outcome.xp_earned,
            raw_xp=outcome.raw_xp,
            total_xp=final_user.xp,
            already_completed=outcome.already_completed,
            reward_kind=outcome.reward_kind,
            xp_cap_notice=outcome.xp_cap_notice,
            mascot_feedback=feedback_msg,
            explanation=explanation,
            stdout=stdout,
            error=error,
            leveled_up=outcome.leveled_up or q_out.leveled_up,
            new_level=q_out.new_level,
            evolved=outcome.evolved or q_out.evolved,
            evolution_stage=q_out.evolution_stage,
            mascot_stage=q_out.mascot_stage,
            unlocked_next_module=outcome.unlocked_next_module,
            new_achievements=new_achievements,
            streak_update=streak_update_out,
            quests_updated=quests_updated_out,
            quest_xp_awarded=quest_xp_awarded,
            user=_build_user_out(db, final_user, session=sess, now_utc=now),
        )
        if idem_key:
            save_idempotency_response_in_session(
                db,
                sess,
                user_id=user.id,
                endpoint="lesson_submit",
                key=idem_key,
                request_hash=req_hash,
                response_body=response.model_dump(mode="json"),
            )
        return response

    try:
        return execute_submit_transaction(
            db,
            _lesson_submit_tx,
            user_id=user.id,
            endpoint="lesson_submit",
            idempotency_key=idem_key,
            request_hash=req_hash,
            response_validator=LessonSubmitResponse.model_validate,
            tx_id_holder=tx_id_holder,
            quest_tx_id_holders=quest_tx_id_holders,
        )
    except IdempotencyConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This lesson session has already been completed.",
        ) from exc


# ---------------------------------------------------------------------------
# Leaderboard Endpoint (Authoritative Ledger — Weekly & All-Time)
# ---------------------------------------------------------------------------


@app.get("/api/leaderboard", response_model=LeaderboardOut)
def get_leaderboard(
    period: str = Query(default="all_time", pattern=r"^(all_time|weekly)$"),
    user: UserDoc | None = Depends(get_optional_user),
    db: Database[dict[str, Any]] = Depends(get_db),
):
    entries: list[LeaderboardEntryOut] = []
    current_rank: int | None = None

    if period == "weekly":
        cutoff = datetime.now(timezone.utc) - timedelta(days=7)
        weekly_match = {"created_at": {"$gte": cutoff}, "counts_for_weekly": {"$ne": False}}
        positive_last_tx_expr = {
            "$max": {"$cond": [{"$gt": ["$amount", 0]}, "$created_at", None]}
        }
        pipeline = [
            {"$match": weekly_match},
            {
                "$group": {
                    "_id": "$user_id",
                    "weekly_xp": {"$sum": "$amount"},
                    "last_tx_at": positive_last_tx_expr,
                }
            },
            {"$match": {"weekly_xp": {"$gt": 0}}},
            {"$sort": {"weekly_xp": -1, "last_tx_at": 1, "_id": 1}},
            {"$limit": 30},
        ]
        agg_rows = list(db["xp_transactions"].aggregate(pipeline))
        user_ids = [int(r["_id"]) for r in agg_rows]
        users_map = {
            int(u["id"]): u for u in db["users"].find({"id": {"$in": user_ids}})
        }
        logs_by_uid: dict[int, list[dict[str, Any]]] = {}
        if user_ids:
            for log_row in db["daily_activity_log"].find(
                {"user_id": {"$in": user_ids}}, {"_id": 0}
            ):
                logs_by_uid.setdefault(int(log_row["user_id"]), []).append(log_row)

        rank_num = 0
        for row in agg_rows:
            uid = int(row["_id"])
            u = users_map.get(uid)
            if not u:
                continue
            rank_num += 1
            lvl = compute_level_info(int(u.get("xp", 0)))
            eff_streak = evaluate_streak_status(
                UserDoc.model_validate(u), logs_by_uid.get(uid, [])
            ).current_streak
            is_me = user is not None and uid == user.id
            if is_me:
                current_rank = rank_num
            entries.append(
                LeaderboardEntryOut(
                    rank=rank_num,
                    user_id=uid,
                    username=u["username"],
                    character_class=u.get("character_class") or "wanderer",
                    character_level=lvl["character_level"],
                    evolution_stage=lvl["evolution_stage"],
                    xp=int(row["weekly_xp"]),
                    streak=eff_streak,
                    avatar_color=u.get("avatar_color", "#FF9600"),
                    is_current_user=is_me,
                )
            )
        if user is not None and current_rank is None:
            my_week_rows = list(
                db["xp_transactions"].aggregate(
                    [
                        {"$match": {**weekly_match, "user_id": user.id}},
                        {
                            "$group": {
                                "_id": "$user_id",
                                "weekly_xp": {"$sum": "$amount"},
                                "last_tx_at": positive_last_tx_expr,
                            }
                        },
                    ]
                )
            )
            if my_week_rows and int(my_week_rows[0]["weekly_xp"]) > 0:
                my_wxp = int(my_week_rows[0]["weekly_xp"])
                my_last = my_week_rows[0]["last_tx_at"]
                ahead_rows = list(
                    db["xp_transactions"].aggregate(
                        [
                            {"$match": weekly_match},
                            {
                                "$group": {
                                    "_id": "$user_id",
                                    "weekly_xp": {"$sum": "$amount"},
                                    "last_tx_at": positive_last_tx_expr,
                                }
                            },
                            {"$match": {"weekly_xp": {"$gt": 0}}},
                            {
                                "$match": {
                                    "$or": [
                                        {"weekly_xp": {"$gt": my_wxp}},
                                        {"weekly_xp": my_wxp, "last_tx_at": {"$lt": my_last}},
                                        {
                                            "weekly_xp": my_wxp,
                                            "last_tx_at": my_last,
                                            "_id": {"$lt": user.id},
                                        },
                                    ]
                                }
                            },
                            {"$count": "ahead"},
                        ]
                    )
                )
                current_rank = (int(ahead_rows[0]["ahead"]) if ahead_rows else 0) + 1
    else:
        # Directly backed by compound index `idx_users_xp_leaderboard` (xp DESC, last_xp_at ASC, id ASC)
        top_users = list(
            db["users"]
            .find({})
            .sort([("xp", DESCENDING), ("last_xp_at", ASCENDING), ("id", ASCENDING)])
            .limit(30)
        )
        top_uids = [int(u["id"]) for u in top_users]
        logs_by_uid: dict[int, list[dict[str, Any]]] = {}
        if top_uids:
            for log_row in db["daily_activity_log"].find(
                {"user_id": {"$in": top_uids}}, {"_id": 0}
            ):
                logs_by_uid.setdefault(int(log_row["user_id"]), []).append(log_row)

        for idx, u in enumerate(top_users, start=1):
            uid = int(u["id"])
            xp_val = int(u.get("xp", 0))
            lvl = compute_level_info(xp_val)
            eff_streak = evaluate_streak_status(
                UserDoc.model_validate(u), logs_by_uid.get(uid, [])
            ).current_streak
            is_me = user is not None and uid == user.id
            if is_me:
                current_rank = idx
            entries.append(
                LeaderboardEntryOut(
                    rank=idx,
                    user_id=uid,
                    username=u["username"],
                    character_class=u.get("character_class") or "wanderer",
                    character_level=lvl["character_level"],
                    evolution_stage=lvl["evolution_stage"],
                    xp=xp_val,
                    streak=eff_streak,
                    avatar_color=u.get("avatar_color", "#FF9600"),
                    is_current_user=is_me,
                )
            )
        if user is not None and current_rank is None:
            current_rank = _all_time_rank_for_user(db, user)

    return LeaderboardOut(period=period, entries=entries, current_user_rank=current_rank)


# ---------------------------------------------------------------------------
# Competitive Events Endpoints
# ---------------------------------------------------------------------------


@app.get("/api/events", response_model=list[EventSummaryOut])
def list_events(
    user: UserDoc | None = Depends(get_optional_user),
    db: Database[dict[str, Any]] = Depends(get_db),
):
    events = [EventDoc.model_validate(d) for d in db["events"].find({}).sort("id", ASCENDING)]
    results: list[EventSummaryOut] = []

    for ev in events:
        user_best, user_rank = (
            _user_event_standing(db, ev.id, user.id) if user is not None else (None, None)
        )

        cosmetic_out = None
        if ev.reward_cosmetic_id and ev.reward_cosmetic_id in COSMETICS_CATALOG:
            meta = COSMETICS_CATALOG[ev.reward_cosmetic_id]
            unlocked = user is not None and ev.reward_cosmetic_id in user.unlocked_cosmetics
            equipped = user is not None and ev.reward_cosmetic_id in user.equipped_cosmetics
            cosmetic_out = CosmeticOut(**meta, unlocked=unlocked, equipped=equipped)

        results.append(
            EventSummaryOut(
                id=ev.id,
                slug=ev.slug,
                title=ev.title,
                category=ev.category,
                description=ev.description,
                difficulty=ev.difficulty,
                time_limit_seconds=ev.time_limit_seconds,
                question_count=ev.question_count or len(ev.questions) or 4,
                xp_reward=ev.xp_reward,
                reward_cosmetic=cosmetic_out,
                theme_color=ev.theme_color,
                status=ev.status,
                participant_count=db["event_entries"].count_documents({"event_id": ev.id}),
                user_best_score=user_best,
                user_rank=user_rank,
            )
        )
    return results


def _create_dynamic_event_session(
    db: Database[dict[str, Any]],
    ev: EventDoc,
    user: UserDoc | None,
) -> tuple[QuizSessionDoc, str]:
    """Generate fresh curriculum-grounded questions strictly from currently uploaded modules."""
    diff_map = {
        "beginner": "easy",
        "intermediate": "medium",
        "intermediate+": "medium",
        "advanced": "hard",
    }
    diff = diff_map.get(ev.difficulty.lower(), "auto")
    q_count = ev.question_count or 4
    points_each = max(20, int(round(100 / max(1, q_count))))

    curr_doc_active = get_active_curriculum_document(db)
    available_orders = [ch.order_index for ch in curr_doc_active.chapters] or [1]
    scoped_chapters = [o for o in (ev.target_chapters or []) if o in available_orders]
    if not scoped_chapters:
        scoped_chapters = available_orders

    questions, gen_source, curr_doc = generate_dynamic_questions(
        db,
        chapter_orders=scoped_chapters,
        count=q_count,
        difficulty=diff,
        preferred_types=ev.question_types or ["mcq", "output_prediction", "fill_blank"],
        allow_code_execution=True,
        user=user,
        scope=f"event:{ev.id}",
        xp_reward=25,
        points=points_each,
    )

    session_id = get_next_sequence(db, "quiz_sessions")
    session_doc = QuizSessionDoc(
        id=session_id,
        session_type="event",
        user_id=user.id if user else None,
        event_id=ev.id,
        difficulty=diff,
        curriculum_hash=curr_doc.content_hash,
        generation_source=gen_source,
        questions=questions,
        total_questions=len(questions),
    )
    db["quiz_sessions"].insert_one(session_doc.model_dump())
    return session_doc, gen_source


@app.get("/api/events/{event_id}", response_model=EventDetailOut)
def get_event_detail(
    event_id: int,
    user: UserDoc | None = Depends(get_optional_user),
    db: Database[dict[str, Any]] = Depends(get_db),
):
    """Read-only event briefing and leaderboard (does not burn Gemini quota or mutate DB)."""
    raw = db["events"].find_one({"id": event_id})
    if raw is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Event not found.")
    ev = EventDoc.model_validate(raw)
    rankings = _event_leaderboard(db, ev.id)
    user_best, user_rank = (
        _user_event_standing(db, ev.id, user.id) if user is not None else (None, None)
    )

    cosmetic_out = None
    if ev.reward_cosmetic_id and ev.reward_cosmetic_id in COSMETICS_CATALOG:
        meta = COSMETICS_CATALOG[ev.reward_cosmetic_id]
        unlocked = user is not None and ev.reward_cosmetic_id in user.unlocked_cosmetics
        equipped = user is not None and ev.reward_cosmetic_id in user.equipped_cosmetics
        cosmetic_out = CosmeticOut(**meta, unlocked=unlocked, equipped=equipped)

    return EventDetailOut(
        id=ev.id,
        slug=ev.slug,
        title=ev.title,
        category=ev.category,
        description=ev.description,
        difficulty=ev.difficulty,
        time_limit_seconds=ev.time_limit_seconds,
        question_count=ev.question_count or len(ev.questions) or 4,
        xp_reward=ev.xp_reward,
        reward_cosmetic=cosmetic_out,
        theme_color=ev.theme_color,
        status=ev.status,
        participant_count=db["event_entries"].count_documents({"event_id": ev.id}),
        user_best_score=user_best,
        user_rank=user_rank,
        session_id=None,
        generation_source="curriculum_engine",
        questions=[],
        leaderboard=rankings,
    )


@app.post("/api/events/{event_id}/start", response_model=EventDetailOut)
def start_event_session(
    event_id: int,
    request: Request,
    current_user: UserDoc = Depends(get_current_user),
    db: Database[dict[str, Any]] = Depends(get_db),
):
    """Start a timed arena event run, generating a fresh curriculum-grounded session."""
    _enforce_rate_limit(request, "event_start", max_requests=25, window_seconds=60)
    raw = db["events"].find_one({"id": event_id})
    if raw is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Event not found.")
    ev = EventDoc.model_validate(raw)
    rankings = _event_leaderboard(db, ev.id)
    session_doc, gen_source = _create_dynamic_event_session(db, ev, current_user)
    user_best, user_rank = _user_event_standing(db, ev.id, current_user.id)

    cosmetic_out = None
    if ev.reward_cosmetic_id and ev.reward_cosmetic_id in COSMETICS_CATALOG:
        meta = COSMETICS_CATALOG[ev.reward_cosmetic_id]
        unlocked = ev.reward_cosmetic_id in current_user.unlocked_cosmetics
        equipped = ev.reward_cosmetic_id in current_user.equipped_cosmetics
        cosmetic_out = CosmeticOut(**meta, unlocked=unlocked, equipped=equipped)

    return EventDetailOut(
        id=ev.id,
        slug=ev.slug,
        title=ev.title,
        category=ev.category,
        description=ev.description,
        difficulty=ev.difficulty,
        time_limit_seconds=ev.time_limit_seconds,
        question_count=len(session_doc.questions),
        xp_reward=ev.xp_reward,
        reward_cosmetic=cosmetic_out,
        theme_color=ev.theme_color,
        status=ev.status,
        participant_count=db["event_entries"].count_documents({"event_id": ev.id}),
        user_best_score=user_best,
        user_rank=user_rank,
        session_id=session_doc.id,
        generation_source=gen_source,
        questions=[
            EventQuestionOut(
                id=q.id,
                question_type=q.question_type,
                difficulty=q.difficulty,
                topic=q.topic,
                prompt=q.prompt,
                code_snippet=q.code_snippet,
                starter_code=q.starter_code,
                choices=list(q.choices),
                hint=q.hint,
                points=q.points,
            )
            for q in session_doc.questions
        ],
        leaderboard=rankings,
    )


@app.post("/api/events/{event_id}/submit", response_model=EventSubmitResponse)
def submit_event_entry(
    event_id: int,
    payload: EventSubmitRequest,
    request: Request,
    current_user: UserDoc = Depends(get_current_user),
    db: Database[dict[str, Any]] = Depends(get_db),
):
    _enforce_rate_limit(request, "event_submit", max_requests=30, window_seconds=60)
    idem_key = _extract_idempotency_key(request)
    req_hash = compute_request_hash(
        {"event_id": event_id, **payload.model_dump(mode="json")}
    )
    if idem_key:
        try:
            cached = load_idempotency_response(
                db,
                user_id=current_user.id,
                endpoint=f"event_submit:{event_id}",
                key=idem_key,
                request_hash=req_hash,
            )
        except IdempotencyConflictError as exc:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
        if cached is not None:
            return EventSubmitResponse.model_validate(cached)

    raw = db["events"].find_one({"id": event_id})
    if raw is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Event not found.")
    ev = EventDoc.model_validate(raw)

    session: QuizSessionDoc | None = None
    if payload.session_id is not None:
        raw_sess = db["quiz_sessions"].find_one(
            {"id": payload.session_id, "session_type": "event", "event_id": ev.id}
        )
        if raw_sess is not None:
            session = QuizSessionDoc.model_validate(raw_sess)
    else:
        raw_sess = db["quiz_sessions"].find_one(
            {
                "session_type": "event",
                "event_id": ev.id,
                "user_id": current_user.id,
                "submitted_at": None,
            },
            sort=[("started_at", DESCENDING)],
        )
        if raw_sess is not None:
            session = QuizSessionDoc.model_validate(raw_sess)

    if session is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Active event session not found. Start the timed event challenge first.",
        )

    # Prevent cross-user or guest session hijacking
    if session.user_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have access to submit this event session.",
        )
    if session.submitted_at is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This event session has already been submitted. Start a fresh run!",
        )

    now = datetime.now(timezone.utc)
    started = ensure_utc(session.started_at)
    server_elapsed = max(1, int(round((now - started).total_seconds())))
    timed_out = server_elapsed > ev.time_limit_seconds + 20

    # Grade event questions outside transaction so sandbox runs never hold DB locks
    correct_count = 0
    score = 0
    event_q_results: list[dict[str, Any]] = []
    if not timed_out:
        for q in session.questions:
            if q.id not in payload.answers or payload.answers[q.id] is None:
                continue
            sel_idx, txt_ans, code_ans = _extract_flexible_answer(
                payload.answers[q.id], q.question_type, has_choices=bool(q.choices)
            )
            graded = grade_dynamic_question(
                q,
                selected_choice_index=sel_idx,
                text_answer=txt_ans,
                code=code_ans,
            )
            is_ok = bool(graded["correct"])
            event_q_results.append(
                {
                    "question_type": q.question_type,
                    "question_hash": ensure_question_hash(q, scope_prefix=f"event:{ev.id}"),
                    "correct": is_ok,
                }
            )
            if is_ok:
                correct_count += 1
                score += q.points

    total_questions = len(session.questions)
    accuracy = correct_count / max(1, total_questions)
    clamped_time = min(ev.time_limit_seconds, max(server_elapsed, payload.time_taken_seconds))
    tx_id_holder: list[int] = []
    quest_tx_id_holders: dict[str, list[int]] = {}

    def _event_submit_tx(sess: ClientSession) -> EventSubmitResponse:
        if idem_key:
            cached_in_tx = load_idempotency_response(
                db,
                user_id=current_user.id,
                endpoint=f"event_submit:{event_id}",
                key=idem_key,
                request_hash=req_hash,
                session=sess,
            )
            if cached_in_tx is not None:
                return EventSubmitResponse.model_validate(cached_in_tx)

        claim = db["quiz_sessions"].update_one(
            {"id": session.id, "submitted_at": None},
            {
                "$set": {
                    "submitted_at": now,
                    "score": score,
                    "correct_count": correct_count,
                    "passed": (not timed_out) and correct_count >= max(1, total_questions // 2),
                }
            },
            session=sess,
        )
        if claim.matched_count == 0:
            raise PermissionError("ALREADY_SUBMITTED")

        xp_awarded = 0
        xp_cap_notice: str | None = None
        xp_tx_id: int | None = None
        reward_status = "failed_attempt"
        unlocked_cosmetic: CosmeticOut | None = None
        new_achievements: list[AchievementOut] = []

        # Only award event XP when within time limit AND at least 1 question answered correctly.
        # Timed-out or 0-correct runs earn 0 XP and do NOT burn `event_complete:{uid}:{ev.id}`.
        if not timed_out and correct_count > 0:
            raw_event_xp = max(25, int(round(ev.xp_reward * max(0.3, accuracy))))
            grant = grant_xp_in_session(
                db,
                sess,
                user_id=current_user.id,
                raw_amount=raw_event_xp,
                source="event",
                reference_id=f"event:{ev.id}",
                idempotency_key=f"event_complete:{current_user.id}:{ev.id}",
                description=f"Competed in {ev.title} ({correct_count}/{total_questions})",
                counts_for_weekly=True,
                apply_daily_cap=True,
                created_at=now,
                metadata={
                    "event_id": ev.id,
                    "session_id": session.id,
                    "score": score,
                    "correct_count": correct_count,
                    "total_questions": total_questions,
                },
                tx_id_holder=tx_id_holder,
            )
            xp_awarded = grant.xp_awarded
            xp_cap_notice = grant.xp_cap_notice
            xp_tx_id = grant.transaction_id
            new_achievements.extend(grant.new_achievements)
            reward_status = (
                "repeat_practice"
                if grant.already_granted
                else ("diminished" if grant.diminished else "first_completion")
            )

        existing_entry = db["event_entries"].find_one(
            {"event_id": ev.id, "user_id": current_user.id},
            session=sess,
        )
        if existing_entry is None:
            entry_doc = EventEntryDoc(
                event_id=ev.id,
                user_id=current_user.id,
                score=score,
                correct_count=correct_count,
                total_questions=total_questions,
                time_taken_seconds=clamped_time,
                xp_awarded=xp_awarded,
                reward_cosmetic_id=(
                    ev.reward_cosmetic_id if (not timed_out and accuracy >= 0.5) else None
                ),
                submitted_at=now,
            )
            db["event_entries"].insert_one(entry_doc.model_dump(), session=sess)
        elif not timed_out:
            # Update high score or faster tiebreaker cleanly, plus preserve awarded XP
            should_improve = score > int(existing_entry.get("score", 0)) or (
                score == int(existing_entry.get("score", 0))
                and clamped_time < int(existing_entry.get("time_taken_seconds", 999999))
            )
            update_fields: dict[str, Any] = {}
            if should_improve:
                update_fields.update(
                    {
                        "score": score,
                        "correct_count": correct_count,
                        "total_questions": total_questions,
                        "time_taken_seconds": clamped_time,
                        "submitted_at": now,
                    }
                )
            if accuracy >= 0.5 and ev.reward_cosmetic_id:
                update_fields["reward_cosmetic_id"] = ev.reward_cosmetic_id
            if xp_awarded > 0 and int(existing_entry.get("xp_awarded", 0)) == 0:
                update_fields["xp_awarded"] = xp_awarded
            if update_fields:
                db["event_entries"].update_one(
                    {"event_id": ev.id, "user_id": current_user.id},
                    {"$set": update_fields},
                    session=sess,
                )

        db["quiz_sessions"].update_one(
            {"id": session.id},
            {
                "$set": {
                    "xp_awarded": xp_awarded,
                    "xp_transaction_id": xp_tx_id,
                    "xp_cap_notice": xp_cap_notice or "",
                    "reward_status": reward_status,
                }
            },
            session=sess,
        )

        # Grant cosmetic reward if participant scored at least 50% within time limit
        if not timed_out and accuracy >= 0.5 and ev.reward_cosmetic_id:
            unlocked_cosmetic = _grant_cosmetic_in_session(
                db, sess, current_user.id, ev.reward_cosmetic_id
            )

        ach_c = grant_achievement_in_session(db, sess, current_user.id, "arena_challenger")
        if ach_c:
            new_achievements = _merge_achievements(new_achievements, [ach_c])
        if not timed_out and accuracy >= 0.8:
            ach_champ = grant_achievement_in_session(db, sess, current_user.id, "arena_champion")
            if ach_champ:
                new_achievements = _merge_achievements(new_achievements, [ach_champ])

        streak_update_out: StreakUpdateOut | None = None
        quests_updated_out: list[QuestProgressDeltaOut] = []
        quest_xp_awarded = 0

        if not timed_out and correct_count > 0:
            if is_qualifying_activity(
                "event",
                passed=True,
                total_questions=total_questions,
                correct_count=correct_count,
                timed_out=False,
            ):
                s_out = record_qualifying_activity_in_session(
                    db,
                    sess,
                    user_id=current_user.id,
                    activity_type="event",
                    activity_ref=f"event:{ev.id}:{session.id}",
                    now_utc=now,
                )
                streak_update_out = _serialize_streak_update(s_out)
                new_achievements = _merge_achievements(new_achievements, s_out.new_achievements)

            q_out = record_quest_progress_in_session(
                db,
                sess,
                user_id=current_user.id,
                event=QuestActivityEvent(
                    activity_type="event",
                    activity_ref=f"event:{ev.id}:{session.id}",
                    passed=(accuracy >= 0.5),
                    total_questions=total_questions,
                    correct_count=correct_count,
                    timed_out=False,
                    question_results=tuple(event_q_results),
                    xp_earned=xp_awarded,
                    xp_source="event" if xp_awarded > 0 else "",
                    xp_transaction_id=xp_tx_id,
                ),
                now_utc=now,
                tx_id_holders=quest_tx_id_holders,
            )
            quests_updated_out = _serialize_quest_deltas(q_out.deltas)
            quest_xp_awarded = q_out.total_quest_xp_awarded
            new_achievements = _merge_achievements(new_achievements, q_out.new_achievements)

        rankings = _event_leaderboard(db, ev.id, session=sess)
        _, exact_rank = _user_event_standing(db, ev.id, current_user.id, session=sess)
        my_rank = exact_rank or max(1, len(rankings))

        refreshed = db["users"].find_one({"id": current_user.id}, session=sess)
        updated_user = UserDoc.model_validate(refreshed)

        if timed_out:
            feedback = "Time expired before your submission arrived! Start a fresh arena run to set a timed score."
        elif accuracy >= 0.8:
            feedback = f"Legendary run! {correct_count}/{total_questions} solved in {clamped_time}s — you claimed Rank #{my_rank}!"
        elif accuracy >= 0.5:
            feedback = f"Great battle! {correct_count}/{total_questions} solved — you unlocked the event reward!"
        else:
            feedback = f"Valiant effort ({correct_count}/{total_questions})! Sharpen your skills in the Quest Map and challenge again for the cosmetic reward."

        response = EventSubmitResponse(
            event_id=ev.id,
            score=score,
            correct_count=correct_count,
            total_questions=total_questions,
            time_taken_seconds=clamped_time,
            timed_out=timed_out,
            xp_awarded=xp_awarded,
            xp_cap_notice=xp_cap_notice,
            unlocked_cosmetic=unlocked_cosmetic,
            rank=my_rank,
            mascot_feedback=feedback,
            user=_build_user_out(db, updated_user, session=sess, now_utc=now),
            leaderboard=rankings,
            new_achievements=new_achievements,
            streak_update=streak_update_out,
            quests_updated=quests_updated_out,
            quest_xp_awarded=quest_xp_awarded,
        )
        if idem_key:
            save_idempotency_response_in_session(
                db,
                sess,
                user_id=current_user.id,
                endpoint=f"event_submit:{event_id}",
                key=idem_key,
                request_hash=req_hash,
                response_body=response.model_dump(mode="json"),
            )
        return response

    try:
        return execute_submit_transaction(
            db,
            _event_submit_tx,
            user_id=current_user.id,
            endpoint=f"event_submit:{event_id}",
            idempotency_key=idem_key,
            request_hash=req_hash,
            response_validator=EventSubmitResponse.model_validate,
            tx_id_holder=tx_id_holder,
            quest_tx_id_holders=quest_tx_id_holders,
        )
    except IdempotencyConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This event session has already been submitted. Start a fresh run!",
        ) from exc


# ---------------------------------------------------------------------------
# Community Guild Endpoints
# ---------------------------------------------------------------------------


@app.get("/api/community", response_model=list[CommunityPostOut])
def list_community_posts(
    tag: str | None = Query(default=None),
    user: UserDoc | None = Depends(get_optional_user),
    db: Database[dict[str, Any]] = Depends(get_db),
):
    query: dict[str, Any] = {}
    if tag and tag != "All":
        query["tag"] = tag
    docs = db["community_posts"].find(query).sort("created_at", DESCENDING).limit(40)
    uid = user.id if user else -1

    return [
        CommunityPostOut(
            id=int(d["id"]),
            user_id=int(d["user_id"]),
            username=d["username"],
            character_class=d.get("character_class") or "wanderer",
            title=d["title"],
            body=d["body"],
            tag=d.get("tag", "Tips"),
            likes=len(d.get("liked_by", [])),
            liked_by_me=uid in d.get("liked_by", []),
            created_at=d["created_at"],
        )
        for d in docs
    ]


@app.post("/api/community", response_model=CommunityPostOut, status_code=status.HTTP_201_CREATED)
def create_community_post(
    payload: CommunityPostCreate,
    current_user: UserDoc = Depends(get_current_user),
    db: Database[dict[str, Any]] = Depends(get_db),
):
    post = CommunityPostDoc(
        id=get_next_sequence(db, "community_posts"),
        user_id=current_user.id,
        username=current_user.username,
        character_class=current_user.character_class or "wanderer",
        title=payload.title.strip(),
        body=payload.body.strip(),
        tag=payload.tag,
        liked_by=[current_user.id],
    )
    db["community_posts"].insert_one(post.model_dump())
    _grant_achievement(db, current_user.id, "community_voice")

    return CommunityPostOut(
        id=post.id,
        user_id=post.user_id,
        username=post.username,
        character_class=post.character_class,
        title=post.title,
        body=post.body,
        tag=post.tag,
        likes=1,
        liked_by_me=True,
        created_at=post.created_at,
    )


@app.post("/api/community/{post_id}/like", response_model=CommunityPostOut)
def toggle_like_community_post(
    post_id: int,
    current_user: UserDoc = Depends(get_current_user),
    db: Database[dict[str, Any]] = Depends(get_db),
):
    # Atomic toggle avoids lost updates under concurrent likes
    updated = db["community_posts"].find_one_and_update(
        {"id": post_id, "liked_by": current_user.id},
        {"$pull": {"liked_by": current_user.id}},
        return_document=ReturnDocument.AFTER,
    )
    if updated is None:
        updated = db["community_posts"].find_one_and_update(
            {"id": post_id},
            {"$addToSet": {"liked_by": current_user.id}},
            return_document=ReturnDocument.AFTER,
        )
    if updated is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Post not found.")

    liked_by: list[int] = list(updated.get("liked_by", []))
    return CommunityPostOut(
        id=int(updated["id"]),
        user_id=int(updated["user_id"]),
        username=updated["username"],
        character_class=updated.get("character_class") or "wanderer",
        title=updated["title"],
        body=updated["body"],
        tag=updated.get("tag", "Tips"),
        likes=len(liked_by),
        liked_by_me=current_user.id in liked_by,
        created_at=updated["created_at"],
    )
