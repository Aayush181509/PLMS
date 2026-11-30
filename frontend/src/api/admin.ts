import { request } from './client';

export interface PermissionModule {
  module: string;
  permissions: string[];
}

export interface RolePermission {
  role: string;
  permissions: string[];
  isOverridden: boolean;
}

export interface RoleDetail extends RolePermission {
  defaults: string[];
}

export interface UserPermission {
  userId: string;
  email: string;
  name?: string;
  role: string;
  rolePermissions: string[];
  granted: string[];
  revoked: string[];
  effectivePermissions: string[];
}

export async function getPermissionModules(): Promise<PermissionModule[]> {
  return request<PermissionModule[]>('/admin/permissions');
}

export async function getRoles(): Promise<RolePermission[]> {
  return request<RolePermission[]>('/admin/roles');
}

export async function getRole(role: string): Promise<RoleDetail> {
  return request<RoleDetail>(`/admin/roles/${encodeURIComponent(role)}`);
}

export async function updateRole(role: string, permissions: string[]): Promise<RolePermission> {
  return request<RolePermission>(`/admin/roles/${encodeURIComponent(role)}`, {
    method: 'PUT',
    body: JSON.stringify({ permissions }),
  });
}

export async function resetRole(role: string): Promise<RolePermission> {
  return request<RolePermission>(`/admin/roles/${encodeURIComponent(role)}/reset`, {
    method: 'POST',
  });
}

export async function getUserPermissions(userId: string): Promise<UserPermission> {
  return request<UserPermission>(`/admin/users/${encodeURIComponent(userId)}/permissions`);
}

export async function updateUserPermissions(
  userId: string,
  granted: string[],
  revoked: string[],
): Promise<UserPermission> {
  return request<UserPermission>(`/admin/users/${encodeURIComponent(userId)}/permissions`, {
    method: 'PUT',
    body: JSON.stringify({ granted, revoked }),
  });
}
