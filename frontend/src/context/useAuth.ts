import { createContext, useContext } from 'react';
import type { AuthUser, UserProfile } from '../types/api';

export interface AuthContextValue {
  user: AuthUser | null;
  isLoggedIn: boolean;
  isAdmin: boolean;
  isAuthLoading: boolean;
  setAuthenticatedUser: (user: AuthUser | UserProfile) => void;
  refreshUser: () => Promise<AuthUser | null>;
  logout: () => void;
}

export const AuthContext = createContext<AuthContextValue | undefined>(undefined);

export function useAuth(): AuthContextValue {
  const context = useContext(AuthContext);
  if (!context) {
    throw new Error('useAuth must be used within an AuthProvider');
  }
  return context;
}
