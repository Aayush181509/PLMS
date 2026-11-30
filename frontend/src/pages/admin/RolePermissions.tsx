import { useState } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { Shield, RotateCcw, Save, X, ChevronRight, Check, AlertTriangle } from 'lucide-react';
import {
  getPermissionModules,
  getRoles,
  getRole,
  updateRole,
  resetRole,
} from '../../api/admin';
import { ApiError } from '../../api/client';

const ROLE_LABELS: Record<string, string> = {
  admin: 'Admin',
  organization: 'Organization',
  mentor: 'Mentor',
  faculty: 'Faculty',
  student: 'Student',
};

export function RolePermissions() {
  const queryClient = useQueryClient();
  const [editingRole, setEditingRole] = useState<string | null>(null);
  const [error, setError] = useState('');

  const { data: modules, isLoading: modulesLoading } = useQuery({
    queryKey: ['admin-permission-modules'],
    queryFn: getPermissionModules,
  });

  const { data: roles, isLoading: rolesLoading } = useQuery({
    queryKey: ['admin-roles'],
    queryFn: getRoles,
  });

  const { data: roleDetail, isLoading: detailLoading } = useQuery({
    queryKey: ['admin-role-detail', editingRole],
    queryFn: () => getRole(editingRole!),
    enabled: !!editingRole,
  });

  const [localPerms, setLocalPerms] = useState<Set<string>>(new Set());
  const [isDirty, setIsDirty] = useState(false);

  // Sync local state when detail loads
  const detailRef = roleDetail;

  if (detailRef && !isDirty && localPerms.size === 0 && detailRef.permissions.length > 0) {
    setLocalPerms(new Set(detailRef.permissions));
  }

  const saveMutation = useMutation({
    mutationFn: () => updateRole(editingRole!, Array.from(localPerms)),
    onSuccess: () => {
      setError('');
      queryClient.invalidateQueries({ queryKey: ['admin-roles'] });
      queryClient.invalidateQueries({ queryKey: ['admin-role-detail', editingRole] });
      setIsDirty(false);
    },
    onError: (err: unknown) => {
      setError(err instanceof ApiError ? err.message : 'Failed to save');
    },
  });

  const resetMutation = useMutation({
    mutationFn: () => resetRole(editingRole!),
    onSuccess: (data) => {
      setError('');
      setLocalPerms(new Set(data.permissions));
      setIsDirty(false);
      queryClient.invalidateQueries({ queryKey: ['admin-roles'] });
      queryClient.invalidateQueries({ queryKey: ['admin-role-detail', editingRole] });
    },
    onError: (err: unknown) => {
      setError(err instanceof ApiError ? err.message : 'Failed to reset');
    },
  });

  function openEditor(role: string) {
    setEditingRole(role);
    setLocalPerms(new Set());
    setIsDirty(false);
    setError('');
  }

  function togglePerm(perm: string) {
    setLocalPerms(prev => {
      const next = new Set(prev);
      if (next.has(perm)) {
        next.delete(perm);
      } else {
        next.add(perm);
      }
      return next;
    });
    setIsDirty(true);
  }

  function toggleModule(_module: string, perms: string[]) {
    setLocalPerms(prev => {
      const next = new Set(prev);
      const allPresent = perms.every(p => next.has(p));
      if (allPresent) {
        perms.forEach(p => next.delete(p));
      } else {
        perms.forEach(p => next.add(p));
      }
      return next;
    });
    setIsDirty(true);
  }

  if (rolesLoading || modulesLoading) {
    return <div className="animate-spin w-8 h-8 border-4 border-primary border-t-transparent rounded-full mx-auto mt-20" />;
  }

  return (
    <div className="space-y-6 animate-fade-in max-w-6xl mx-auto">
      {/* Header */}
      <div>
        <h2 className="text-2xl font-bold dark:text-white">Role Permissions</h2>
        <p className="text-sm text-slate-500">Manage what each role can do across the platform</p>
      </div>

      {/* Roles Table */}
      <div className="bg-white dark:bg-panel rounded-xl border border-slate-200 dark:border-slate-800 shadow-sm overflow-hidden">
        <table className="w-full text-left text-sm">
          <thead className="bg-slate-50 dark:bg-slate-800/50 text-slate-500 border-b border-slate-200 dark:border-slate-800">
            <tr>
              <th className="px-6 py-4 font-medium">Role</th>
              <th className="px-6 py-4 font-medium">Permissions</th>
              <th className="px-6 py-4 font-medium">Status</th>
              <th className="px-6 py-4 font-medium text-right">Actions</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-200 dark:divide-slate-800">
            {(roles || []).map(r => (
              <tr key={r.role} className="hover:bg-slate-50 dark:hover:bg-slate-800/30 transition-colors">
                <td className="px-6 py-4">
                  <div className="flex items-center gap-3">
                    <div className="w-8 h-8 rounded-lg bg-slate-100 dark:bg-slate-800 flex items-center justify-center">
                      <Shield className="w-4 h-4 text-slate-500" />
                    </div>
                    <span className="font-semibold dark:text-white">{ROLE_LABELS[r.role] || r.role}</span>
                  </div>
                </td>
                <td className="px-6 py-4">
                  <span className="text-slate-600 dark:text-slate-300">{r.permissions.length} permissions</span>
                </td>
                <td className="px-6 py-4">
                  {r.isOverridden ? (
                    <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-xs font-medium bg-amber-100 text-amber-700 dark:bg-amber-900/30 dark:text-amber-400 border border-amber-200 dark:border-amber-800">
                      <AlertTriangle className="w-3 h-3" /> Overridden
                    </span>
                  ) : (
                    <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-xs font-medium bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-400 border border-slate-200 dark:border-slate-700">
                      Default
                    </span>
                  )}
                </td>
                <td className="px-6 py-4 text-right">
                  <button onClick={() => openEditor(r.role)}
                    className="inline-flex items-center gap-1 px-3 py-2 text-sm font-medium text-primary hover:bg-primary/10 rounded-lg transition-colors">
                    Configure <ChevronRight className="w-4 h-4" />
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {/* Permission Editor Modal */}
      {editingRole && (
        <div className="fixed inset-0 bg-black/50 z-50 flex items-center justify-center backdrop-blur-sm p-4">
          <div className="bg-white dark:bg-panel rounded-2xl shadow-2xl w-full max-w-3xl max-h-[85vh] flex flex-col border border-slate-200 dark:border-slate-700 animate-fade-in">
            {/* Modal Header */}
            <div className="flex items-center justify-between px-6 py-4 border-b border-slate-200 dark:border-slate-700">
              <div>
                <h3 className="text-lg font-bold dark:text-white">
                  {ROLE_LABELS[editingRole] || editingRole} Permissions
                </h3>
                <p className="text-xs text-slate-500 mt-0.5">
                  {localPerms.size} of 49 permissions enabled
                  {isDirty && <span className="text-amber-500 ml-2">(unsaved changes)</span>}
                </p>
              </div>
              <button onClick={() => setEditingRole(null)} className="text-slate-400 hover:text-slate-600 dark:hover:text-white">
                <X className="w-5 h-5" />
              </button>
            </div>

            {/* Error */}
            {error && (
              <div className="mx-6 mt-4 p-3 bg-red-50 dark:bg-red-900/30 border border-red-200 dark:border-red-800 text-red-600 dark:text-red-400 rounded-lg text-sm">
                {error}
              </div>
            )}

            {/* Permission Groups */}
            <div className="flex-1 overflow-y-auto px-6 py-4 space-y-6">
              {detailLoading ? (
                <div className="animate-spin w-6 h-6 border-4 border-primary border-t-transparent rounded-full mx-auto" />
              ) : (
                (modules || []).map(mod => {
                  const allChecked = mod.permissions.every(p => localPerms.has(p));
                  const someChecked = mod.permissions.some(p => localPerms.has(p));
                  return (
                    <div key={mod.module}>
                      <button
                        onClick={() => toggleModule(mod.module, mod.permissions)}
                        className="flex items-center gap-2 mb-2 group"
                      >
                        <div className={`w-4 h-4 rounded border-2 flex items-center justify-center transition-colors ${
                          allChecked
                            ? 'bg-primary border-primary text-white'
                            : someChecked
                            ? 'bg-primary/20 border-primary text-primary'
                            : 'border-slate-300 dark:border-slate-600'
                        }`}>
                          {allChecked && <Check className="w-3 h-3" />}
                          {someChecked && !allChecked && <div className="w-2 h-0.5 bg-primary rounded" />}
                        </div>
                        <span className="text-sm font-semibold text-slate-700 dark:text-slate-200 uppercase tracking-wide group-hover:text-primary transition-colors">
                          {mod.module}
                        </span>
                      </button>
                      <div className="grid grid-cols-2 gap-1 ml-6">
                        {mod.permissions.map(perm => (
                          <button
                            key={perm}
                            onClick={() => togglePerm(perm)}
                            className={`flex items-center gap-2 px-3 py-1.5 rounded-lg text-sm text-left transition-colors ${
                              localPerms.has(perm)
                                ? 'bg-primary/10 text-primary'
                                : 'text-slate-500 hover:bg-slate-100 dark:hover:bg-slate-800'
                            }`}
                          >
                            <div className={`w-3.5 h-3.5 rounded border flex-shrink-0 flex items-center justify-center ${
                              localPerms.has(perm)
                                ? 'bg-primary border-primary text-white'
                                : 'border-slate-300 dark:border-slate-600'
                            }`}>
                              {localPerms.has(perm) && <Check className="w-2.5 h-2.5" />}
                            </div>
                            <span className="truncate">{perm.split('.')[1]}</span>
                          </button>
                        ))}
                      </div>
                    </div>
                  );
                })
              )}
            </div>

            {/* Modal Footer */}
            <div className="flex items-center justify-between px-6 py-4 border-t border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800/30 rounded-b-2xl">
              <button
                onClick={() => resetMutation.mutate()}
                disabled={resetMutation.isPending}
                className="inline-flex items-center gap-2 px-4 py-2 text-sm font-medium text-red-600 hover:bg-red-50 dark:hover:bg-red-900/20 rounded-lg transition-colors disabled:opacity-50"
              >
                <RotateCcw className="w-4 h-4" />
                {resetMutation.isPending ? 'Resetting...' : 'Reset to Defaults'}
              </button>
              <div className="flex items-center gap-3">
                <button onClick={() => setEditingRole(null)}
                  className="px-4 py-2 text-sm font-medium text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800 rounded-lg transition-colors">
                  Cancel
                </button>
                <button
                  onClick={() => saveMutation.mutate()}
                  disabled={!isDirty || saveMutation.isPending}
                  className="inline-flex items-center gap-2 px-4 py-2 text-sm font-medium bg-primary hover:bg-blue-700 disabled:bg-blue-400 text-white rounded-lg transition-colors"
                >
                  <Save className="w-4 h-4" />
                  {saveMutation.isPending ? 'Saving...' : 'Save Changes'}
                </button>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
