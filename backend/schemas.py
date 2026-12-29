from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator


class AchievementOut(BaseModel):
    id: str
    title: str
    description: str
    icon: str
    unlocked: bool = True
    unlocked_at: datetime | None = None


class CosmeticOut(BaseModel):
    id: str
    name: str
    slot: str
    rarity: str
    color: str
    description: str
    source: str
    unlocked: bool = False
    equipped: bool = False


class UserRegister(BaseModel):
    email: EmailStr
    username: str = Field(min_length=2, max_length=32, pattern=r"^[a-zA-Z0-9_.-]+$")
    password: str = Field(min_length=6, max_length=72)

    @field_validator("password")
    @classmethod
    def _validate_password_bytes(cls, v: str) -> str:
        if len(v.encode("utf-8")) > 72:
            raise ValueError("Password must be 72 bytes or fewer.")
        return v


class UserLogin(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=72)

    @field_validator("password")
    @classmethod
    def _validate_login_password_bytes(cls, v: str) -> str:
        if len(v.encode("utf-8")) > 72:
            raise ValueError("Password must be 72 bytes or fewer.")
        return v


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    email: str
    username: str
    xp: int
    streak: int
    longest_streak: int = 0
    streak_status: str = "not_started"
    streak_freezes: int = 1
    max_streak_freezes: int = 2
    auto_freeze_enabled: bool = True
    timezone: str = "UTC"
    timezone_manually_set: bool = False
    qualified_today: bool = False
    avatar_color: str
    character_class: str | None = None
    skill_self_rating: str | None = None
    assessed_level: int = 1
    assessment_completed: bool = False
    character_level: int = 1
    evolution_stage: int = 1
    mascot_stage: int = 1
    current_level_xp: int = 0
    next_level_xp: int = 100
    level_progress_pct: int = 0
    unlocked_modules: list[int] = []
    completed_lesson_ids: list[int] = []
    unlocked_cosmetics: list[str] = []
    equipped_cosmetics: list[str] = []
    achievements: list[str] = []
    is_admin: bool = False


# ---------------------------------------------------------------------------
# Phase 2D: Daily Streak & Daily Quest Schemas
# ---------------------------------------------------------------------------


class RecentDayStatusOut(BaseModel):
    date: str
    weekday: str
    state: str  # completed | frozen | freeze_pending | today_pending | missed


class StreakSummaryOut(BaseModel):
    current_streak: int
    longest_streak: int
    status: str  # completed_today | active_pending_today | freeze_protected | expired | not_started
    at_risk: bool
    qualified_today: bool
    last_qualifying_date: str | None = None
    timezone: str = "UTC"
    timezone_manually_set: bool = False
    timezone_can_change_at: datetime | None = None
    streak_freezes: int = 1
    max_streak_freezes: int = 2
    auto_freeze_enabled: bool = True
    freezes_needed_to_save: int = 0
    pending_freeze_date: str | None = None
    pending_freeze_timezone: str | None = None
    next_freeze_refill_at_streak: int = 7
    recent_days: list[RecentDayStatusOut] = []


class StreakUpdateOut(BaseModel):
    qualified_today: bool
    current_streak: int
    longest_streak: int
    previous_streak: int
    streak_incremented: bool
    streak_reset: bool
    freeze_used: bool
    freeze_protected_date: str | None = None
    freeze_protected_timezone: str | None = None
    freeze_refilled: bool
    streak_freezes: int
    max_streak_freezes: int


class TimezonePreferencesRequest(BaseModel):
    timezone: str | None = None
    auto_detected: bool = False
    auto_freeze_enabled: bool | None = None


class TimezonePreferencesResponse(BaseModel):
    streak_summary: StreakSummaryOut
    user: UserOut


class DailyQuestOut(BaseModel):
    quest_id: str
    local_date: str
    timezone: str
    slot: int
    template_id: str
    category: str
    difficulty: str
    title: str
    description: str
    target: int
    progress: int
    xp_reward: int
    xp_awarded: int = 0
    xp_cap_notice: str = ""
    status: str  # active | completed | expired
    assigned_at: datetime
    completed_at: datetime | None = None
    expires_at: datetime
    xp_transaction_id: int | None = None


