import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api } from '../lib/api';
import type { UserProfile } from '../types';

export const organizationsQueryKey = ['organizations'] as const;

export interface OrganizationOption {
  orgId: string;
  name: string;
}

interface VerifyOrg {
  uid: string;
  verified: boolean;
}

interface ActionOptions {
  onError?: (error: unknown) => void;
  onSuccess?: () => void;
}

/**
 * Single shared source of truth for organizations.
 *
 * Every org-referencing UI (Organizations page, Add Users org dropdown, …)
 * should read from this hook so they share one cache key and invalidate/refetch
 * together. Only verified/active orgs are exposed as selectable options.
 */
export function useOrganizations(enabled = true) {
  const queryClient = useQueryClient();

  const organizationsQuery = useQuery({
    queryKey: organizationsQueryKey,
    queryFn: () => api.getOrganizations(),
    enabled,
  });

  const organizations = organizationsQuery.data || [];

  const revokedOrganizations = organizations.filter(o => o.isRevoked);
  const verifiedOrganizations = organizations.filter(o => o.isVerified && !o.isRevoked && o.orgId);
  const pendingOrganizations = organizations.filter(o => !o.isVerified && !o.isRevoked);
  const organizationOptions: OrganizationOption[] = verifiedOrganizations.map(o => ({
    orgId: o.orgId!,
    name: o.name || o.orgId!,
  }));

  const verifyMutation = useMutation({
    mutationFn: ({ uid, verified }: VerifyOrg) => api.verifyOrganization(uid, verified),
    onMutate: async ({ uid, verified }) => {
      await queryClient.cancelQueries({ queryKey: organizationsQueryKey });
      const previous = queryClient.getQueryData<UserProfile[]>(organizationsQueryKey);
      queryClient.setQueryData<UserProfile[]>(organizationsQueryKey, old =>
        (old || []).map(o => (o.uid === uid ? { ...o, isVerified: verified, isRevoked: !verified } : o))
      );
      return { previous };
    },
    onError: (_err, _vars, context) => {
      if (context?.previous) {
        queryClient.setQueryData<UserProfile[]>(organizationsQueryKey, context.previous);
      }
    },
    onSettled: () => {
      queryClient.invalidateQueries({ queryKey: organizationsQueryKey });
    },
  });

  const deleteMutation = useMutation({
    mutationFn: (uid: string) => api.deleteOrgMember(uid),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: organizationsQueryKey });
    },
  });

  const deletePermanentMutation = useMutation({
    mutationFn: (orgSlug: string) => api.deleteOrganizationPermanently(orgSlug),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: organizationsQueryKey });
    },
  });

  return {
    organizations,
    verifiedOrganizations,
    pendingOrganizations,
    revokedOrganizations,
    organizationOptions,
    isLoading: organizationsQuery.isLoading,
    isVerifying: verifyMutation.isPending,
    verifyError: verifyMutation.error,
    isDeleting: deleteMutation.isPending,
    isDeletingPermanently: deletePermanentMutation.isPending,
    approveOrganization: (org: UserProfile, options?: ActionOptions) =>
      verifyMutation.mutate({ uid: org.uid, verified: true }, options),
    revokeOrganization: (org: UserProfile, options?: ActionOptions) =>
      verifyMutation.mutate({ uid: org.uid, verified: false }, options),
    deleteOrganization: (uid: string, options?: ActionOptions) =>
      deleteMutation.mutate(uid, options),
    deleteOrganizationPermanently: (org: UserProfile, options?: ActionOptions) =>
      deletePermanentMutation.mutate(org.orgId || '', options),
  };
}
