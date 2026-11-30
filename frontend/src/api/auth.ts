import { request, setAccessToken, clearAccessToken, getAccessToken, refreshSession, ApiError } from './client';
import type { UserProfile } from '../types';

export interface AuthTokens {
  accessToken: string;
  expiresIn: number;
}

export interface RegisterParams {
  email: string;
  password: string;
  name: string;
  role: string;
  orgId?: string;
}

export interface UserListItem {
  id: string;
  email: string;
  name?: string;
  role: string;
  orgId?: string;
  isActive: boolean;
  createdAt: string;
}

export async function login(email: string, password: string): Promise<AuthTokens> {
  const data = await request<AuthTokens>('/auth/login', {
    method: 'POST',
    body: JSON.stringify({ email, password }),
  });
  // Store access token in memory; refresh token is in httpOnly cookie
  setAccessToken(data.accessToken);
  return data;
}

export async function register(params: RegisterParams): Promise<AuthTokens> {
  const data = await request<AuthTokens>('/auth/register', {
    method: 'POST',
    body: JSON.stringify(params),
  });
  setAccessToken(data.accessToken);
  return data;
}

export async function refresh(): Promise<AuthTokens> {
  // Delegates to the single shared refresh path (deduplicated with the 401
  // interceptor and auth-store re-auth) so concurrent calls share one request.
  const ok = await refreshSession();
  const token = getAccessToken();
  if (!ok || !token) {
    throw new ApiError(401, 'Session expired. Please log in again.');
  }
  return { accessToken: token, expiresIn: 0 };
}

export async function logoutApi(): Promise<void> {
  try {
    await request('/auth/logout', {
      method: 'POST',
      body: JSON.stringify({}),
    });
  } finally {
    clearAccessToken();
  }
}

export async function logoutAllApi(): Promise<void> {
  try {
    await request('/auth/logout-all', { method: 'POST' });
  } finally {
    clearAccessToken();
  }
}

export async function getMe(): Promise<UserProfile> {
  return request<UserProfile>('/auth/me');
}

export async function updateMe(profile: Partial<UserProfile>): Promise<UserProfile> {
  return request<UserProfile>('/auth/me', {
    method: 'PUT',
    body: JSON.stringify(profile),
  });
}

export async function getUsers(): Promise<UserListItem[]> {
  return request<UserListItem[]>('/auth/users');
}

// ---------------------------------------------------------------------------
// Password management
// ---------------------------------------------------------------------------

export async function changePassword(currentPassword: string, newPassword: string): Promise<void> {
  await request('/auth/change-password', {
    method: 'POST',
    body: JSON.stringify({ currentPassword, newPassword }),
  });
  // Server revokes all sessions — clear local state
  clearAccessToken();
}

export async function requestPasswordReset(email: string): Promise<{ message: string }> {
  return request<{ message: string }>('/auth/request-password-reset', {
    method: 'POST',
    body: JSON.stringify({ email }),
  });
}

export async function confirmPasswordReset(
  uid: string,
  token: string,
  newPassword: string
): Promise<{ message: string }> {
  return request<{ message: string }>('/auth/confirm-password-reset', {
    method: 'POST',
    body: JSON.stringify({ uid, token, newPassword }),
  });
}

// ---------------------------------------------------------------------------
// Email verification
// ---------------------------------------------------------------------------

export async function sendVerificationEmail(): Promise<{ message: string }> {
  return request<{ message: string }>('/auth/send-verification-email', {
    method: 'POST',
  });
}

export async function verifyEmail(token: string): Promise<{ message: string }> {
  return request<{ message: string }>(`/auth/verify-email?token=${encodeURIComponent(token)}`);
}

// ---------------------------------------------------------------------------
// Session management
// ---------------------------------------------------------------------------

export interface SessionInfo {
  id: string;
  createdIp: string | null;
  userAgent: string;
  deviceLabel: string;
  createdAt: string;
  lastUsedAt: string;
  expiresAt: string;
  isCurrent: boolean;
}

export async function getSessions(): Promise<SessionInfo[]> {
  return request<SessionInfo[]>('/auth/me/sessions');
}

export async function revokeSession(sessionId: string): Promise<void> {
  await request(`/auth/me/sessions/${sessionId}`, { method: 'DELETE' });
}