class DailyQuestsOut(BaseModel):
    local_date: str
    timezone: str
    resets_at: datetime
    seconds_until_reset: int
    completed_count: int
    total_count: int
    total_raw_xp_possible: int
    total_xp_awarded: int
    quests: list[DailyQuestOut] = []
    recent_expired: list[DailyQuestOut] = []


class QuestProgressDeltaOut(BaseModel):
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


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserOut


class CharacterStageOut(BaseModel):
    stage: int
    name: str
    min_xp: int
    aura: str
    power_bonus: str


class CharacterClassOut(BaseModel):
    id: str
    name: str
    title: str
    is_common: bool
    personality: str
    description: str
    theme_color: str
    accent_color: str
    trait: str
    stages: list[CharacterStageOut]


class CharacterSelectRequest(BaseModel):
    character_class: str


class CosmeticEquipRequest(BaseModel):
    cosmetic_id: str
    equip: bool = True


class LessonOut(BaseModel):
    id: int
    module_id: int
    order_index: int
    title: str
    lesson_type: str
    is_milestone: bool = False
    topic: str = ""
    difficulty: str = "easy"
    preferred_question_types: list[str] = []
    is_dynamic: bool = True
    concept_intro: str
    mascot_tip: str
    prompt: str
    starter_code: str
    choices: list[str] = []
    xp_reward: int
    is_completed: bool = False


class ModuleOut(BaseModel):
    id: int
    order_index: int
    title: str
    slug: str
    subtitle: str
    description: str
    difficulty: str
    xp_reward: int
    badge_title: str
    theme_color: str
    topics: list[str] = []
    is_locked: bool
    unlock_requirement: str = ""
    lessons: list[LessonOut] = []


class CurriculumOut(BaseModel):
    modules: list[ModuleOut]
    total_xp_available: int


class CurriculumChapterSummaryOut(BaseModel):
    order_index: int
    slug: str
    title: str
    subtitle: str
    difficulty: str
    topics: list[str] = []
    code_example_count: int = 0
    page_start: int = 1
    page_end: int = 1


class CurriculumSourceOut(BaseModel):
    source_filename: str
    source_type: str
    content_hash: str
    page_count: int
    raw_text_length: int
    uploaded_at: datetime
    gemini_enabled: bool
    pdf_exists_on_disk: bool
    configured_pdf_path: str
    chapters: list[CurriculumChapterSummaryOut] = []


class StudySectionOut(BaseModel):
    number: int
    title: str
    body: str
    bullets: list[str] = []
    code_examples: list[str] = []


class KeyTermOut(BaseModel):
    term: str
    definition: str


class ModuleStudyMaterialOut(BaseModel):
    module_id: int
    order_index: int
    title: str
    subtitle: str
    difficulty: str
    description: str
    source_filename: str
    pdf_available: bool = False
    pdf_filename: str = ""
    learning_objectives: list[str] = []
    sections: list[StudySectionOut] = []
    key_terms: list[KeyTermOut] = []


# ---------------------------------------------------------------------------
# Dynamic Quiz Session Schemas (All 5 Question Types)
# ---------------------------------------------------------------------------


class DynamicQuestionOut(BaseModel):
    """Sanitized dynamic question sent to frontend—never exposes answers."""

    id: str
    question_type: str  # mcq | fill_blank | output_prediction | debugging | code
    difficulty: str  # easy | medium | hard
    topic: str
    module_id: int
    lesson_id: int | None = None
    title: str = ""
    concept_intro: str = ""
    prompt: str
    code_snippet: str = ""
    starter_code: str = ""
    choices: list[str] = []
    hint: str = ""
    points: int = 20
    xp_reward: int = 25
    source: str = "curriculum_engine"


class DynamicQuizStartRequest(BaseModel):
    module_id: int
    lesson_id: int | None = None
    difficulty: str = Field(default="auto", pattern=r"^(auto|easy|medium|hard)$")
    count: int = Field(default=5, ge=1, le=10)
    question_types: list[str] | None = None


class DynamicQuizStartResponse(BaseModel):
    session_id: int
    module_id: int
    lesson_id: int | None = None
    module_title: str
    difficulty: str
    generation_source: str
    curriculum_source: str
    questions: list[DynamicQuestionOut]


class DynamicAnswerIn(BaseModel):
    question_id: str
    selected_choice_index: int | None = None
    text_answer: str | None = None
    code: str | None = None


class DynamicQuizSubmitRequest(BaseModel):
    session_id: int
    answers: list[DynamicAnswerIn] = Field(default_factory=list)


