from datetime import datetime, timezone
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator


class UserDoc(BaseModel):
    """Registered Pyrex learner account stored in the `users` collection."""

    model_config = ConfigDict(extra="ignore")

    id: int
    email: str
    username: str
    username_lower: str = ""
    hashed_password: str
    xp: int = 0
    xp_version: int = 0
    last_xp_at: datetime | None = None
    streak: int = 0
    longest_streak: int = 0
    last_qualifying_date: str | None = None  # YYYY-MM-DD in user's IANA timezone
    timezone: str = "UTC"
    timezone_updated_at: datetime | None = None
    timezone_manually_set: bool = False
    streak_freezes: int = 1
    max_streak_freezes: int = 2
    auto_freeze_enabled: bool = True
    last_freeze_used_date: str | None = None  # YYYY-MM-DD in user's IANA timezone
    last_freeze_refill_streak: int = 0
    avatar_color: str = "#FF9600"
    character_class: str | None = None  # mage | swordmaster | beast_tamer | healer | wanderer
    skill_self_rating: str | None = None  # new | skilled | master
    assessed_level: int = 1
    assessment_completed: bool = False
    assessment_score: int | None = None
    unlocked_cosmetics: list[str] = Field(default_factory=list)
    equipped_cosmetics: list[str] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    @model_validator(mode="after")
    def _populate_username_lower(self) -> "UserDoc":
        if not self.username_lower and self.username:
            self.username_lower = self.username.strip().lower()
        return self


class StudySectionDoc(BaseModel):
    """Structured reading section parsed from a module PDF for learners to study before quizzing."""

    model_config = ConfigDict(extra="ignore")

    number: int
    title: str
    body: str
    bullets: list[str] = Field(default_factory=list)
    code_examples: list[str] = Field(default_factory=list)


class CurriculumChapterDoc(BaseModel):
    """Parsed chapter/topic section extracted from the active study material PDF."""

    model_config = ConfigDict(extra="ignore")

    order_index: int
    slug: str
    title: str
    subtitle: str = ""
    description: str = ""
    difficulty: str = "Beginner"
    badge_title: str = "Chapter Star"
    theme_color: str = "#FF9600"
    topics: list[str] = Field(default_factory=list)
    learning_objectives: list[str] = Field(default_factory=list)
    study_sections: list[StudySectionDoc] = Field(default_factory=list)
    key_term_definitions: list[dict[str, str]] = Field(default_factory=list)
    raw_text: str = ""
    code_examples: list[str] = Field(default_factory=list)
    key_terms: list[str] = Field(default_factory=list)
    extracted_questions: list[dict[str, Any]] = Field(default_factory=list)
    source_pdf_filename: str = ""
    page_start: int = 1
    page_end: int = 1


class CurriculumDocumentDoc(BaseModel):
    """Versioned curriculum source stored in `curriculum_documents`."""

    model_config = ConfigDict(extra="ignore")

    id: int
    source_filename: str
    source_type: str = "pdf"  # pdf | default_syllabus
    content_hash: str
    is_active: bool = True
    page_count: int = 0
    raw_text_length: int = 0
    chapters: list[CurriculumChapterDoc] = Field(default_factory=list)
    uploaded_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class DynamicQuestionDoc(BaseModel):
    """Dynamically generated question persisted server-side inside a quiz/assessment/event session."""

    model_config = ConfigDict(extra="ignore")

    id: str
    question_type: str  # mcq | fill_blank | output_prediction | debugging | code
    difficulty: str = "easy"  # easy | medium | hard
    topic: str = ""
    module_id: int = 1
    lesson_id: int | None = None
    title: str = ""
    concept_intro: str = ""
    prompt: str
    code_snippet: str = ""
    starter_code: str = ""
    choices: list[str] = Field(default_factory=list)
    correct_choice_index: int | None = None
    accepted_answers: list[str] = Field(default_factory=list)
    expected_output: str = ""
    expected_keywords: list[str] = Field(default_factory=list)
    hint: str = ""
    explanation: str = ""
    points: int = 20
    xp_reward: int = 25
    question_hash: str = ""
    source: str = "curriculum_engine"  # gemini | curriculum_pdf | curriculum_engine


