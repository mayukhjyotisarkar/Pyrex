import type {
  AssessmentStartResponse,
  AssessmentSubmitResponse,
  AuthResponse,
  CharacterClassInfo,
  CodeRunResponse,
  CommunityPost,
  CurriculumResponse,
  CurriculumSourceInfo,
  DailyQuestsResponse,
  DashboardResponse,
  DynamicAnswerPayload,
  DynamicQuizStartResponse,
  DynamicQuizSubmitResponse,
  EventDetail,
  EventSubmitResponse,
  EventSummary,
  LeaderboardResponse,
  LessonSubmitResponse,
  ModuleItem,
  ModuleStudyMaterial,
  ProgressionResponse,
  StreakSummary,
  TimezonePreferencesResponse,
  User,
  XPLedgerSummary,
} from '../types/pyrex';

const API_BASE = import.meta.env.VITE_API_URL ?? '';
const TOKEN_STORAGE_KEY = 'pyrex_access_token';

export function getStoredToken(): string | null {
  try {
    return localStorage.getItem(TOKEN_STORAGE_KEY);
  } catch {
    return null;
  }
}

export function setStoredToken(token: string | null): void {
  try {
    if (token) {
      localStorage.setItem(TOKEN_STORAGE_KEY, token);
    } else {
      localStorage.removeItem(TOKEN_STORAGE_KEY);
    }
  } catch {
    // Ignore storage restriction errors
  }
}

export class ApiError extends Error {
  status: number;
  constructor(message: string, status: number) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
  }
}

async function request<T>(path: string, options: RequestInit = {}): Promise<T> {
  const token = getStoredToken();
  const headers = new Headers(options.headers);
  const isFormData = typeof FormData !== 'undefined' && options.body instanceof FormData;
  if (!isFormData && !headers.has('Content-Type') && options.body) {
    headers.set('Content-Type', 'application/json');
  }
  if (token) {
    headers.set('Authorization', `Bearer ${token}`);
  }

  const response = await fetch(`${API_BASE}${path}`, {
    ...options,
    headers,
  });

  if (!response.ok) {
    if (response.status === 401 && token && !path.startsWith('/api/auth/login')) {
      setStoredToken(null);
      if (typeof window !== 'undefined') {
        window.dispatchEvent(new CustomEvent('pyrex:auth-expired'));
      }
    }
    let detail = `Request failed (${response.status})`;
    try {
      const errBody = await response.json();
      if (typeof errBody.detail === 'string') {
        detail = errBody.detail;
      } else if (Array.isArray(errBody.detail) && errBody.detail[0]?.msg) {
        detail = errBody.detail[0].msg;
      }
    } catch {
      // Keep generic message
    }
    throw new ApiError(detail, response.status);
  }

  return response.json() as Promise<T>;
}

