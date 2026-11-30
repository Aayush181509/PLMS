import { useState, useEffect } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { api } from '../lib/api';
import { ApiError } from '../api/client';
import { useOrganizations, organizationsQueryKey } from '../hooks/useOrganizations';
import { Building2, CheckCircle, XCircle, ShieldCheck, ShieldOff, Search, Plus, X, RotateCcw, Trash2 } from 'lucide-react';
import type { UserProfile } from '../types';

const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

function slugify(name: string): string {
  return name
    .toLowerCase()
    .trim()
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-+|-+$/g, '');
}

export function Organizations() {
  const queryClient = useQueryClient();
  const { organizations, isLoading, isVerifying, isDeletingPermanently, approveOrganization, revokeOrganization, deleteOrganizationPermanently } = useOrganizations();
  const [search, setSearch] = useState('');
  const [actionError, setActionError] = useState('');

  const [showModal, setShowModal] = useState(false);
  const [orgName, setOrgName] = useState('');
  const [orgSlug, setOrgSlug] = useState('');
  const [orgEmail, setOrgEmail] = useState('');
  const [slugManuallyEdited, setSlugManuallyEdited] = useState(false);
  const [apiError, setApiError] = useState('');
  const [createWarning, setCreateWarning] = useState('');

  useEffect(() => {
    if (!showModal) return;
    setOrgName('');
    setOrgSlug('');
    setOrgEmail('');
    setSlugManuallyEdited(false);
    setApiError('');
    setCreateWarning('');
  }, [showModal]);

  useEffect(() => {
    if (slugManuallyEdited || !orgName) return;
    setOrgSlug(slugify(orgName));
  }, [orgName, slugManuallyEdited]);

  const canSubmit = orgName.trim().length > 0
    && orgSlug.trim().length > 0
    && EMAIL_RE.test(orgEmail);

  const createMutation = useMutation({
    mutationFn: (payload: { name: string; slug: string; email: string; isVerified: boolean }) =>
      api.createOrganization(payload),
    onSuccess: (data: any) => {
      queryClient.invalidateQueries({ queryKey: organizationsQueryKey });
      setShowModal(false);
      if (data?.emailSent === false) {
        setCreateWarning(
          `Organization created, but the invite email to ${orgEmail.trim()} could not be delivered (email service not configured). Use "Resend" on the user's row under Admin Users to retry.`
        );
      } else {
        setCreateWarning('');
      }
    },
    onError: (err: any) => {
      const msg = err?.message || err?.body?.detail || 'Failed to create organization.';
      setApiError(msg);
    }
  });

  const handleApprove = (org: UserProfile) => {
    setActionError('');
    approveOrganization(org, {
      onError: (err) => setActionError(err instanceof ApiError ? err.message : 'Failed to approve organization.'),
    });
  };

  const handleRevoke = (org: UserProfile) => {
    if (!window.confirm(`Are you sure you want to revoke ${org.name}?`)) return;
    setActionError('');
    revokeOrganization(org, {
      onError: (err) => setActionError(err instanceof ApiError ? err.message : 'Failed to revoke organization.'),
    });
  };

  const handleReinstate = (org: UserProfile) => {
    if (!window.confirm(`Reinstate ${org.name}? The organization will become active again.`)) return;
    setActionError('');
    approveOrganization(org, {
      onError: (err) => setActionError(err instanceof ApiError ? err.message : 'Failed to reinstate organization.'),
    });
  };

  const handleDeletePermanently = (org: UserProfile) => {
    const msg = `Permanently delete ${org.name}?\n\n` +
      `This IRREVERSIBLY removes the organization and ALL of its data ` +
      `(users, classrooms, projects, milestones, tasks, meetings, ...).\n\n` +
      `The slug "${org.orgId}" will become available again. This cannot be undone.`;
    if (!window.confirm(msg)) return;
    setActionError('');
    deleteOrganizationPermanently(org, {
      onError: (err) => setActionError(err instanceof ApiError ? err.message : 'Failed to delete organization.'),
    });
  };

  const handleCreate = (e: React.FormEvent) => {
    e.preventDefault();
    if (!canSubmit) return;
    setApiError('');
    setCreateWarning('');
    createMutation.mutate({
      name: orgName.trim(),
      slug: orgSlug.trim().toLowerCase(),
      email: orgEmail.trim().toLowerCase(),
      isVerified: true,
    });
  };

  if (isLoading) {
    return <div className="animate-spin w-8 h-8 border-4 border-primary border-t-transparent rounded-full mx-auto mt-20"></div>;
  }

  const filtered = (organizations || []).filter(o =>
    o.name.toLowerCase().includes(search.toLowerCase()) ||
    o.email.toLowerCase().includes(search.toLowerCase())
  );

  const verified = filtered.filter(o => o.isVerified && !o.isRevoked);
  const pending = filtered.filter(o => !o.isVerified && !o.isRevoked);
  const revoked = filtered.filter(o => o.isRevoked);

  return (
    <div className="space-y-6 animate-fade-in max-w-6xl mx-auto">
      <div className="flex justify-between items-center">
        <div>
          <h2 className="text-2xl font-bold dark:text-white">Organizations</h2>
          <p className="text-sm text-slate-500">Approve and manage registered organizations</p>
        </div>
        <button
          onClick={() => setShowModal(true)}
          className="bg-primary hover:bg-blue-700 text-white px-4 py-2 rounded-lg text-sm font-semibold flex items-center gap-2 transition-colors whitespace-nowrap"
        >
          <Plus className="w-4 h-4" /> Add Organization
        </button>
      </div>

      {/* Action errors */}
      {actionError && (
        <div className="p-3 rounded-lg bg-red-50 dark:bg-red-900/20 border border-red-200 dark:border-red-800 text-sm text-red-700 dark:text-red-400">
          {actionError}
        </div>
      )}

      {/* Create warnings (org created but invite email not delivered) */}
      {createWarning && (
        <div className="p-3 rounded-lg bg-amber-50 dark:bg-amber-900/20 border border-amber-200 dark:border-amber-800 text-sm text-amber-700 dark:text-amber-400">
          {createWarning}
        </div>
      )}

      {/* Search */}
      <div className="relative max-w-md">
        <Search className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-slate-400" />
        <input
          type="text"
          placeholder="Search organizations..."
          value={search}
          onChange={e => setSearch(e.target.value)}
          className="w-full pl-10 pr-4 py-2 rounded-lg border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 dark:text-white focus:ring-2 focus:ring-primary outline-none text-sm"
        />
      </div>

      {/* Pending Approval Section */}
      {pending.length > 0 && (
        <div>
          <h3 className="text-sm font-bold uppercase tracking-wider text-orange-500 mb-3 flex items-center gap-2">
            <ShieldOff className="w-4 h-4" /> Pending Approval ({pending.length})
          </h3>
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            {pending.map(org => (
              <div key={org.uid} className="bg-white dark:bg-panel p-5 rounded-xl border-2 border-orange-200 dark:border-orange-800/50 shadow-sm">
                <div className="flex justify-between items-start">
                  <div className="flex items-center gap-3">
                    <div className="w-12 h-12 rounded-xl bg-orange-100 dark:bg-orange-900/30 flex items-center justify-center">
                      <Building2 className="w-6 h-6 text-orange-600 dark:text-orange-400" />
                    </div>
                    <div>
                      <h4 className="font-bold text-slate-900 dark:text-white">{org.name}</h4>
                      <p className="text-xs text-slate-500">{org.email}</p>
                    </div>
                  </div>
                  <span className="px-2.5 py-1 rounded-full text-[10px] font-bold uppercase tracking-wider bg-orange-100 text-orange-700 dark:bg-orange-900/30 dark:text-orange-400">
                    Pending
                  </span>
                </div>
                <div className="flex gap-2 mt-4">
                  <button
                    onClick={() => handleApprove(org)}
                    disabled={isVerifying}
                    className="flex-1 flex items-center justify-center gap-2 bg-emerald-600 hover:bg-emerald-700 disabled:opacity-50 text-white px-3 py-2 rounded-lg text-sm font-medium transition-colors"
                  >
                    <CheckCircle className="w-4 h-4" /> Approve
                  </button>
                  <button
                    onClick={() => handleRevoke(org)}
                    disabled={isVerifying}
                    className="flex-1 flex items-center justify-center gap-2 bg-red-600 hover:bg-red-700 disabled:opacity-50 text-white px-3 py-2 rounded-lg text-sm font-medium transition-colors"
                  >
                    <XCircle className="w-4 h-4" /> Reject
                  </button>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Verified Organizations */}
      <div>
        <h3 className="text-sm font-bold uppercase tracking-wider text-emerald-500 mb-3 flex items-center gap-2">
          <ShieldCheck className="w-4 h-4" /> Verified Organizations ({verified.length})
        </h3>
        <div className="bg-white dark:bg-panel rounded-xl border border-slate-200 dark:border-slate-800 shadow-sm overflow-hidden">
          <table className="w-full text-left text-sm">
            <thead className="bg-slate-50 dark:bg-slate-800/50 text-slate-500 border-b border-slate-200 dark:border-slate-800">
              <tr>
                <th className="px-6 py-4 font-medium">Organization</th>
                <th className="px-6 py-4 font-medium">Email</th>
                <th className="px-6 py-4 font-medium">Org ID</th>
                <th className="px-6 py-4 font-medium">Status</th>
                <th className="px-6 py-4 font-medium text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-200 dark:divide-slate-800">
              {verified.length === 0 ? (
                <tr>
                  <td colSpan={5} className="px-6 py-8 text-center text-slate-500">
                    No verified organizations yet.
                  </td>
                </tr>
              ) : (
                verified.map(org => (
                  <tr key={org.uid} className="hover:bg-slate-50 dark:hover:bg-slate-800/30 transition-colors">
                    <td className="px-6 py-4">
                      <div className="flex items-center gap-3">
                        <div className="w-8 h-8 rounded-lg bg-emerald-100 dark:bg-emerald-900/30 flex items-center justify-center">
                          <Building2 className="w-4 h-4 text-emerald-600 dark:text-emerald-400" />
                        </div>
                        <span className="font-medium text-slate-900 dark:text-slate-100">{org.name}</span>
                      </div>
                    </td>
                    <td className="px-6 py-4 text-slate-600 dark:text-slate-400">{org.email}</td>
                    <td className="px-6 py-4">
                      <code className="text-xs bg-slate-100 dark:bg-slate-800 px-2 py-1 rounded">{org.orgId}</code>
                    </td>
                    <td className="px-6 py-4">
                      <span className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full text-xs font-medium bg-emerald-100 text-emerald-700 dark:bg-emerald-900/30 dark:text-emerald-400">
                        <CheckCircle className="w-3 h-3" /> Verified
                      </span>
                    </td>
                    <td className="px-6 py-4 text-right">
                      <button
                        onClick={() => handleRevoke(org)}
                        disabled={isVerifying}
                        className="text-red-500 hover:text-red-700 font-medium text-xs disabled:opacity-50"
                      >
                        Revoke
                      </button>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>

      {/* Revoked Organizations */}
      <div>
        <h3 className="text-sm font-bold uppercase tracking-wider text-red-500 mb-1 flex items-center gap-2">
          <ShieldOff className="w-4 h-4" /> Revoked Organizations ({revoked.length})
        </h3>
        <p className="text-xs text-slate-500 mb-3">
          Revoked orgs are deactivated but their slug stays reserved. Reinstate to reactivate, or delete permanently to free up the slug.
        </p>
        {revoked.length > 0 && (
          <div className="bg-white dark:bg-panel rounded-xl border-2 border-red-200 dark:border-red-800/50 shadow-sm overflow-hidden">
            <table className="w-full text-left text-sm">
              <thead className="bg-red-50 dark:bg-red-900/20 text-slate-500 dark:text-slate-400 border-b border-red-200 dark:border-red-800">
                <tr>
                  <th className="px-6 py-4 font-medium">Organization</th>
                  <th className="px-6 py-4 font-medium">Email</th>
                  <th className="px-6 py-4 font-medium">Org ID</th>
                  <th className="px-6 py-4 font-medium">Status</th>
                  <th className="px-6 py-4 font-medium text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-red-100 dark:divide-red-900/40">
                {revoked.map(org => (
                  <tr key={org.uid} className="hover:bg-red-50/60 dark:hover:bg-red-900/10 transition-colors">
                    <td className="px-6 py-4">
                      <div className="flex items-center gap-3">
                        <div className="w-8 h-8 rounded-lg bg-red-100 dark:bg-red-900/30 flex items-center justify-center">
                          <Building2 className="w-4 h-4 text-red-600 dark:text-red-400" />
                        </div>
                        <span className="font-medium text-slate-900 dark:text-slate-100">{org.name}</span>
                      </div>
                    </td>
                    <td className="px-6 py-4 text-slate-600 dark:text-slate-400">{org.email}</td>
                    <td className="px-6 py-4">
                      <code className="text-xs bg-slate-100 dark:bg-slate-800 px-2 py-1 rounded">{org.orgId}</code>
                    </td>
                    <td className="px-6 py-4">
                      <span className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full text-xs font-medium bg-red-100 text-red-700 dark:bg-red-900/30 dark:text-red-400">
                        <XCircle className="w-3 h-3" /> Revoked
                      </span>
                    </td>
                    <td className="px-6 py-4">
                      <div className="flex justify-end items-center gap-3">
                        <button
                          onClick={() => handleReinstate(org)}
                          disabled={isVerifying || isDeletingPermanently}
                          className="inline-flex items-center gap-1.5 text-emerald-600 hover:text-emerald-800 dark:text-emerald-400 dark:hover:text-emerald-300 font-medium text-xs disabled:opacity-50"
                        >
                          <RotateCcw className="w-3.5 h-3.5" /> Reinstate
                        </button>
                        <button
                          onClick={() => handleDeletePermanently(org)}
                          disabled={isVerifying || isDeletingPermanently}
                          className="inline-flex items-center gap-1.5 text-red-500 hover:text-red-700 font-medium text-xs disabled:opacity-50"
                        >
                          <Trash2 className="w-3.5 h-3.5" /> Delete Permanently
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* Add Organization Modal */}
      {showModal && (
        <div className="fixed inset-0 bg-black/50 z-50 flex items-center justify-center backdrop-blur-sm">
          <div className="bg-white dark:bg-panel p-6 rounded-2xl shadow-2xl w-full max-w-md border border-slate-200 dark:border-slate-700 animate-fade-in">
            <div className="flex justify-between items-center mb-6">
              <h3 className="text-lg font-bold dark:text-white">Add Organization</h3>
              <button onClick={() => setShowModal(false)} className="text-slate-400 hover:text-slate-600 dark:hover:text-white">
                <X className="w-5 h-5" />
              </button>
            </div>
            <form onSubmit={handleCreate} className="space-y-4">
              {apiError && (
                <div className="p-3 rounded-lg bg-red-50 dark:bg-red-900/20 border border-red-200 dark:border-red-800 text-sm text-red-700 dark:text-red-400">
                  {apiError}
                </div>
              )}
              <div>
                <label className="block text-sm font-medium mb-1 dark:text-slate-200">Organization Name</label>
                <input
                  type="text"
                  value={orgName}
                  onChange={e => setOrgName(e.target.value)}
                  required
                  placeholder="e.g. Acme University"
                  className="w-full px-4 py-2 rounded-lg border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 dark:text-white focus:ring-2 focus:ring-primary outline-none"
                />
              </div>
              <div>
                <label className="block text-sm font-medium mb-1 dark:text-slate-200">Org ID / Slug</label>
                <input
                  type="text"
                  value={orgSlug}
                  onChange={e => { setOrgSlug(e.target.value); setSlugManuallyEdited(true); }}
                  required
                  placeholder="acme-university"
                  className="w-full px-4 py-2 rounded-lg border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 dark:text-white focus:ring-2 focus:ring-primary outline-none font-mono text-sm"
                />
                <p className="text-xs text-slate-500 mt-1">Auto-generated from name. Edit to customize.</p>
              </div>
              <div>
                <label className="block text-sm font-medium mb-1 dark:text-slate-200">Admin Email</label>
                <input
                  type="email"
                  value={orgEmail}
                  onChange={e => setOrgEmail(e.target.value)}
                  required
                  placeholder="admin@acme.edu"
                  className="w-full px-4 py-2 rounded-lg border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 dark:text-white focus:ring-2 focus:ring-primary outline-none"
                />
                {orgEmail.length > 0 && !EMAIL_RE.test(orgEmail) && (
                  <p className="text-xs text-red-500 mt-1">Invalid email format.</p>
                )}
              </div>
              <button
                type="submit"
                disabled={!canSubmit || createMutation.isPending}
                className="w-full bg-primary hover:bg-blue-700 disabled:bg-blue-400 text-white font-medium py-2 rounded-lg transition-colors"
              >
                {createMutation.isPending ? 'Creating...' : 'Add Organization'}
              </button>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}
