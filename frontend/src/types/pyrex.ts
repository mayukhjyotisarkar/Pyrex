export type DynamicQuestionType =
  | 'mcq'
  | 'fill_blank'
  | 'output_prediction'
  | 'debugging'
  | 'code';

export interface AchievementItem {
  id: string;
  title: string;
  description: string;
  icon: string;
  unlocked: boolean;
  unlocked_at?: string | null;
}

export interface CosmeticItem {
  id: string;
  name: string;
  slot: 'clothes' | 'gadget' | string;
  rarity: string;
  color: string;
  description: string;
  source: string;
  unlocked: boolean;
  equipped: boolean;
}

export interface User {
  id: number;
  email: string;
  username: string;
  xp: number;
  streak: number;
  avatar_color: string;
  character_class: string | null;
  skill_self_rating: string | null;
  assessed_level: number;
  assessment_completed: boolean;
  character_level: number;
  evolution_stage: number;
  mascot_stage: number;
  current_level_xp: number;
  next_level_xp: number;
  level_progress_pct: number;
  unlocked_modules: number[];
  completed_lesson_ids: number[];
  unlocked_cosmetics: string[];
  equipped_cosmetics: string[];
  achievements: string[];
  is_admin?: boolean;
}

export interface AuthResponse {
  access_token: string;
  token_type: string;
  user: User;
}

export interface CharacterStage {
  stage: number;
  name: string;
  min_xp: number;
  aura: string;
  power_bonus: string;
}

export interface CharacterClassInfo {
  id: string;
  name: string;
  title: string;
  is_common: boolean;
  personality: string;
  description: string;
  theme_color: string;
  accent_color: string;
  trait: string;
  stages: CharacterStage[];
}

export interface Lesson {
  id: number;
  module_id: number;
  order_index: number;
  title: string;
  lesson_type: string;
  is_milestone: boolean;
  topic?: string;
  difficulty?: string;
  preferred_question_types?: string[];
  is_dynamic?: boolean;
  concept_intro: string;
  mascot_tip: string;
  prompt: string;
  starter_code: string;
  choices: string[];
  xp_reward: number;
  is_completed: boolean;
}

export interface ModuleItem {
  id: number;
  order_index: number;
  title: string;
  slug: string;
  subtitle: string;
  description: string;
  difficulty: string;
  xp_reward: number;
  badge_title: string;
  theme_color: string;
  topics?: string[];
  is_locked: boolean;
  unlock_requirement: string;
  lessons: Lesson[];
}

export interface CurriculumResponse {
  modules: ModuleItem[];
  total_xp_available: number;
}

export interface CurriculumChapterSummary {
  order_index: number;
  slug: string;
  title: string;
  subtitle: string;
  difficulty: string;
  topics: string[];
  code_example_count: number;
  page_start: number;
  page_end: number;
}

export interface CurriculumSourceInfo {
  source_filename: string;
  source_type: string;
  content_hash: string;
  page_count: number;
  raw_text_length: number;
  uploaded_at: string;
  gemini_enabled: boolean;
  pdf_exists_on_disk: boolean;
  configured_pdf_path: string;
  chapters: CurriculumChapterSummary[];
}

export interface StudySection {
  number: number;
  title: string;
  body: string;
  bullets: string[];
  code_examples: string[];
}

export interface KeyTermItem {
  term: string;
  definition: string;
}

export interface ModuleStudyMaterial {
  module_id: number;
  order_index: number;
  title: string;
  subtitle: string;
  difficulty: string;
  description: string;
  source_filename: string;
  pdf_available?: boolean;
  pdf_filename?: string;
  learning_objectives: string[];
  sections: StudySection[];
  key_terms: KeyTermItem[];
}

export interface DynamicQuestion {
  id: string;
  question_type: DynamicQuestionType | string;
  difficulty: 'easy' | 'medium' | 'hard' | string;
  topic: string;
  module_id: number;
  lesson_id: number | null;
  title: string;
  concept_intro: string;
  prompt: string;
  code_snippet: string;
  starter_code: string;
  choices: string[];
  hint: string;
  points: number;
  xp_reward: number;
  source: string;
}

export interface DynamicQuizStartResponse {
  session_id: number;
  module_id: number;
  lesson_id: number | null;
  module_title: string;
  difficulty: string;
  generation_source: string;
  curriculum_source: string;
  questions: DynamicQuestion[];
}

export interface DynamicAnswerPayload {
  question_id: string;
  selected_choice_index?: number;
  text_answer?: string;
  code?: string;
}

export interface DynamicQuestionGrade {
  question_id: string;
  correct: boolean;
  feedback: string;
  explanation: string;
  stdout: string;
  error: string | null;
}

export interface DynamicQuizSubmitResponse {
  session_id: number;
  module_id: number;
  lesson_id: number | null;
  correct_count: number;
  total_questions: number;
  accuracy_pct: number;
  passed: boolean;
  xp_earned: number;
  raw_xp?: number | null;
  total_xp: number | null;
  already_completed?: boolean;
  reward_kind?: string;
  xp_cap_notice?: string | null;
  mascot_feedback: string;
  results: DynamicQuestionGrade[];
  leveled_up: boolean;
  new_level: number | null;
  evolved: boolean;
  evolution_stage: number | null;
  mascot_stage: number | null;
  unlocked_next_module: number | null;
  new_achievements: AchievementItem[];
  user?: User | null;
}

