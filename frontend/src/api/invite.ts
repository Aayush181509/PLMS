import { request, setAccessToken } from './client';
import type { AuthTokens } from './auth';

export interface InviteParams {
  email: string;
  name?: string;
  role: string;
  orgId?: string;
  password?: string;
}

export interface InviteResponse {
  id: string;
  email: string;
  emailSent?: boolean;
}

export interface InviteVerifyResponse {
  email: string;
  name?: string;
}

export async function inviteUser(params: InviteParams): Promise<InviteResponse> {
  return request<InviteResponse>('/auth/invite', {
    method: 'POST',
    body: JSON.stringify(params),
  });
}

export async function verifyInviteToken(token: string): Promise<InviteVerifyResponse> {
  return request<InviteVerifyResponse>(`/auth/invite/verify?token=${encodeURIComponent(token)}`);
}

export async function acceptInvite(token: string, password: string): Promise<AuthTokens> {
  const data = await request<AuthTokens>('/auth/invite/accept', {
    method: 'POST',
    body: JSON.stringify({ token, password }),
  });
  setAccessToken(data.accessToken);
  return data;
}

export async function setPassword(token: string, password: string): Promise<{ message: string }> {
  return request<{ message: string }>('/auth/set-password', {
    method: 'POST',
    body: JSON.stringify({ token, password }),
  });
}

export interface ResendInviteResponse {
  sent: boolean;
  email: string;
  expiresAt: string;
}

export async function resendInvite(userId: string, options?: { signal?: AbortSignal }): Promise<ResendInviteResponse> {
  return request<ResendInviteResponse>('/auth/invite/resend', {
    method: 'POST',
    body: JSON.stringify({ userId }),
    signal: options?.signal,
  });
}