// Auth
export function registerUser(payload: {
  email: string;
  username: string;
  password: string;
}): Promise<AuthResponse> {
  return request<AuthResponse>('/api/auth/register', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export function loginUser(payload: {
  email: string;
  password: string;
}): Promise<AuthResponse> {
  return request<AuthResponse>('/api/auth/login', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export function fetchMe(): Promise<User> {
  return request<User>('/api/auth/me');
}

// Characters & Cosmetics
export function fetchCharacters(): Promise<CharacterClassInfo[]> {
  return request<CharacterClassInfo[]>('/api/characters');
}

export function selectCharacterClass(characterClass: string): Promise<User> {
  return request<User>('/api/profile/character', {
    method: 'POST',
    body: JSON.stringify({ character_class: characterClass }),
  });
}

export function toggleCosmeticEquip(cosmeticId: string, equip: boolean): Promise<User> {
  return request<User>('/api/profile/cosmetics', {
    method: 'POST',
    body: JSON.stringify({ cosmetic_id: cosmeticId, equip }),
  });
}

// Skill Assessment (Dynamically generated from active curriculum)
export function startAssessment(
  selfRating: 'new' | 'skilled' | 'master'
): Promise<AssessmentStartResponse> {
  return request<AssessmentStartResponse>('/api/assessment/start', {
    method: 'POST',
    body: JSON.stringify({ self_rating: selfRating }),
  });
}

export function submitAssessment(
  payload: {
    assessment_id: number;
    answers: Record<string, number | string>;
  },
  idempotencyKey?: string
): Promise<AssessmentSubmitResponse> {
  return request<AssessmentSubmitResponse>('/api/assessment/submit', {
    method: 'POST',
    headers: idempotencyKey ? { 'Idempotency-Key': idempotencyKey } : undefined,
    body: JSON.stringify(payload),
  });
}

// Dashboard, Progression, Streaks & Daily Quests
export function fetchDashboard(): Promise<DashboardResponse> {
  return request<DashboardResponse>('/api/dashboard');
}

export function fetchStreakSummary(): Promise<StreakSummary> {
  return request<StreakSummary>('/api/streak');
}

export function updateStreakPreferences(payload: {
  timezone?: string;
  auto_detected?: boolean;
  auto_freeze_enabled?: boolean;
}): Promise<TimezonePreferencesResponse> {
  return request<TimezonePreferencesResponse>('/api/profile/timezone', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export function fetchDailyQuests(includeRecentExpired = true): Promise<DailyQuestsResponse> {
  return request<DailyQuestsResponse>(
    `/api/quests/daily?include_recent_expired=${includeRecentExpired ? 'true' : 'false'}`
  );
}

export function fetchProgression(): Promise<ProgressionResponse> {
  return request<ProgressionResponse>('/api/progression');
}

export function fetchXpLedger(limit = 30): Promise<XPLedgerSummary> {
  return request<XPLedgerSummary>(`/api/xp/ledger?limit=${limit}`);
}

// Curriculum, PDF Management & Dynamic Quizzes
export function fetchCurriculum(): Promise<CurriculumResponse> {
  return request<CurriculumResponse>('/api/curriculum');
}

export function fetchCurriculumSource(): Promise<CurriculumSourceInfo> {
  return request<CurriculumSourceInfo>('/api/curriculum/source');
}

export function uploadCurriculumPdf(file: File): Promise<CurriculumSourceInfo> {
  const form = new FormData();
  form.append('file', file);
  return request<CurriculumSourceInfo>('/api/admin/curriculum/upload-pdf', {
    method: 'POST',
    body: form,
  });
}

export function reloadCurriculumPdf(): Promise<CurriculumSourceInfo> {
  return request<CurriculumSourceInfo>('/api/admin/curriculum/reload', {
    method: 'POST',
  });
}

export function fetchModuleDetail(moduleId: number): Promise<ModuleItem> {
  return request<ModuleItem>(`/api/curriculum/modules/${moduleId}`);
}

export function fetchModuleStudyMaterial(moduleId: number): Promise<ModuleStudyMaterial> {
  return request<ModuleStudyMaterial>(`/api/curriculum/modules/${moduleId}/study`);
}

export async function fetchModulePdfBytes(
  moduleId: number,
  signal?: AbortSignal
): Promise<ArrayBuffer> {
  const token = getStoredToken();
  const headers = new Headers();
  if (token) {
    headers.set('Authorization', `Bearer ${token}`);
  }
  const response = await fetch(`${API_BASE}/api/curriculum/modules/${moduleId}/pdf`, {
    headers,
    signal,
  });
  if (!response.ok) {
    if (response.status === 401 && token) {
      setStoredToken(null);
      if (typeof window !== 'undefined') {
        window.dispatchEvent(new CustomEvent('pyrex:auth-expired'));
      }
    }
    let detail = `Unable to load module PDF (${response.status})`;
    try {
      const errBody = await response.json();
      if (typeof errBody.detail === 'string') detail = errBody.detail;
    } catch {
      // keep fallback detail
    }
    throw new ApiError(detail, response.status);
  }
  return response.arrayBuffer();
}

export function startDynamicQuiz(payload: {
  module_id: number;
  lesson_id?: number;
  difficulty?: 'auto' | 'easy' | 'medium' | 'hard';
  count?: number;
  question_types?: string[];
}): Promise<DynamicQuizStartResponse> {
  return request<DynamicQuizStartResponse>('/api/quiz/start', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export function submitDynamicQuiz(
  payload: {
    session_id: number;
    answers: DynamicAnswerPayload[];
  },
  idempotencyKey?: string
): Promise<DynamicQuizSubmitResponse> {
  return request<DynamicQuizSubmitResponse>('/api/quiz/submit', {
    method: 'POST',
    headers: idempotencyKey ? { 'Idempotency-Key': idempotencyKey } : undefined,
    body: JSON.stringify(payload),
  });
}

export function runPythonCode(code: string): Promise<CodeRunResponse> {
  return request<CodeRunResponse>('/api/lessons/run', {
    method: 'POST',
    body: JSON.stringify({ code }),
  });
}

export function submitLesson(
  payload: {
    module_id: number;
    lesson_id: number;
    session_id?: number;
    question_id?: string;
    code?: string;
    selected_choice_index?: number;
    text_answer?: string;
  },
  idempotencyKey?: string
): Promise<LessonSubmitResponse> {
  return request<LessonSubmitResponse>('/api/lessons/submit', {
    method: 'POST',
    headers: idempotencyKey ? { 'Idempotency-Key': idempotencyKey } : undefined,
    body: JSON.stringify(payload),
  });
}

// Leaderboard
export function fetchLeaderboard(period: 'all_time' | 'weekly'): Promise<LeaderboardResponse> {
  return request<LeaderboardResponse>(`/api/leaderboard?period=${period}`);
}

// Events & Competitions (Dynamically generated from active curriculum)
export function fetchEvents(): Promise<EventSummary[]> {
  return request<EventSummary[]>('/api/events');
}

export function fetchEventDetail(eventId: number): Promise<EventDetail> {
  return request<EventDetail>(`/api/events/${eventId}`);
}

export function startEventSession(eventId: number): Promise<EventDetail> {
  return request<EventDetail>(`/api/events/${eventId}/start`, {
    method: 'POST',
  });
}

export function submitEventEntry(
  eventId: number,
  payload: {
    session_id?: number;
    answers: Record<string, number | string>;
    time_taken_seconds: number;
  },
  idempotencyKey?: string
): Promise<EventSubmitResponse> {
  return request<EventSubmitResponse>(`/api/events/${eventId}/submit`, {
    method: 'POST',
    headers: idempotencyKey ? { 'Idempotency-Key': idempotencyKey } : undefined,
    body: JSON.stringify(payload),
  });
}

// Community Guild
export function fetchCommunityPosts(tag?: string): Promise<CommunityPost[]> {
  const qs = tag && tag !== 'All' ? `?tag=${encodeURIComponent(tag)}` : '';
  return request<CommunityPost[]>(`/api/community${qs}`);
}

export function createCommunityPost(payload: {
  title: string;
  body: string;
  tag: string;
}): Promise<CommunityPost> {
  return request<CommunityPost>('/api/community', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export function toggleLikeCommunityPost(postId: number): Promise<CommunityPost> {
  return request<CommunityPost>(`/api/community/${postId}/like`, {
    method: 'POST',
  });
}
