import { useCallback, useEffect, useState, type ReactNode } from 'react';
import {
  fetchMe,
  getStoredToken,
  loginUser,
  registerUser,
  setStoredToken,
} from '../services/api';
import type { User } from '../types/pyrex';
import { AuthContext } from './useAuth';

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [token, setToken] = useState<string | null>(() => getStoredToken());
  const [isLoading, setIsLoading] = useState<boolean>(() => Boolean(getStoredToken()));

  const refreshUser = useCallback(async () => {
    const activeToken = getStoredToken();
    if (!activeToken) {
      setUser(null);
      setToken(null);
      setIsLoading(false);
      return;
    }
    try {
      const profile = await fetchMe();
      setUser(profile);
      setToken(activeToken);
    } catch {
      setStoredToken(null);
      setToken(null);
      setUser(null);
    } finally {
      setIsLoading(false);
    }
  }, []);

  useEffect(() => {
    const activeToken = getStoredToken();
    if (!activeToken) return;

    let active = true;
    fetchMe()
      .then((profile) => {
        if (!active) return;
        setUser(profile);
        setToken(activeToken);
      })
      .catch(() => {
        if (!active) return;
        setStoredToken(null);
        setToken(null);
        setUser(null);
      })
      .finally(() => {
        if (active) setIsLoading(false);
      });

    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    const onAuthExpired = () => {
      setStoredToken(null);
      setToken(null);
      setUser(null);
    };
    window.addEventListener('pyrex:auth-expired', onAuthExpired);
    return () => window.removeEventListener('pyrex:auth-expired', onAuthExpired);
  }, []);

  const login = useCallback(async (email: string, password: string) => {
    const res = await loginUser({ email, password });
    setStoredToken(res.access_token);
    setToken(res.access_token);
    setUser(res.user);
    return res.user;
  }, []);

  const register = useCallback(async (email: string, username: string, password: string) => {
    const res = await registerUser({ email, username, password });
    setStoredToken(res.access_token);
    setToken(res.access_token);
    setUser(res.user);
    return res.user;
  }, []);

  const logout = useCallback(() => {
    setStoredToken(null);
    setToken(null);
    setUser(null);
  }, []);

  const setUserProfile = useCallback((updated: User) => {
    setUser(updated);
  }, []);

  const applyXpUpdate = useCallback((newTotalXp: number, completedLessonId?: number) => {
    setUser((prev) => {
      if (!prev) return prev;
      const completed =
        completedLessonId && !prev.completed_lesson_ids.includes(completedLessonId)
          ? [...prev.completed_lesson_ids, completedLessonId]
          : prev.completed_lesson_ids;
      return {
        ...prev,
        xp: newTotalXp,
        completed_lesson_ids: completed,
      };
    });
  }, []);

  return (
    <AuthContext.Provider
      value={{
        user,
        token,
        isAuthenticated: Boolean(user && token),
        isLoading,
        login,
        register,
        logout,
        refreshUser,
        setUserProfile,
        applyXpUpdate,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
}