class QuizSessionDoc(BaseModel):
    """Server-side quiz session holding dynamic questions and answer keys in `quiz_sessions`."""

    model_config = ConfigDict(extra="ignore")

    id: int
    session_type: str  # lesson | module_quiz | event
    user_id: int | None = None
    module_id: int | None = None
    lesson_id: int | None = None
    event_id: int | None = None
    difficulty: str = "auto"
    curriculum_hash: str = ""
    generation_source: str = "curriculum_engine"
    questions: list[DynamicQuestionDoc] = Field(default_factory=list)
    started_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    submitted_at: datetime | None = None
    attempt_count: int = 0
    score: int | None = None
    correct_count: int = 0
    total_questions: int = 0
    passed: bool = False
    xp_awarded: int = 0
    xp_transaction_id: int | None = None
    xp_cap_notice: str = ""
    reward_status: str = ""


class QuestionHistoryDoc(BaseModel):
    """Per-user history of seen dynamic questions in `question_history` to prevent repetition."""

    model_config = ConfigDict(extra="ignore")

    user_id: int
    scope: str  # e.g. module:1 | assessment | event:2
    module_id: int | None = None
    question_hash: str
    question_type: str = "mcq"
    difficulty: str = "easy"
    prompt_summary: str = ""
    correct: bool | None = None
    seen_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class LessonDoc(BaseModel):
    """Curriculum lesson slot embedded inside a `modules` document (questions generated dynamically)."""

    model_config = ConfigDict(extra="ignore")

    id: int
    module_id: int
    order_index: int
    title: str
    lesson_type: str  # "code" | "quiz" | "fill_blank" | "output_prediction" | "debugging" | "dynamic"
    is_milestone: bool = False
    topic: str = ""
    difficulty: str = "easy"
    preferred_question_types: list[str] = Field(default_factory=list)
    is_dynamic: bool = True
    concept_intro: str = ""
    mascot_tip: str = ""
    prompt: str = ""
    starter_code: str = ""
    expected_output: str = ""
    expected_keywords: list[str] = Field(default_factory=list)
    choices: list[str] = Field(default_factory=list)
    correct_choice_index: int | None = None
    xp_reward: int = 25


class ModuleDoc(BaseModel):
    """Curriculum level/chapter stored in the `modules` collection."""

    model_config = ConfigDict(extra="ignore")

    id: int
    order_index: int
    title: str
    slug: str
    subtitle: str
    description: str
    difficulty: str
    xp_reward: int = 100
    badge_title: str
    theme_color: str = "#FF9600"
    topics: list[str] = Field(default_factory=list)
    source_document_hash: str = ""
    lessons: list[LessonDoc] = Field(default_factory=list)


class UserProgressDoc(BaseModel):
    """Tracks completed lessons and XP earned per user in `user_progress`."""

    model_config = ConfigDict(extra="ignore")

    user_id: int
    lesson_id: int
    module_id: int
    completed: bool = True
    xp_earned: int = 0
    attempt_count: int = 1
    completion_count: int = 1
    completed_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    last_completed_at: datetime | None = None
    xp_transaction_id: int | None = None


class XPTransactionDoc(BaseModel):
    """Authoritative auditable XP ledger entry powering cached balances and leaderboards."""

    model_config = ConfigDict(extra="ignore")

    id: int
    user_id: int
    amount: int
    raw_amount: int | None = None
    multiplier: float = 1.0
    source: str  # lesson | quiz | assessment | event | welcome | achievement | coding_challenge | revision_quest | daily_quest | milestone_bonus | migration_reconcile | admin_adjustment
    reference_id: str = ""
    idempotency_key: str = ""
    counts_for_weekly: bool = True
    week_key: str = ""
    day_key: str = ""
    description: str = ""
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    @model_validator(mode="after")
    def _populate_ledger_derived_fields(self) -> "XPTransactionDoc":
        ts = self.created_at
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)
        else:
            ts = ts.astimezone(timezone.utc)
        if not self.week_key:
            iso = ts.isocalendar()
            self.week_key = f"{iso.year}-W{iso.week:02d}"
        if not self.day_key:
            self.day_key = ts.strftime("%Y-%m-%d")
        if self.raw_amount is None:
            self.raw_amount = self.amount
        return self


