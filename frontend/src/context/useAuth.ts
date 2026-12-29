import { createContext, useContext } from 'react';
import type { User } from '../types/pyrex';

export type WelcomeAnimationVariant = 'login' | 'register' | 'course_complete';

export interface AuthContextValue {
  user: User | null;
  token: string | null;
  isAuthenticated: boolean;
  isLoading: boolean;
  lives: number;
  setLives: (next: number | ((current: number) => number)) => void;
  showPostLoginWelcome: boolean;
  welcomeVariant: WelcomeAnimationVariant;
  welcomeCourseTitle: string | null;
  dismissPostLoginWelcome: () => void;
  triggerCourseComplete: (courseTitle?: string) => void;
  login: (email: string, password: string) => Promise<User>;
  register: (email: string, username: string, password: string) => Promise<User>;
  logout: () => void;
  refreshUser: () => Promise<void>;
  setUserProfile: (updated: User) => void;
  applyXpUpdate: (newTotalXp: number, completedLessonId?: number) => void;
}

export const AuthContext = createContext<AuthContextValue | undefined>(undefined);

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) {
    throw new Error('useAuth must be used inside AuthProvider');
  }
  return ctx;
}