class DynamicQuestionGradeOut(BaseModel):
    question_id: str
    correct: bool
    feedback: str
    explanation: str = ""
    stdout: str = ""
    error: str | None = None


class DynamicQuizSubmitResponse(BaseModel):
    session_id: int
    module_id: int
    lesson_id: int | None = None
    correct_count: int
    total_questions: int
    accuracy_pct: int
    passed: bool
    xp_earned: int
    raw_xp: int | None = None
    total_xp: int | None = None
    already_completed: bool = False
    reward_kind: str = ""
    xp_cap_notice: str | None = None
    mascot_feedback: str
    results: list[DynamicQuestionGradeOut] = []
    leveled_up: bool = False
    new_level: int | None = None
    evolved: bool = False
    evolution_stage: int | None = None
    mascot_stage: int | None = None
    unlocked_next_module: int | None = None
    new_achievements: list[AchievementOut] = []
    streak_update: StreakUpdateOut | None = None
    quests_updated: list[QuestProgressDeltaOut] = []
    quest_xp_awarded: int = 0
    user: UserOut | None = None


class LessonSubmitRequest(BaseModel):
    module_id: int
    lesson_id: int
    session_id: int | None = None
    question_id: str | None = None
    code: str | None = None
    selected_choice_index: int | None = None
    text_answer: str | None = None


class LessonSubmitResponse(BaseModel):
    correct: bool
    xp_earned: int
    raw_xp: int | None = None
    total_xp: int | None = None
    already_completed: bool = False
    reward_kind: str = ""
    xp_cap_notice: str | None = None
    mascot_feedback: str
    explanation: str = ""
    stdout: str = ""
    error: str | None = None
    leveled_up: bool = False
    new_level: int | None = None
    evolved: bool = False
    evolution_stage: int | None = None
    mascot_stage: int | None = None
    unlocked_next_module: int | None = None
    new_achievements: list[AchievementOut] = []
    streak_update: StreakUpdateOut | None = None
    quests_updated: list[QuestProgressDeltaOut] = []
    quest_xp_awarded: int = 0
    user: UserOut | None = None


class CodeRunRequest(BaseModel):
    code: str = Field(max_length=4000)


class CodeRunResponse(BaseModel):
    success: bool
    stdout: str
    error: str | None = None


# ---------------------------------------------------------------------------
# Skill Assessment Schemas
# ---------------------------------------------------------------------------


class AssessmentStartRequest(BaseModel):
    self_rating: str = Field(pattern=r"^(new|skilled|master)$")


class AssessmentQuestionOut(BaseModel):
    id: str
    question_type: str = "mcq"
    difficulty: str
    topic: str
    prompt: str
    code_snippet: str = ""
    starter_code: str = ""
    choices: list[str] = []
    hint: str = ""


class AssessmentStartResponse(BaseModel):
    assessment_id: int
    self_rating: str
    time_limit_seconds: int
    min_answers_required: int
    generation_source: str = "curriculum_engine"
    questions: list[AssessmentQuestionOut]


class AssessmentSubmitRequest(BaseModel):
    assessment_id: int
    answers: dict[str, Any] = Field(default_factory=dict)


class AssessmentSubmitResponse(BaseModel):
    assessment_id: int
    passed: bool
    timed_out: bool = False
    score: int
    total_questions: int
    answered_count: int
    accuracy_pct: int
    self_rating: str
    recommended_level: int
    proficiency_label: str
    xp_awarded: int
    xp_cap_notice: str | None = None
    mascot_message: str
    user: UserOut
    new_achievements: list[AchievementOut] = []
    streak_update: StreakUpdateOut | None = None
    quests_updated: list[QuestProgressDeltaOut] = []
    quest_xp_awarded: int = 0


# ---------------------------------------------------------------------------
# Dashboard, Evolution & Mascot Schemas
# ---------------------------------------------------------------------------


class MascotStageOut(BaseModel):
    stage: int
    name: str
    min_xp: int
    power_pct: int
    restored_ability: str
    story: str
    greeting: str


class XPTransactionOut(BaseModel):
    id: int
    amount: int
    raw_amount: int | None = None
    multiplier: float = 1.0
    source: str
    counts_for_weekly: bool = True
    idempotency_key: str = ""
    description: str
    created_at: datetime


