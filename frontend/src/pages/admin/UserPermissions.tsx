import { useState, useEffect } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { Save, RotateCcw, Check, Search, Shield } from 'lucide-react';
import { getUsers } from '../../api/auth';
import { getPermissionModules, getUserPermissions, updateUserPermissions } from '../../api/admin';
import { ApiError } from '../../api/client';

export function UserPermissions() {
  const queryClient = useQueryClient();
  const [search, setSearch] = useState('');
  const [selectedUser, setSelectedUser] = useState<string | null>(null);
  const [error, setError] = useState('');

  const { data: users, isLoading: usersLoading } = useQuery({
    queryKey: ['admin-all-users'],
    queryFn: getUsers,
  });

  const { data: modules, isLoading: modulesLoading } = useQuery({
    queryKey: ['admin-permission-modules'],
    queryFn: getPermissionModules,
  });

  const { data: userPerm, isLoading: permLoading } = useQuery({
    queryKey: ['admin-user-perms', selectedUser],
    queryFn: () => getUserPermissions(selectedUser!),
    enabled: !!selectedUser,
  });

  const [localGranted, setLocalGranted] = useState<Set<string>>(new Set());
  const [localRevoked, setLocalRevoked] = useState<Set<string>>(new Set());
  const [isDirty, setIsDirty] = useState(false);

  // Sync local state when userPerm loads
  useEffect(() => {
    if (userPerm && !isDirty) {
      setLocalGranted(new Set(userPerm.granted));
      setLocalRevoked(new Set(userPerm.revoked));
    }
  }, [userPerm, isDirty]);

  const saveMutation = useMutation({
    mutationFn: () => updateUserPermissions(selectedUser!, Array.from(localGranted), Array.from(localRevoked)),
    onSuccess: () => {
      setError('');
      setIsDirty(false);
      queryClient.invalidateQueries({ queryKey: ['admin-user-perms', selectedUser] });
    },
    onError: (err: unknown) => {
      setError(err instanceof ApiError ? err.message : 'Failed to save');
    },
  });

  function selectUser(userId: string) {
    setSelectedUser(userId);
    setLocalGranted(new Set());
    setLocalRevoked(new Set());
    setIsDirty(false);
    setError('');
  }

  function togglePerm(perm: string, roleHasIt: boolean) {
    setLocalGranted(prev => {
      const next = new Set(prev);
      if (next.has(perm)) {
        next.delete(perm);
      } else {
        next.add(perm);
      }
      return next;
    });
    setLocalRevoked(prev => {
      const next = new Set(prev);
      if (roleHasIt && !localGranted.has(perm)) {
        // This perm is in the role defaults; first click revokes it
        if (!next.has(perm)) {
          next.add(perm);
        } else {
          next.delete(perm);
        }
      } else if (roleHasIt && localGranted.has(perm)) {
        // Was explicitly granted back; undo both
        next.delete(perm);
      } else {
        // Not in role defaults; toggle grant
        next.delete(perm);
      }
      return next;
    });
    setIsDirty(true);
  }

  function resetOverrides() {
    setLocalGranted(new Set());
    setLocalRevoked(new Set());
    setIsDirty(true);
  }

  const filtered = (users || []).filter(u => {
    if (!search) return true;
    const q = search.toLowerCase();
    return (u.name || '').toLowerCase().includes(q) || u.email.toLowerCase().includes(q);
  });

  if (usersLoading || modulesLoading) {
    return <div className="animate-spin w-8 h-8 border-4 border-primary border-t-transparent rounded-full mx-auto mt-20" />;
  }

  return (
    <div className="space-y-6 animate-fade-in max-w-6xl mx-auto">
      {/* Header */}
      <div>
        <h2 className="text-2xl font-bold dark:text-white">User Permissions</h2>
        <p className="text-sm text-slate-500">Override individual user permissions on top of their role defaults</p>
      </div>

      <div className="flex gap-6">
        {/* User List Panel */}
        <div className="w-80 flex-shrink-0">
          <div className="bg-white dark:bg-panel rounded-xl border border-slate-200 dark:border-slate-800 shadow-sm overflow-hidden">
            <div className="p-3 border-b border-slate-200 dark:border-slate-800">
              <div className="relative">
                <Search className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-slate-400" />
                <input type="text" placeholder="Search users..." value={search} onChange={e => setSearch(e.target.value)}
                  className="w-full pl-9 pr-3 py-2 rounded-lg border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 dark:text-white text-sm focus:ring-2 focus:ring-primary outline-none" />
              </div>
            </div>
            <div className="max-h-[60vh] overflow-y-auto divide-y divide-slate-100 dark:divide-slate-800">
              {filtered.length === 0 && (
                <div className="p-4 text-center text-sm text-slate-500">No users found.</div>
              )}
              {filtered.map(u => (
                <button
                  key={u.id}
                  onClick={() => selectUser(u.id)}
                  className={`w-full text-left px-4 py-3 flex items-center gap-3 transition-colors ${
                    selectedUser === u.id
                      ? 'bg-primary/10'
                      : 'hover:bg-slate-50 dark:hover:bg-slate-800/50'
                  }`}
                >
                  <div className="w-8 h-8 rounded-full bg-slate-200 dark:bg-slate-700 flex items-center justify-center text-xs font-bold text-slate-600 dark:text-slate-300 flex-shrink-0">
                    {(u.name || u.email).charAt(0).toUpperCase()}
                  </div>
                  <div className="min-w-0">
                    <p className="text-sm font-medium dark:text-white truncate">{u.name || u.email}</p>
                    <p className="text-xs text-slate-500 truncate">{u.email}</p>
                  </div>
                </button>
              ))}
            </div>
          </div>
        </div>

        {/* Permission Editor Panel */}
        <div className="flex-1 min-w-0">
          {!selectedUser ? (
            <div className="bg-white dark:bg-panel rounded-xl border border-slate-200 dark:border-slate-800 shadow-sm p-12 text-center">
              <Shield className="w-12 h-12 text-slate-300 dark:text-slate-600 mx-auto mb-3" />
              <p className="text-slate-500">Select a user to manage their permissions</p>
            </div>
          ) : permLoading ? (
            <div className="bg-white dark:bg-panel rounded-xl border border-slate-200 dark:border-slate-800 shadow-sm p-12 text-center">
              <div className="animate-spin w-6 h-6 border-4 border-primary border-t-transparent rounded-full mx-auto" />
            </div>
          ) : userPerm ? (
            <div className="bg-white dark:bg-panel rounded-xl border border-slate-200 dark:border-slate-800 shadow-sm overflow-hidden">
              {/* User Info Header */}
              <div className="px-6 py-4 border-b border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-800/30">
                <div className="flex items-center justify-between">
                  <div>
                    <h3 className="font-bold dark:text-white">{userPerm.name || userPerm.email}</h3>
                    <p className="text-xs text-slate-500">{userPerm.email} · Role: <span className="font-medium capitalize">{userPerm.role}</span></p>
                  </div>
                  <div className="flex items-center gap-2">
                    {isDirty && (
                      <button onClick={resetOverrides}
                        className="inline-flex items-center gap-1 px-3 py-1.5 text-sm text-red-600 hover:bg-red-50 dark:hover:bg-red-900/20 rounded-lg transition-colors">
                        <RotateCcw className="w-3.5 h-3.5" /> Clear Overrides
                      </button>
                    )}
                    <button
                      onClick={() => saveMutation.mutate()}
                      disabled={!isDirty || saveMutation.isPending}
                      className="inline-flex items-center gap-1 px-3 py-1.5 text-sm font-medium bg-primary hover:bg-blue-700 disabled:bg-blue-400 text-white rounded-lg transition-colors"
                    >
                      <Save className="w-3.5 h-3.5" />
                      {saveMutation.isPending ? 'Saving...' : 'Save'}
                    </button>
                  </div>
                </div>
                {isDirty && <p className="text-xs text-amber-500 mt-1">Unsaved changes</p>}
                {error && <p className="text-xs text-red-500 mt-1">{error}</p>}
              </div>

              {/* Permissions Grid */}
              <div className="p-6 space-y-6 max-h-[55vh] overflow-y-auto">
                {(modules || []).map(mod => {
                  const rolePerms = new Set(userPerm.rolePermissions);
                  return (
                    <div key={mod.module}>
                      <h4 className="text-xs font-semibold text-slate-500 uppercase tracking-wide mb-2">{mod.module}</h4>
                      <div className="grid grid-cols-2 gap-1">
                        {mod.permissions.map(perm => {
                          const inRole = rolePerms.has(perm);
                          const isGranted = localGranted.has(perm);
                          const isRevoked = localRevoked.has(perm);

                          // Determine visual state
                          let active = inRole && !isRevoked;
                          let badge: string | null = null;
                          if (isGranted && !inRole) {
                            badge = 'granted';
                          } else if (isRevoked && inRole) {
                            badge = 'revoked';
                          }

                          return (
                            <button
                              key={perm}
                              onClick={() => togglePerm(perm, inRole)}
                              className={`flex items-center gap-2 px-3 py-1.5 rounded-lg text-sm text-left transition-colors ${
                                active
                                  ? 'bg-primary/10 text-primary'
                                  : 'text-slate-400 hover:bg-slate-100 dark:hover:bg-slate-800'
                              }`}
                            >
                              <div className={`w-3.5 h-3.5 rounded border flex-shrink-0 flex items-center justify-center ${
                                active
                                  ? 'bg-primary border-primary text-white'
                                  : 'border-slate-300 dark:border-slate-600'
                              }`}>
                                {active && <Check className="w-2.5 h-2.5" />}
                              </div>
                              <span className="truncate">{perm.split('.')[1]}</span>
                              {badge && (
                                <span className={`text-[10px] px-1 py-0 rounded font-medium ${
                                  badge === 'granted' ? 'bg-green-100 text-green-700 dark:bg-green-900/30 dark:text-green-400' : 'bg-red-100 text-red-700 dark:bg-red-900/30 dark:text-red-400'
                                }`}>
                                  {badge}
                                </span>
                              )}
                            </button>
                          );
                        })}
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>
          ) : null}
        </div>
      </div>
    </div>
  );
}
