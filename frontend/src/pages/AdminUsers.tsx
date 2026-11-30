import { useState, useRef } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { api } from '../lib/api';
import { getUsers, type UserListItem } from '../api/auth';
import { inviteUser, resendInvite } from '../api/invite';
import { ApiError } from '../api/client';
import { PasswordInput } from '../components/ui/PasswordInput';
import { useOrganizations } from '../hooks/useOrganizations';
import { facultyUsersQueryKey } from '../hooks/useFacultyUsers';
import { UserPlus, Shield, GraduationCap, Users as UsersIcon, Building2, Trash2, Pencil, X, Search, Filter, CheckCircle, Clock, Mail, AlertTriangle } from 'lucide-react';
import type { Role } from '../types';

type ModalMode = 'create' | 'edit' | null;

export function AdminUsers() {
  const queryClient = useQueryClient();
  const [modalMode, setModalMode] = useState<ModalMode>(null);
  const [editingUser, setEditingUser] = useState<UserListItem | null>(null);
  const [filterRole, setFilterRole] = useState<string>('all');
  const [filterOrg, setFilterOrg] = useState<string>('all');
  const [search, setSearch] = useState('');

  // Form state
  const [formName, setFormName] = useState('');
  const [formEmail, setFormEmail] = useState('');
  const [formRole, setFormRole] = useState<Role>('student');
  const [formOrgId, setFormOrgId] = useState('');
  const [formVerified, setFormVerified] = useState(true);
  const [inviteError, setInviteError] = useState('');
  const [inviteSuccess, setInviteSuccess] = useState('');
  const [formPassword, setFormPassword] = useState('');
  const [orgError, setOrgError] = useState('');
  const submittingRef = useRef(false);

  const { data: allUsers, isLoading } = useQuery({
    queryKey: ['admin-all-users'],
    queryFn: () => getUsers()
  });

  const { organizationOptions, isLoading: orgsLoading } = useOrganizations();

  const createMutation = useMutation({
    mutationFn: () => inviteUser({
      email: formEmail,
      name: formName,
      role: formRole,
      orgId: formOrgId || undefined,
      password: formPassword || undefined,
    }),
    onSuccess: (data) => {
      setInviteError('');
      if (data.emailSent === false && !formPassword) {
        setInviteSuccess('');
        setInviteError(`${formEmail} was created, but the invite email could not be delivered (email service not configured). Use "Resend" on the row to retry.`);
      } else {
        const msg = formPassword
          ? `${formEmail} created and activated`
          : `Invite sent to ${formEmail}`;
        setInviteSuccess(msg);
      }
      setFormPassword('');
      queryClient.invalidateQueries({ queryKey: ['admin-all-users'] });
      queryClient.invalidateQueries({ queryKey: facultyUsersQueryKey });
    },
    onError: (err: unknown) => {
      const msg = err instanceof ApiError ? err.message : 'Failed to create user';
      setInviteSuccess('');
      setInviteError(msg);
    },
  });

  const updateMutation = useMutation({
    mutationFn: () => api.updateOrgMember(editingUser!.id, {
      name: formName, role: formRole, orgId: formOrgId || undefined, isVerified: formVerified
    }),
    onSuccess: () => { queryClient.invalidateQueries({ queryKey: ['admin-all-users'] }); queryClient.invalidateQueries({ queryKey: facultyUsersQueryKey }); closeModal(); }
  });

  const deleteMutation = useMutation({
    mutationFn: (uid: string) => api.deleteOrgMember(uid),
    onSuccess: () => { queryClient.invalidateQueries({ queryKey: ['admin-all-users'] }); queryClient.invalidateQueries({ queryKey: facultyUsersQueryKey }); }
  });

  const resendInviteMutation = useMutation({
    mutationFn: async (userId: string) => {
      const controller = new AbortController();
      const timeoutId = setTimeout(() => controller.abort(), 30000);
      try {
        return await resendInvite(userId, { signal: controller.signal });
      } finally {
        clearTimeout(timeoutId);
      }
    },
    onSuccess: (data) => {
      setInviteSuccess(`Invitation sent to ${data.email} (expires ${new Date(data.expiresAt).toLocaleString()})`);
      setInviteError('');
      queryClient.invalidateQueries({ queryKey: ['admin-all-users'] });
    },
    onError: (err: unknown) => {
      if (err instanceof ApiError) {
        if (err.status === 429) {
          const retryAfter = err.response?.headers?.get('Retry-After') || '60';
          setInviteError(`Too many attempts. Try again in ${retryAfter} seconds.`);
        } else {
          setInviteError(err.message);
        }
      } else if (err instanceof DOMException && err.name === 'AbortError') {
        setInviteError('Request timed out. Please try again.');
      } else {
        setInviteError('Failed to resend invite. Please try again.');
      }
      setInviteSuccess('');
    },
    onSettled: () => {
      // Ensure loading state is reset
    },
  });

  function openCreate() {
    setFormName(''); setFormEmail(''); setFormRole('student'); setFormOrgId(''); setFormVerified(true); setFormPassword('');
    setInviteError(''); setInviteSuccess(''); setOrgError('');
    setEditingUser(null); setModalMode('create');
  }

  function openEdit(u: UserListItem) {
    setFormName(u.name || ''); setFormEmail(u.email); setFormRole(u.role as Role); setFormOrgId(u.orgId || ''); setFormVerified(u.isActive);
    setInviteError(''); setInviteSuccess(''); setOrgError('');
    setEditingUser(u); setModalMode('edit');
  }

  function closeModal() {
    setModalMode(null); setEditingUser(null);
  }

  if (isLoading) {
    return <div className="animate-spin w-8 h-8 border-4 border-primary border-t-transparent rounded-full mx-auto mt-20"></div>;
  }

  // Unique orgIds for filter dropdown
  const orgIds = [...new Set((allUsers || []).map(u => u.orgId).filter(Boolean))] as string[];

  // Apply filters
  let filtered = allUsers || [];
  if (filterRole !== 'all') filtered = filtered.filter(u => u.role === filterRole);
  if (filterOrg !== 'all') filtered = filtered.filter(u => u.orgId === filterOrg);
  if (search) {
    const q = search.toLowerCase();
    filtered = filtered.filter(u => (u.name || '').toLowerCase().includes(q) || u.email.toLowerCase().includes(q));
  }

  // Org assignment comes from the live verified/active org list. A stored orgId
  // that isn't in that list (revoked, deleted, or just mistyped) is stale.
  const orgIsValid = !formOrgId || organizationOptions.some(o => o.orgId === formOrgId);
  const staleOrg = !orgsLoading && modalMode === 'edit' && formOrgId && !orgIsValid;

  const getRoleIcon = (role: string) => {
    switch (role) {
      case 'admin': return <Shield className="w-4 h-4 text-purple-500" />;
      case 'organization': return <Building2 className="w-4 h-4 text-indigo-500" />;
      case 'mentor': return <GraduationCap className="w-4 h-4 text-blue-500" />;
      default: return <UsersIcon className="w-4 h-4 text-emerald-500" />;
    }
  };

  const getRoleBadgeColor = (role: string) => {
    switch (role) {
      case 'admin': return 'bg-purple-100 text-purple-700 dark:bg-purple-900/30 dark:text-purple-400 border-purple-200 dark:border-purple-800';
      case 'organization': return 'bg-indigo-100 text-indigo-700 dark:bg-indigo-900/30 dark:text-indigo-400 border-indigo-200 dark:border-indigo-800';
      case 'mentor': return 'bg-blue-100 text-blue-700 dark:bg-blue-900/30 dark:text-blue-400 border-blue-200 dark:border-blue-800';
      default: return 'bg-emerald-100 text-emerald-700 dark:bg-emerald-900/30 dark:text-emerald-400 border-emerald-200 dark:border-emerald-800';
    }
  };

  return (
    <>
    <div className="space-y-6 animate-fade-in max-w-6xl mx-auto">
      {/* Header */}
      <div className="flex justify-between items-center">
        <div>
          <h2 className="text-2xl font-bold dark:text-white">All Users</h2>
          <p className="text-sm text-slate-500">Platform-wide user management · {filtered.length} users</p>
        </div>
        <button onClick={openCreate} className="bg-primary hover:bg-blue-700 text-white px-4 py-2 rounded-lg text-sm font-medium transition-colors flex items-center gap-2 shadow-sm">
          <UserPlus className="w-4 h-4" /> Add User
        </button>
      </div>

      {/* Page-level invite feedback (visible from the table, e.g. Resend results) */}
      {inviteSuccess && (
        <div className="p-3 rounded-lg bg-emerald-50 dark:bg-emerald-900/30 border border-emerald-200 dark:border-emerald-800 text-emerald-600 dark:text-emerald-400 flex items-center gap-2 text-sm">
          <CheckCircle className="w-4 h-4 flex-shrink-0" />
          <span>{inviteSuccess}</span>
        </div>
      )}

      {inviteError && (
        <div className="p-3 rounded-lg bg-red-50 dark:bg-red-900/30 border border-red-200 dark:border-red-800 text-red-600 dark:text-red-400 text-sm">
          {inviteError}
        </div>
      )}

      {/* Filters Bar */}
      <div className="flex flex-wrap gap-3 items-center">
        <div className="relative flex-1 min-w-[200px] max-w-md">
          <Search className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-slate-400" />
          <input type="text" placeholder="Search by name or email..." value={search} onChange={e => setSearch(e.target.value)}
            className="w-full pl-10 pr-4 py-2 rounded-lg border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 dark:text-white focus:ring-2 focus:ring-primary outline-none text-sm" />
        </div>
        <div className="flex items-center gap-2">
          <Filter className="w-4 h-4 text-slate-400" />
          <select value={filterRole} onChange={e => setFilterRole(e.target.value)}
            className="px-3 py-2 rounded-lg border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 dark:text-white text-sm outline-none">
            <option value="all">All Roles</option>
            <option value="admin">Admin</option>
            <option value="organization">Organization</option>
            <option value="mentor">Mentor</option>
            <option value="student">Student</option>
          </select>
          <select value={filterOrg} onChange={e => setFilterOrg(e.target.value)}
            className="px-3 py-2 rounded-lg border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 dark:text-white text-sm outline-none">
            <option value="all">All Organizations</option>
            {orgIds.map(id => <option key={id} value={id}>{id}</option>)}
          </select>
        </div>
      </div>

      {/* Users Table */}
      <div className="bg-white dark:bg-panel rounded-xl border border-slate-200 dark:border-slate-800 shadow-sm overflow-hidden">
        <table className="w-full text-left text-sm">
          <thead className="bg-slate-50 dark:bg-slate-800/50 text-slate-500 border-b border-slate-200 dark:border-slate-800">
            <tr>
              <th className="px-6 py-4 font-medium">Name</th>
              <th className="px-6 py-4 font-medium">Email</th>
              <th className="px-6 py-4 font-medium">Role</th>
              <th className="px-6 py-4 font-medium">Organization</th>
              <th className="px-6 py-4 font-medium">Status</th>
              <th className="px-6 py-4 font-medium text-right">Actions</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-200 dark:divide-slate-800">
            {filtered.length === 0 ? (
              <tr><td colSpan={6} className="px-6 py-8 text-center text-slate-500">No users match your filters.</td></tr>
            ) : (
              filtered.map(u => (
                <tr key={u.id} className="hover:bg-slate-50 dark:hover:bg-slate-800/30 transition-colors">
                  <td className="px-6 py-4">
                    <div className="flex items-center gap-3">
                      <div className="w-8 h-8 rounded-full bg-slate-200 dark:bg-slate-700 flex items-center justify-center font-bold text-slate-600 dark:text-slate-300 text-xs">
                        {(u.name || '?').charAt(0)}
                      </div>
                      <span className="font-medium text-slate-900 dark:text-slate-100">{u.name || '(no name)'}</span>
                    </div>
                  </td>
                  <td className="px-6 py-4 text-slate-600 dark:text-slate-400">{u.email}</td>
                  <td className="px-6 py-4">
                    <span className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs font-medium border capitalize ${getRoleBadgeColor(u.role)}`}>
                      {getRoleIcon(u.role)} {u.role}
                    </span>
                  </td>
                  <td className="px-6 py-4">
                    {u.orgId ? <code className="text-xs bg-slate-100 dark:bg-slate-800 px-2 py-1 rounded">{u.orgId}</code> : <span className="text-slate-400">—</span>}
                  </td>
                  <td className="px-6 py-4">
                    {u.isActive ? (
                      <span className="text-xs font-medium text-emerald-600 bg-emerald-100 dark:bg-emerald-900/30 dark:text-emerald-400 px-2 py-1 rounded-full">Active</span>
                    ) : (
                      <span className="inline-flex items-center gap-1 text-xs font-medium text-amber-600 bg-amber-100 dark:bg-amber-900/30 dark:text-amber-400 px-2 py-1 rounded-full">
                        <Clock className="w-3 h-3" /> Pending Invite
                      </span>
                    )}
                  </td>
                  <td className="px-6 py-4 text-right">
                    <div className="flex items-center justify-end gap-2">
                      {!u.isActive && (
                        <button
                          onClick={() => resendInviteMutation.mutate(u.id)}
                          disabled={resendInviteMutation.isPending}
                          className="text-amber-600 hover:text-amber-700 text-xs font-medium inline-flex items-center gap-1 disabled:opacity-50"
                          title="Resend invite email"
                        >
                          <Mail className="w-3 h-3" /> {resendInviteMutation.isPending ? 'Sending...' : 'Resend'}
                        </button>
                      )}
                      <button onClick={() => openEdit(u)} className="text-primary hover:text-blue-700 text-xs font-medium inline-flex items-center gap-1">
                        <Pencil className="w-3 h-3" /> Edit
                      </button>
                      <button onClick={() => { if (confirm(`Delete ${u.name || u.email}?`)) deleteMutation.mutate(u.id); }}
                        className="text-red-500 hover:text-red-700 text-xs font-medium inline-flex items-center gap-1">
                        <Trash2 className="w-3 h-3" /> Delete
                      </button>
                    </div>
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
    </div>

      {/* Create / Edit Modal */}
      {modalMode && (
        <div className="fixed inset-0 bg-black/50 z-50 flex items-center justify-center backdrop-blur-sm">
          <div className="bg-white dark:bg-panel p-6 rounded-2xl shadow-2xl w-full max-w-md border border-slate-200 dark:border-slate-700 animate-fade-in">
            <div className="flex justify-between items-center mb-6">
              <h3 className="text-lg font-bold dark:text-white">{modalMode === 'create' ? 'Invite New User' : 'Edit User'}</h3>
              <button onClick={closeModal} className="text-slate-400 hover:text-slate-600 dark:hover:text-white"><X className="w-5 h-5" /></button>
            </div>

            {inviteSuccess && (
              <div className="mb-4 p-3 bg-emerald-50 dark:bg-emerald-900/30 border border-emerald-200 dark:border-emerald-800 text-emerald-600 dark:text-emerald-400 rounded-lg flex items-center gap-2 text-sm">
                <CheckCircle className="w-4 h-4 flex-shrink-0" />
                <span>{inviteSuccess}</span>
              </div>
            )}

            {inviteError && (
              <div className="mb-4 p-3 bg-red-50 dark:bg-red-900/30 border border-red-200 dark:border-red-800 text-red-600 dark:text-red-400 rounded-lg text-sm">
                {inviteError}
              </div>
            )}

            <form onSubmit={e => { e.preventDefault(); if (submittingRef.current || createMutation.isPending || updateMutation.isPending) return; if (formOrgId && !orgsLoading && !orgIsValid) { setOrgError(`Organization '${formOrgId}' is no longer valid. Please reassign or set to None.`); return; } submittingRef.current = true; (modalMode === 'create' ? createMutation : updateMutation).mutate(undefined, { onSettled: () => { submittingRef.current = false; } }); }} className="space-y-4">
              <div>
                <label className="block text-sm font-medium mb-1 dark:text-slate-200">Full Name</label>
                <input type="text" value={formName} onChange={e => setFormName(e.target.value)} required
                  className="w-full px-4 py-2 rounded-lg border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 dark:text-white focus:ring-2 focus:ring-primary outline-none" />
              </div>
              <div>
                <label className="block text-sm font-medium mb-1 dark:text-slate-200">Email</label>
                <input type="email" value={formEmail} onChange={e => setFormEmail(e.target.value)} required disabled={modalMode === 'edit'}
                  className="w-full px-4 py-2 rounded-lg border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 dark:text-white focus:ring-2 focus:ring-primary outline-none disabled:opacity-50" />
              </div>
              <div>
                <label className="block text-sm font-medium mb-1 dark:text-slate-200">Role</label>
                <select value={formRole} onChange={e => setFormRole(e.target.value as Role)}
                  className="w-full px-4 py-2 rounded-lg border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 dark:text-white focus:ring-2 focus:ring-primary outline-none">
                  <option value="admin">Admin</option>
                  <option value="organization">Organization</option>
                  <option value="mentor">Mentor</option>
                  <option value="student">Student</option>
                </select>
              </div>
              <div>
                <label className="block text-sm font-medium mb-1 dark:text-slate-200">Organization</label>
                <select
                  value={orgIsValid ? formOrgId : ''}
                  onChange={e => { setFormOrgId(e.target.value); setOrgError(''); }}
                  className={`w-full px-4 py-2 rounded-lg border bg-white dark:bg-slate-800 dark:text-white focus:ring-2 focus:ring-primary outline-none ${staleOrg || orgError ? 'border-red-400 dark:border-red-600' : 'border-slate-300 dark:border-slate-600'}`}
                >
                  <option value="">None / Admin</option>
                  {organizationOptions.map(o => (
                    <option key={o.orgId} value={o.orgId}>{o.name} ({o.orgId})</option>
                  ))}
                </select>
                {staleOrg && (
                  <p className="text-xs text-red-500 mt-1 flex items-center gap-1">
                    <AlertTriangle className="w-3.5 h-3.5 flex-shrink-0" />
                    Current organization '{formOrgId}' is no longer valid. Please reassign.
                  </p>
                )}
                {orgError && <p className="text-xs text-red-500 mt-1 flex items-center gap-1"><AlertTriangle className="w-3.5 h-3.5 flex-shrink-0" /> {orgError}</p>}
              </div>
              {modalMode === 'create' && (
                <div>
                  <label className="block text-sm font-medium mb-1 dark:text-slate-200">Password <span className="text-slate-400 font-normal">(optional)</span></label>
                  <PasswordInput value={formPassword} onChange={e => setFormPassword(e.target.value)} placeholder="Leave blank to send invite email" />
                  <p className="text-xs text-slate-400 mt-1">If set, the user is created active immediately. Otherwise an email invite is sent.</p>
                </div>
              )}
              {modalMode === 'edit' && (
                <div className="flex items-center gap-3">
                  <input type="checkbox" id="verified" checked={formVerified} onChange={e => setFormVerified(e.target.checked)} className="w-4 h-4 rounded" />
                  <label htmlFor="verified" className="text-sm font-medium dark:text-slate-200">Verified / Active</label>
                </div>
              )}
              <button type="submit" disabled={createMutation.isPending || updateMutation.isPending}
                className="w-full bg-primary hover:bg-blue-700 disabled:bg-blue-400 text-white font-medium py-2 rounded-lg transition-colors">
                {(createMutation.isPending || updateMutation.isPending) ? 'Saving...' : modalMode === 'create' ? (formPassword ? 'Create User' : 'Send Invite') : 'Save Changes'}
              </button>
            </form>
          </div>
        </div>
      )}
    </>
  );
}