class XPLedgerSummaryOut(BaseModel):
    cached_xp: int
    ledger_sum: int
    is_consistent: bool
    daily_weekly_xp_today: int
    daily_soft_cap: int
    current_daily_multiplier: float
    rewarded_chapter_quizzes_today: int
    chapter_quiz_full_limit: int
    chapter_quiz_half_limit: int
    transactions: list[XPTransactionOut] = []


class DashboardOut(BaseModel):
    user: UserOut
    character_info: CharacterClassOut
    mascot_current: MascotStageOut
    total_lessons: int
    completed_lessons_count: int
    overall_progress_pct: int
    next_lesson: LessonOut | None = None
    recent_xp: list[XPTransactionOut] = []
    achievements: list[AchievementOut] = []
    rank_all_time: int | None = None
    streak_summary: StreakSummaryOut | None = None
    daily_quests: DailyQuestsOut | None = None


class ProgressionOut(BaseModel):
    user: UserOut
    character_info: CharacterClassOut
    current_evolution_stage: int
    next_evolution_xp: int | None
    evolution_progress_pct: int
    mascot_current: MascotStageOut
    mascot_stages: list[MascotStageOut]
    cosmetics: list[CosmeticOut]
    achievements: list[AchievementOut]
    recent_xp: list[XPTransactionOut]


# ---------------------------------------------------------------------------
# Leaderboard Schemas
# ---------------------------------------------------------------------------


class LeaderboardEntryOut(BaseModel):
    rank: int
    user_id: int
    username: str
    character_class: str
    character_level: int
    evolution_stage: int
    xp: int
    streak: int
    avatar_color: str
    is_current_user: bool = False


class LeaderboardOut(BaseModel):
    period: str  # all_time | weekly
    entries: list[LeaderboardEntryOut]
    current_user_rank: int | None = None


# ---------------------------------------------------------------------------
# Events & Competitions Schemas
# ---------------------------------------------------------------------------


class EventQuestionOut(BaseModel):
    id: str
    question_type: str = "mcq"
    difficulty: str = "medium"
    topic: str = ""
    prompt: str
    code_snippet: str = ""
    starter_code: str = ""
    choices: list[str] = []
    hint: str = ""
    points: int = 20


class EventRankingOut(BaseModel):
    rank: int
    user_id: int
    username: str
    character_class: str
    score: int
    correct_count: int
    total_questions: int
    time_taken_seconds: int


class EventSummaryOut(BaseModel):
    id: int
    slug: str
    title: str
    category: str
    description: str
    difficulty: str
    time_limit_seconds: int
    question_count: int
    xp_reward: int
    reward_cosmetic: CosmeticOut | None = None
    theme_color: str
    status: str
    participant_count: int = 0
    user_best_score: int | None = None
    user_rank: int | None = None


class EventDetailOut(EventSummaryOut):
    session_id: int | None = None
    generation_source: str = "curriculum_engine"
    questions: list[EventQuestionOut] = []
    leaderboard: list[EventRankingOut]


class EventSubmitRequest(BaseModel):
    session_id: int | None = None
    answers: dict[str, Any] = Field(default_factory=dict)
    time_taken_seconds: int = Field(ge=1, le=3600)


class EventSubmitResponse(BaseModel):
    event_id: int
    score: int
    correct_count: int
    total_questions: int
    time_taken_seconds: int
    timed_out: bool = False
    xp_awarded: int
    xp_cap_notice: str | None = None
    unlocked_cosmetic: CosmeticOut | None = None
    rank: int
    mascot_feedback: str
    user: UserOut
    leaderboard: list[EventRankingOut]
    new_achievements: list[AchievementOut] = []
    streak_update: StreakUpdateOut | None = None
    quests_updated: list[QuestProgressDeltaOut] = []
    quest_xp_awarded: int = 0


# ---------------------------------------------------------------------------
# Community Schemas
# ---------------------------------------------------------------------------


class CommunityPostCreate(BaseModel):
    title: str = Field(min_length=3, max_length=120)
    body: str = Field(min_length=6, max_length=1200)
    tag: str = Field(default="Tips", pattern=r"^(Tips|Showcase|Question|Strategy)$")


class CommunityPostOut(BaseModel):
    id: int
    user_id: int
    username: str
    character_class: str
    title: str
    body: str
    tag: str
    likes: int
    liked_by_me: bool = False
    created_at: datetime