class AssessmentDoc(BaseModel):
    """Timed skill assessment session stored in `assessments` with dynamically generated questions."""

    model_config = ConfigDict(extra="ignore")

    id: int
    user_id: int
    self_rating: str  # new | skilled | master
    question_ids: list[str] = Field(default_factory=list)
    questions: list[DynamicQuestionDoc] = Field(default_factory=list)
    generation_source: str = "curriculum_engine"
    time_limit_seconds: int = 180
    min_answers_required: int = 5
    started_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    submitted_at: datetime | None = None
    score: int | None = None
    total_questions: int = 7
    answered_count: int = 0
    passed: bool = False
    recommended_level: int = 1
    xp_awarded: int = 0


class EventQuestionDoc(BaseModel):
    """Individual timed competition question inside an Event."""

    model_config = ConfigDict(extra="ignore")

    id: str
    question_type: str = "mcq"
    difficulty: str = "medium"
    topic: str = ""
    prompt: str
    code_snippet: str = ""
    starter_code: str = ""
    choices: list[str] = Field(default_factory=list)
    correct_index: int | None = None
    accepted_answers: list[str] = Field(default_factory=list)
    expected_output: str = ""
    expected_keywords: list[str] = Field(default_factory=list)
    points: int = 20


class EventDoc(BaseModel):
    """Competitive coding / Python quiz event metadata stored in `events` (questions generated dynamically)."""

    model_config = ConfigDict(extra="ignore")

    id: int
    slug: str
    title: str
    category: str  # Python Quiz Blitz | Timed Challenge | Weekly Sprint | Boss Event
    description: str
    difficulty: str
    time_limit_seconds: int
    xp_reward: int
    reward_cosmetic_id: str | None = None
    theme_color: str = "#FF9600"
    status: str = "live"  # live | upcoming
    question_count: int = 5
    target_chapters: list[int] = Field(default_factory=list)
    question_types: list[str] = Field(default_factory=list)
    questions: list[EventQuestionDoc] = Field(default_factory=list)


class EventEntryDoc(BaseModel):
    """User's competition submission for an Event."""

    model_config = ConfigDict(extra="ignore")

    event_id: int
    user_id: int
    score: int
    correct_count: int
    total_questions: int
    time_taken_seconds: int
    xp_awarded: int = 0
    reward_cosmetic_id: str | None = None
    submitted_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class UserAchievementDoc(BaseModel):
    """Unlocked achievement milestone for a user."""

    model_config = ConfigDict(extra="ignore")

    user_id: int
    achievement_id: str
    title: str
    description: str
    icon: str
    unlocked_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class DailyActivityDoc(BaseModel):
    """Server-authoritative daily qualifying learning or freeze record in `daily_activity_log`."""

    model_config = ConfigDict(extra="ignore")

    user_id: int
    local_date: str  # YYYY-MM-DD in user's IANA timezone
    timezone: str = "UTC"
    qualified: bool = True
    freeze_applied: bool = False
    qualifying_actions_count: int = 0
    activity_types: list[str] = Field(default_factory=list)
    activity_refs: list[str] = Field(default_factory=list)
    streak_after_day: int = 0
    first_activity_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    last_activity_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class UserDailyQuestDoc(BaseModel):
    """Per-user daily quest assignment, progress, and automatic XP reward record in `user_daily_quests`."""

    model_config = ConfigDict(extra="ignore")

    quest_id: str  # deterministic: dq:{user_id}:{local_date}:{slot}
    user_id: int
    local_date: str  # YYYY-MM-DD in user's IANA timezone at assignment time
    timezone: str = "UTC"
    slot: int = Field(ge=1, le=3)  # 1 (easy) | 2 (medium) | 3 (hard)
    template_id: str
    category: str  # lesson | code | debug | trace | xp | milestone | quiz | practice | event
    difficulty: str = "easy"  # easy | medium | hard
    title: str
    description: str
    target: int = Field(ge=1)
    progress: int = Field(default=0, ge=0)
    counted_refs: list[str] = Field(default_factory=list)
    xp_reward: int = Field(ge=1)  # 25 | 40 | 60 (max 125 raw XP/local day across 3 slots)
    xp_awarded: int = Field(default=0, ge=0)
    xp_cap_notice: str = ""
    status: str = "active"  # active | completed | expired
    assigned_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    completed_at: datetime | None = None
    expires_at: datetime
    xp_transaction_id: int | None = None


class CommunityPostDoc(BaseModel):
    """Community guild discussion post."""

    model_config = ConfigDict(extra="ignore")

    id: int
    user_id: int
    username: str
    character_class: str = "wanderer"
    title: str
    body: str
    tag: str = "Tips"
    liked_by: list[int] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
