import { create } from 'zustand';
import { getAccessToken, clearAccessToken, setOnSessionExpired, refreshSession } from '../api/client';
import * as authApi from '../api/auth';
import type { UserProfile } from '../types';

interface AuthState {
  user: UserProfile | null;
  isAuthenticated: boolean;
  isLoading: boolean;
  pendingVerification: boolean;
  initAuth: () => Promise<void>;
  login: (email: string, password: string) => Promise<void>;
  register: (params: authApi.RegisterParams) => Promise<void>;
  logout: () => Promise<void>;
  refreshVerification: () => Promise<void>;
}

let _queryClient: { clear: () => void } | null = null;

export function setQueryClient(qc: { clear: () => void }) {
  _queryClient = qc;
  setOnSessionExpired(() => {
    _queryClient?.clear();
    window.location.href = '/login';
  });
}

export const useAuthStore = create<AuthState>((set) => ({
  user: null,
  isAuthenticated: false,
  isLoading: true,
  pendingVerification: false,

  initAuth: async () => {
    // Access token is in memory — try to refresh from cookie on app load
    const token = getAccessToken();
    if (!token) {
      // Attempt silent refresh using the httpOnly cookie (shared/deduplicated
      // with the 401 interceptor so concurrent calls don't race the rotation)
      try {
        const refreshed = await refreshSession();
        if (refreshed) {
          const profile = await authApi.getMe();
          if (profile.role === 'organization' && !profile.isVerified) {
            set({ user: profile, isAuthenticated: false, isLoading: false, pendingVerification: true });
            return;
          }
          set({ user: profile, isAuthenticated: true, isLoading: false, pendingVerification: false });
          return;
        }
      } catch {
        // No valid refresh cookie — user is not authenticated
      }
      set({ isLoading: false });
      return;
    }

    try {
      const profile = await authApi.getMe();
      if (profile.role === 'organization' && !profile.isVerified) {
        set({
          user: profile,
          isAuthenticated: false,
          isLoading: false,
          pendingVerification: true,
        });
        return;
      }
      set({ user: profile, isAuthenticated: true, isLoading: false, pendingVerification: false });
    } catch {
      clearAccessToken();
      set({ user: null, isAuthenticated: false, isLoading: false, pendingVerification: false });
    }
  },

  login: async (email, password) => {
    await authApi.login(email, password);
    const profile = await authApi.getMe();
    if (profile.role === 'organization' && !profile.isVerified) {
      set({ user: profile, isAuthenticated: false, pendingVerification: true });
      return;
    }
    set({ user: profile, isAuthenticated: true, pendingVerification: false });
  },

  register: async (params) => {
    await authApi.register(params);
    const profile = await authApi.getMe();
    if (profile.role === 'organization' && !profile.isVerified) {
      set({ user: profile, isAuthenticated: false, pendingVerification: true });
      return;
    }
    set({ user: profile, isAuthenticated: true, pendingVerification: false });
  },

  logout: async () => {
    try {
      await authApi.logoutApi();
    } finally {
      clearAccessToken();
      set({ user: null, isAuthenticated: false, pendingVerification: false });
      _queryClient?.clear();
    }
  },

  refreshVerification: async () => {
    try {
      const profile = await authApi.getMe();
      if (profile.role === 'organization' && !profile.isVerified) {
        set({ user: profile, pendingVerification: true });
        return;
      }
      set({ user: profile, isAuthenticated: true, pendingVerification: false });
    } catch {
      // Token invalid — stay on pending screen; user can sign out
    }
  },
}));
