import { useQuery } from '@tanstack/react-query';
import { api } from '../lib/api';
import type { UserProfile } from '../types';

export const facultyUsersQueryKey = ['users', 'role', 'faculty'] as const;

/**
 * Single shared source of truth for faculty users, scoped to an organization.
 *
 * Mirrors the useOrganizations hook pattern: one cache key per (role, org)
 * so any page that adds/edits users can invalidate `facultyUsersQueryKey` and
 * every faculty dropdown refetches together.
 *
 * @param orgSlug the organization slug (identity.org_id) to scope to.
 * @param enabled set to false while the consuming surface is hidden.
 */
export function useFacultyUsers(orgSlug: string, enabled = true) {
  const query = useQuery({
    queryKey: [...facultyUsersQueryKey, orgSlug || ''],
    queryFn: () => api.getUsersByOrg(orgSlug),
    enabled: !!orgSlug && enabled,
  });

  const faculty: UserProfile[] = (query.data || []).filter(u => u.role === 'faculty');

  return {
    faculty,
    isLoading: query.isLoading,
    isError: query.isError,
    error: query.error,
    refetch: query.refetch,
  };
}