export interface LessonSubmitResponse {
  correct: boolean;
  xp_earned: number;
  raw_xp?: number | null;
  total_xp: number | null;
  already_completed?: boolean;
  reward_kind?: string;
  xp_cap_notice?: string | null;
  mascot_feedback: string;
  explanation?: string;
  stdout: string;
  error: string | null;
  leveled_up: boolean;
  new_level: number | null;
  evolved: boolean;
  evolution_stage: number | null;
  mascot_stage: number | null;
  unlocked_next_module: number | null;
  new_achievements: AchievementItem[];
  user?: User | null;
}

export interface CodeRunResponse {
  success: boolean;
  stdout: string;
  error: string | null;
}

export interface AssessmentQuestion {
  id: string;
  question_type: DynamicQuestionType | string;
  difficulty: string;
  topic: string;
  prompt: string;
  code_snippet: string;
  starter_code: string;
  choices: string[];
  hint: string;
}

export interface AssessmentStartResponse {
  assessment_id: number;
  self_rating: 'new' | 'skilled' | 'master' | string;
  time_limit_seconds: number;
  min_answers_required: number;
  generation_source: string;
  questions: AssessmentQuestion[];
}

export interface AssessmentSubmitResponse {
  assessment_id: number;
  passed: boolean;
  timed_out: boolean;
  score: number;
  total_questions: number;
  answered_count: number;
  accuracy_pct: number;
  self_rating: string;
  recommended_level: number;
  proficiency_label: string;
  xp_awarded: number;
  xp_cap_notice?: string | null;
  mascot_message: string;
  user: User;
  new_achievements: AchievementItem[];
}

export interface MascotStageInfo {
  stage: number;
  name: string;
  min_xp: number;
  power_pct: number;
  restored_ability: string;
  story: string;
  greeting: string;
}

export interface XPTransaction {
  id: number;
  amount: number;
  raw_amount?: number | null;
  multiplier?: number;
  source: string;
  counts_for_weekly?: boolean;
  idempotency_key?: string;
  description: string;
  created_at: string;
}

export interface XPLedgerSummary {
  cached_xp: number;
  ledger_sum: number;
  is_consistent: boolean;
  daily_weekly_xp_today: number;
  daily_soft_cap: number;
  current_daily_multiplier: number;
  rewarded_chapter_quizzes_today: number;
  chapter_quiz_full_limit: number;
  chapter_quiz_half_limit: number;
  transactions: XPTransaction[];
}

export interface DashboardResponse {
  user: User;
  character_info: CharacterClassInfo;
  mascot_current: MascotStageInfo;
  total_lessons: number;
  completed_lessons_count: number;
  overall_progress_pct: number;
  next_lesson: Lesson | null;
  recent_xp: XPTransaction[];
  achievements: AchievementItem[];
  rank_all_time: number | null;
}

export interface ProgressionResponse {
  user: User;
  character_info: CharacterClassInfo;
  current_evolution_stage: number;
  next_evolution_xp: number | null;
  evolution_progress_pct: number;
  mascot_current: MascotStageInfo;
  mascot_stages: MascotStageInfo[];
  cosmetics: CosmeticItem[];
  achievements: AchievementItem[];
  recent_xp: XPTransaction[];
}

export interface LeaderboardEntry {
  rank: number;
  user_id: number;
  username: string;
  character_class: string;
  character_level: number;
  evolution_stage: number;
  xp: number;
  streak: number;
  avatar_color: string;
  is_current_user: boolean;
}

export interface LeaderboardResponse {
  period: 'all_time' | 'weekly' | string;
  entries: LeaderboardEntry[];
  current_user_rank: number | null;
}

export interface EventQuestion {
  id: string;
  question_type: DynamicQuestionType | string;
  difficulty: string;
  topic: string;
  prompt: string;
  code_snippet: string;
  starter_code: string;
  choices: string[];
  hint: string;
  points: number;
}

export interface EventRanking {
  rank: number;
  user_id: number;
  username: string;
  character_class: string;
  score: number;
  correct_count: number;
  total_questions: number;
  time_taken_seconds: number;
}

export interface EventSummary {
  id: number;
  slug: string;
  title: string;
  category: string;
  description: string;
  difficulty: string;
  time_limit_seconds: number;
  question_count: number;
  xp_reward: number;
  reward_cosmetic: CosmeticItem | null;
  theme_color: string;
  status: string;
  participant_count: number;
  user_best_score: number | null;
  user_rank: number | null;
}

export interface EventDetail extends EventSummary {
  session_id: number | null;
  generation_source: string;
  questions: EventQuestion[];
  leaderboard: EventRanking[];
}

export interface EventSubmitResponse {
  event_id: number;
  score: number;
  correct_count: number;
  total_questions: number;
  time_taken_seconds: number;
  timed_out?: boolean;
  xp_awarded: number;
  xp_cap_notice?: string | null;
  unlocked_cosmetic: CosmeticItem | null;
  rank: number;
  mascot_feedback: string;
  user: User;
  leaderboard: EventRanking[];
  new_achievements: AchievementItem[];
}

export interface CommunityPost {
  id: number;
  user_id: number;
  username: string;
  character_class: string;
  title: string;
  body: string;
  tag: string;
  likes: number;
  liked_by_me: boolean;
  created_at: string;
}
