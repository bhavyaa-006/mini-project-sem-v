import React, { useState, useEffect, useCallback } from 'react';
import type { AuthUser, UserProfile } from '../types/api';
import {
  getCurrentUser,
  isAuthenticated as hasStoredToken,
  logout as clearSessionTokens,
} from '../api/client';
import { AuthContext } from './useAuth';

function toAuthUser(input: AuthUser | UserProfile): AuthUser {
  const role: 'user' | 'admin' = input.role === 'admin' ? 'admin' : 'user';
  const isAdmin = input.is_admin === true || input.isAdmin === true || role === 'admin';
  return {
    id: input.id,
    name: input.name,
    email: input.email,
    role,
    is_admin: isAdmin,
    isAdmin,
  };
}

export const AuthProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const [user, setUser] = useState<AuthUser | null>(null);
  const [isAuthLoading, setIsAuthLoading] = useState<boolean>(() => hasStoredToken());

  const refreshUser = useCallback(async (): Promise<AuthUser | null> => {
    if (!hasStoredToken()) {
      setUser(null);
      setIsAuthLoading(false);
      return null;
    }

    setIsAuthLoading(true);
    try {
      const verifiedUser = await getCurrentUser();
      setUser(verifiedUser);
      localStorage.setItem('safescan_user_email', verifiedUser.email);
      return verifiedUser;
    } catch (err: unknown) {
      const status = (err as { response?: { status?: number } })?.response?.status;
      if (status === 401 || status === 403) {
        clearSessionTokens();
      }
      setUser(null);
      return null;
    } finally {
      setIsAuthLoading(false);
    }
  }, []);

  useEffect(() => {
    if (!hasStoredToken()) {
      return;
    }
    let active = true;
    getCurrentUser()
      .then((verifiedUser) => {
        if (!active) return;
        setUser(verifiedUser);
        localStorage.setItem('safescan_user_email', verifiedUser.email);
      })
      .catch((err: unknown) => {
        if (!active) return;
        const status = (err as { response?: { status?: number } })?.response?.status;
        if (status === 401 || status === 403) {
          clearSessionTokens();
        }
        setUser(null);
      })
      .finally(() => {
        if (active) {
          setIsAuthLoading(false);
        }
      });

    return () => {
      active = false;
    };
  }, []);

  const setAuthenticatedUser = useCallback((nextUser: AuthUser | UserProfile) => {
    const normalized = toAuthUser(nextUser);
    setUser(normalized);
    setIsAuthLoading(false);
    localStorage.setItem('safescan_user_email', normalized.email);
  }, []);

  const logout = useCallback(() => {
    clearSessionTokens();
    setUser(null);
    setIsAuthLoading(false);
  }, []);

  const isLoggedIn = Boolean(user);
  const isAdmin = Boolean(user && (user.is_admin === true || user.role === 'admin'));

  return (
    <AuthContext.Provider
      value={{
        user,
        isLoggedIn,
        isAdmin,
        isAuthLoading,
        setAuthenticatedUser,
        refreshUser,
        logout,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
};
