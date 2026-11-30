import { useState } from 'react';
import { createPortal } from 'react-dom';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { api } from '../lib/api';
import { useAuthStore } from '../store/authStore';
import { useOrganizations } from '../hooks/useOrganizations';
import { facultyUsersQueryKey } from '../hooks/useFacultyUsers';
import { UserPlus, GraduationCap, Users as UsersIcon, Trash2, Pencil, X, Search, Filter, Upload, Download, Plus, CheckCircle2, XCircle, AlertTriangle } from 'lucide-react';
import type { UserProfile, InviteBatchPayload, InviteBatchResult } from '../types';

const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
const ALL_ROLES = ['admin', 'organization', 'mentor', 'student', 'faculty'] as const;

let rowSeq = 0;
function newRow(orgId: string, role = 'student'): InviteRow {
  rowSeq += 1;
  return { id: `row-${rowSeq}`, name: '', email: '', role, orgId };
}

interface InviteRow {
  id: string;
  name: string;
  email: string;
  role: string;
  orgId: string;
  orgError?: string;
}

interface FailedRow {
  row: InviteRow;
  error: string;
}

function splitCsvLine(line: string): string[] {
  const result: string[] = [];
  let current = '';
  let inQuotes = false;
  for (let i = 0; i < line.length; i++) {
    const ch = line[i];
    if (inQuotes) {
      if (ch === '"') {
        if (line[i + 1] === '"') { current += '"'; i += 1; }
        else inQuotes = false;
      } else {
        current += ch;
      }
    } else if (ch === '"') {
      inQuotes = true;
    } else if (ch === ',') {
      result.push(current); current = '';
    } else {
      current += ch;
    }
  }
  result.push(current);
  return result;
}

function AddUsersModal({
  isAdmin,
  orgId,
  orgOptions,
  onClose,
  onDone,
}: {
  isAdmin: boolean;
  orgId: string;
  orgOptions: { orgId: string; name: string }[];
  onClose: () => void;
  onDone: () => void;
}) {
  const assignableRoles: string[] = isAdmin ? [...ALL_ROLES] : ['faculty', 'mentor', 'student'];
  const defaultOrg = orgOptions[0]?.orgId || '';

  const [tab, setTab] = useState<'manual' | 'csv'>('manual');
  const [rows, setRows] = useState<InviteRow[]>(() => [newRow(isAdmin ? defaultOrg : orgId)]);
  const [csvRows, setCsvRows] = useState<InviteRow[]>([]);
  const [csvError, setCsvError] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [summary, setSummary] = useState<{ ok: number; total: number; failed: FailedRow[]; emailSkipped: number } | null>(null);

  const rowError = (r: InviteRow): string | null => {
    if (!r.name.trim()) return 'Name is required';
    if (!EMAIL_RE.test(r.email.trim())) return 'Invalid email address';
    if (!assignableRoles.includes(r.role)) return `Role must be one of: ${assignableRoles.join(', ')}`;
    if (r.orgError) return r.orgError;
    if (isAdmin && !r.orgId) return 'Organization is required';
    return null;
  };

  const setRow = (id: string, patch: Partial<InviteRow>) => {
    setRows(prev => prev.map(r => (r.id === id ? { ...r, ...patch } : r)));
  };

  const handleCsvFile = (file: File | undefined) => {
    if (!file) return;
    const reader = new FileReader();
    reader.onload = (event) => {
      const text = (event.target?.result as string) || '';
      const lines = text.split(/\r?\n/).filter(l => l.trim() !== '');
      if (lines.length <= 1) {
        setCsvError('No data rows found in the CSV file.');
        setCsvRows([]);
        return;
      }
      const headers = lines[0].split(',').map(h => h.trim().toLowerCase().replace(/^"|"$/g, ''));
      const parsed: InviteRow[] = lines.slice(1).map((line, i) => {
        const values = splitCsvLine(line).map(v => v.trim().replace(/^"|"$/g, ''));
        const obj: Record<string, string> = {};
        headers.forEach((h, idx) => { obj[h] = values[idx] || ''; });
        const rawRole = (obj.role || '').toLowerCase().trim();
        const role = assignableRoles.includes(rawRole) ? rawRole : '';
        const orgRaw = (obj.org || obj.organization || '').trim();
        let orgError = '';
        let resolvedOrg = orgId;
        if (isAdmin) {
          if (orgRaw) {
            const orgMatch = orgOptions.find(o => o.orgId.toLowerCase() === orgRaw.toLowerCase() || o.name.toLowerCase() === orgRaw.toLowerCase());
            if (orgMatch) {
              resolvedOrg = orgMatch.orgId;
            } else {
              orgError = `Unknown organization: '${orgRaw}'`;
              resolvedOrg = defaultOrg;
            }
          } else {
            resolvedOrg = defaultOrg;
          }
        }
        return {
          id: `csv-${i}`,
          name: obj.name || obj['full name'] || '',
          email: obj.email || obj['e-mail'] || '',
          role,
          orgId: resolvedOrg,
          orgError,
        };
      });
      setCsvRows(parsed);
      setCsvError('');
    };
    reader.readAsText(file);
  };

  const downloadTemplate = () => {
    const header = isAdmin ? 'Name,Email,Role,Organization\n' : 'Name,Email,Role\n';
    const sample = isAdmin
      ? 'John Doe,john@example.com,student,org-acme\n'
      : 'John Doe,john@example.com,student\n';
    const blob = new Blob([header + sample], { type: 'text/csv;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = 'members_template.csv';
    link.click();
    URL.revokeObjectURL(url);
  };

  const submitRows = async (targetRows: InviteRow[]) => {
    if (targetRows.length === 0) return;
    setSubmitting(true);
    try {
      const payloads: InviteBatchPayload[] = targetRows.map(r => ({
        email: r.email.trim(),
        name: r.name.trim(),
        role: r.role,
        orgId: r.orgId || undefined,
      }));
      const res: InviteBatchResult[] = await api.inviteUsersBatch(payloads);
      const failed = res.flatMap<FailedRow>((item, i) =>
        item.success ? [] : [{ row: targetRows[i], error: item.error || 'Invite failed' }]
      );
      const emailSkipped = res.filter(r => r.success && !r.emailSent).length;
      setSummary({ total: res.length, ok: res.length - failed.length, failed, emailSkipped });
      if (failed.length < res.length) onDone();
    } catch (e) {
      setSummary({
        total: targetRows.length,
        ok: 0,
        failed: targetRows.map(r => ({ row: r, error: (e as Error).message || 'Request failed' })),
        emailSkipped: 0,
      });
    } finally {
      setSubmitting(false);
    }
  };

  const validRows = rows.filter(r => !rowError(r));
  const csvValid = csvRows.length > 0 && csvRows.every(r => !rowError(r));
  const manualValid = rows.length > 0 && rows.every(r => !rowError(r));

  const switchTab = (next: 'manual' | 'csv') => {
    setTab(next);
    setSummary(null);
  };

  const reset = () => {
    setRows([newRow(isAdmin ? defaultOrg : orgId)]);
    setCsvRows([]);
    setCsvError('');
    setSummary(null);
    setSubmitting(false);
  };

  const roleLabel = (role: string) => role.charAt(0).toUpperCase() + role.slice(1);

  return createPortal(
    <div className="fixed inset-0 bg-black/50 z-50 flex items-center justify-center backdrop-blur-sm p-4">
      <div className="bg-white dark:bg-panel p-6 rounded-2xl shadow-2xl w-full max-w-4xl border border-slate-200 dark:border-slate-700 animate-fade-in max-h-[92vh] flex flex-col">
        <div className="flex justify-between items-center mb-4">
          <h3 className="text-lg font-bold dark:text-white">Add Users</h3>
          <button onClick={() => { reset(); onClose(); }} className="text-slate-400 hover:text-slate-600 dark:hover:text-white"><X className="w-5 h-5" /></button>
        </div>

        {/* Tabs */}
        <div className="flex gap-1 mb-5 bg-slate-100 dark:bg-slate-800 rounded-xl p-1 w-fit">
          {(['manual', 'csv'] as const).map(t => (
            <button
              key={t}
              onClick={() => switchTab(t)}
              className={`px-4 py-2 rounded-lg text-sm font-medium transition-colors flex items-center gap-2 ${tab === t ? 'bg-white dark:bg-slate-700 text-primary dark:text-white shadow-sm' : 'text-slate-500 hover:text-slate-700 dark:hover:text-slate-300'}`}
            >
              {t === 'manual' ? (<><UserPlus className="w-4 h-4" /> Add Manually</>) : (<><Upload className="w-4 h-4" /> Upload CSV</>)}
            </button>
          ))}
        </div>

        <div className="flex-1 overflow-y-auto min-h-[280px]">
          {/* Summary view */}
          {summary ? (
            <div className="space-y-4">
              <div className={`p-4 rounded-xl border ${summary.ok > 0 ? 'bg-emerald-50 dark:bg-emerald-900/20 border-emerald-200 dark:border-emerald-800' : 'bg-red-50 dark:bg-red-900/20 border-red-200 dark:border-red-800'}`}>
                <p className="font-bold dark:text-white flex items-center gap-2">
                  {summary.ok > 0 ? <CheckCircle2 className="w-5 h-5 text-emerald-500" /> : <XCircle className="w-5 h-5 text-red-500" />}
                  {summary.ok} of {summary.total} users invited successfully
                </p>
                {summary.ok > 0 && (
                  <p className="text-xs text-slate-600 dark:text-slate-400 mt-1">
                    Invite emails sent with a set-password link (expires in 48h). Accounts stay inactive until they set a password.
                  </p>
                )}
                {summary.emailSkipped > 0 && (
                  <p className="text-xs text-amber-600 dark:text-amber-400 mt-1 flex items-center gap-1">
                    <AlertTriangle className="w-3.5 h-3.5" /> {summary.emailSkipped} account(s) created, but invite emails could not be delivered (email service not configured). Use "Resend Invite" on the row to retry later.
                  </p>
                )}
              </div>

              {summary.failed.length > 0 && (
                <div>
                  <h4 className="text-sm font-bold text-red-600 dark:text-red-400 mb-2">{summary.failed.length} failed — review and retry:</h4>
                  <div className="border border-red-200 dark:border-red-800 rounded-xl overflow-hidden max-h-56 overflow-y-auto">
                    <table className="w-full text-left text-sm">
                      <thead className="bg-red-50 dark:bg-red-900/20 text-red-500 text-xs uppercase tracking-wider">
                        <tr>
                          <th className="px-4 py-2 font-medium">Name</th>
                          <th className="px-4 py-2 font-medium">Email</th>
                          <th className="px-4 py-2 font-medium">Role</th>
                          <th className="px-4 py-2 font-medium">Reason</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-red-100 dark:divide-red-900/40">
                        {summary.failed.map(f => (
                          <tr key={f.row.id}>
                            <td className="px-4 py-2 text-slate-800 dark:text-slate-200">{f.row.name}</td>
                            <td className="px-4 py-2 text-slate-600 dark:text-slate-400">{f.row.email}</td>
                            <td className="px-4 py-2 text-slate-600 dark:text-slate-400 capitalize">{f.row.role}</td>
                            <td className="px-4 py-2 text-red-500 text-xs">{f.error}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              )}
            </div>
          ) : tab === 'manual' ? (
            <div className="space-y-3">
              <div className="hidden xl:grid grid-cols-12 gap-3 text-xs font-semibold text-slate-500 uppercase tracking-wider px-1">
                <div className="col-span-4">Name</div>
                <div className="col-span-3">Email</div>
                <div className="col-span-2">Role</div>
                {isAdmin && <div className="col-span-2">Organization</div>}
                <div className="col-span-1"></div>
              </div>
              {rows.map((r, idx) => {
                const err = rowError(r);
                return (
                  <div key={r.id} className="space-y-1">
                    <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-12 gap-3 items-start xl:items-center">
                      <div className="sm:col-span-2 xl:col-span-4">
                        <input type="text" value={r.name} placeholder="Full name" onChange={e => setRow(r.id, { name: e.target.value })}
                          className="w-full px-3 py-2 rounded-lg border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 dark:text-white text-sm outline-none focus:ring-2 focus:ring-primary" />
                      </div>
                      <div className="sm:col-span-2 xl:col-span-3">
                        <input type="email" value={r.email} placeholder="name@example.com" onChange={e => setRow(r.id, { email: e.target.value })}
                          className="w-full px-3 py-2 rounded-lg border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 dark:text-white text-sm outline-none focus:ring-2 focus:ring-primary" />
                      </div>
                      <div className="sm:col-span-1 xl:col-span-2">
                        <select value={r.role} onChange={e => setRow(r.id, { role: e.target.value })}
                          className="w-full px-3 py-2 rounded-lg border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 dark:text-white text-sm outline-none">
                          {assignableRoles.map(role => <option key={role} value={role}>{roleLabel(role)}</option>)}
                        </select>
                      </div>
                      {isAdmin && (
                        <div className="sm:col-span-1 xl:col-span-2">
                          <select value={r.orgId} onChange={e => setRow(r.id, { orgId: e.target.value })}
                            className="w-full px-3 py-2 rounded-lg border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 dark:text-white text-sm outline-none">
                            {orgOptions.map(o => <option key={o.orgId} value={o.orgId}>{o.name}</option>)}
                          </select>
                        </div>
                      )}
                      <div className="sm:col-span-2 xl:col-span-1 flex justify-end">
                        <button onClick={() => setRows(prev => (prev.length > 1 ? prev.filter(x => x.id !== r.id) : prev))}
                          className="p-1.5 text-slate-400 hover:text-red-500 transition-colors" title="Remove row">
                          <Trash2 className="w-4 h-4" />
                        </button>
                      </div>
                    </div>
                    {err && <p className="text-xs text-red-500 pl-1">{idx + 1}. {err}</p>}
                  </div>
                );
              })}
              <button
                onClick={() => setRows(prev => [...prev, newRow(isAdmin ? defaultOrg : orgId)])}
                className="mt-2 inline-flex items-center gap-2 text-primary hover:text-blue-700 text-sm font-medium"
              >
                <Plus className="w-4 h-4" /> Add another
              </button>
            </div>
          ) : (
            <div className="space-y-5">
              <div className="bg-blue-50 dark:bg-blue-900/20 p-4 rounded-xl border border-blue-100 dark:border-blue-800">
                <h4 className="text-sm font-bold text-blue-800 dark:text-blue-300 mb-2 flex items-center gap-2">
                  <Download className="w-4 h-4" /> Instructions
                </h4>
                <p className="text-xs text-blue-600 dark:text-blue-400 mb-3">
                  Upload a CSV with headers: <strong>Name, Email, Role</strong>{isAdmin ? ', <strong>Organization</strong>' : ''}. Valid roles: <em>{assignableRoles.join(', ')}</em>. Rows with a missing name, invalid email, a missing/invalid role, or an unrecognized organization are flagged and block submission until fixed.
                  {isAdmin && <><br /><span className="italic">Organization must exactly match a verified organization's display name (or org ID) from the Organizations page; leave it blank to use the default org.</span></>}
                </p>
                <button onClick={downloadTemplate} className="text-xs bg-white dark:bg-slate-800 border border-blue-200 dark:border-blue-700 text-blue-700 dark:text-blue-400 px-3 py-1.5 rounded-lg shadow-sm hover:bg-blue-100 dark:hover:bg-blue-900/50 transition-colors font-medium">
                  Download Template (CSV)
                </button>
              </div>

              <div>
                <label className="block text-sm font-medium mb-2 dark:text-slate-200">Select CSV File</label>
                <input type="file" accept=".csv" onChange={e => handleCsvFile(e.target.files?.[0])}
                  className="w-full text-sm text-slate-500 file:mr-4 file:py-2 file:px-4 file:rounded-full file:border-0 file:text-sm file:font-semibold file:bg-blue-50 file:text-blue-700 hover:file:bg-blue-100 dark:file:bg-slate-700 dark:file:text-slate-300 dark:hover:file:bg-slate-600 cursor-pointer" />
              </div>

              {csvError && <p className="text-sm text-red-500">{csvError}</p>}

              {csvRows.length > 0 && (
                <div className="border border-slate-200 dark:border-slate-700 rounded-xl overflow-hidden">
                  <div className="bg-slate-50 dark:bg-slate-800 px-4 py-2 border-b border-slate-200 dark:border-slate-700 flex justify-between items-center">
                    <span className="text-xs font-semibold text-slate-500 dark:text-slate-400">
                      Preview ({csvRows.length} rows · {csvRows.filter(r => !rowError(r)).length} valid)
                    </span>
                  </div>
                  <div className="max-h-56 overflow-y-auto">
                    <table className="w-full text-left text-xs">
                      <thead className="bg-slate-100 dark:bg-slate-800/80 sticky top-0">
                        <tr>
                          <th className="px-4 py-2 font-medium text-slate-600 dark:text-slate-300">Name</th>
                          <th className="px-4 py-2 font-medium text-slate-600 dark:text-slate-300">Email</th>
                          <th className="px-4 py-2 font-medium text-slate-600 dark:text-slate-300">Role</th>
                          {isAdmin && <th className="px-4 py-2 font-medium text-slate-600 dark:text-slate-300">Org</th>}
                          <th className="px-4 py-2 font-medium text-slate-600 dark:text-slate-300">Status</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100 dark:divide-slate-700/50">
                        {csvRows.map(r => {
                          const err = rowError(r);
                          return (
                            <tr key={r.id} className={err ? 'bg-red-50/50 dark:bg-red-900/10' : ''}>
                              <td className="px-4 py-2 text-slate-800 dark:text-slate-200">{r.name || '-'}</td>
                              <td className="px-4 py-2 text-slate-600 dark:text-slate-400">{r.email || '-'}</td>
                              <td className="px-4 py-2 text-slate-600 dark:text-slate-400 capitalize">{r.role || '-'}</td>
                              {isAdmin && <td className="px-4 py-2 text-slate-600 dark:text-slate-400">{orgOptions.find(o => o.orgId === r.orgId)?.name || '-'}</td>}
                              <td className="px-4 py-2">
                                {err ? (
                                  <span className="inline-flex items-center gap-1 text-red-500 font-medium"><XCircle className="w-3.5 h-3.5" /> {err}</span>
                                ) : (
                                  <span className="inline-flex items-center gap-1 text-emerald-600 font-medium"><CheckCircle2 className="w-3.5 h-3.5" /> OK</span>
                                )}
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                </div>
              )}
            </div>
          )}
        </div>

        {/* Footer */}
        <div className="mt-5 pt-4 border-t border-slate-200 dark:border-slate-700 flex items-center justify-between gap-3">
          {summary ? (
            <>
              <p className="text-sm text-slate-500 dark:text-slate-400">Invite emails include a set-password link each new user can use to activate their account.</p>
              <div className="flex gap-2">
                {summary.failed.length > 0 && (
                  <button
                    onClick={() => submitRows(summary.failed.map(f => f.row))}
                    disabled={submitting}
                    className="bg-amber-600 hover:bg-amber-700 disabled:opacity-50 text-white px-4 py-2 rounded-lg text-sm font-medium transition-colors"
                  >
                    {submitting ? 'Retrying...' : `Retry Failed (${summary.failed.length})`}
                  </button>
                )}
                <button onClick={() => { reset(); onClose(); }} className="bg-primary hover:bg-blue-700 text-white px-4 py-2 rounded-lg text-sm font-medium transition-colors">
                  Done
                </button>
              </div>
            </>
          ) : (
            <>
              <button onClick={onClose} className="text-sm text-slate-500 hover:text-slate-700 dark:hover:text-slate-300 px-4 py-2 rounded-lg transition-colors">
                Cancel
              </button>
              <button
                onClick={() => submitRows(tab === 'manual' ? validRows : csvRows)}
                disabled={submitting || (tab === 'manual' ? !manualValid : !csvValid)}
                className="bg-primary hover:bg-blue-700 disabled:bg-blue-400 text-white px-5 py-2 rounded-lg text-sm font-medium transition-colors flex items-center gap-2"
              >
                {submitting ? 'Sending...' : (<><UserPlus className="w-4 h-4" /> Send {tab === 'manual' ? validRows.length : csvRows.length} Invites</>)}
              </button>
            </>
          )}
        </div>
      </div>
    </div>,
    document.body
  );
}

export function Users() {
  const user = useAuthStore(s => s.user);
  const queryClient = useQueryClient();
  const orgId = user?.orgId || '';
  const isAdmin = user?.role === 'admin';

  const [showAddModal, setShowAddModal] = useState(false);
  const [editingUser, setEditingUser] = useState<UserProfile | null>(null);

  const [formName, setFormName] = useState('');
  const [formEmail, setFormEmail] = useState('');
  const [formRole, setFormRole] = useState<'mentor' | 'student' | 'faculty'>('student');
  const [formContactNo, setFormContactNo] = useState('');
  const [formCustomId, setFormCustomId] = useState('');

  const [filterRole, setFilterRole] = useState<string>('all');
  const [search, setSearch] = useState('');

  const { data: members, isLoading } = useQuery({
    queryKey: ['org-members', orgId],
    queryFn: () => isAdmin ? api.getUsers() : api.getUsersByOrg(orgId),
    enabled: !!user
  });

  const { organizationOptions } = useOrganizations(isAdmin);

  const updateMutation = useMutation({
    mutationFn: () =>
      api.updateOrgMember(editingUser!.uid, { name: formName, role: formRole, contactNo: formContactNo, customId: formCustomId, updatedDate: new Date().toISOString() }),
    onSuccess: () => { queryClient.invalidateQueries({ queryKey: ['org-members', orgId] }); queryClient.invalidateQueries({ queryKey: facultyUsersQueryKey }); closeModal(); }
  });

  const deleteMutation = useMutation({
    mutationFn: (uid: string) => api.deleteOrgMember(uid),
    onSuccess: () => { queryClient.invalidateQueries({ queryKey: ['org-members', orgId] }); queryClient.invalidateQueries({ queryKey: facultyUsersQueryKey }); }
  });

  function openEdit(u: UserProfile) {
    setFormName(u.name); setFormEmail(u.email); setFormRole(u.role as 'mentor' | 'student' | 'faculty'); setFormContactNo(u.contactNo || ''); setFormCustomId(u.customId || '');
    setEditingUser(u);
  }

  function closeModal() {
    setEditingUser(null);
  }

  if (isLoading) {
    return <div className="animate-spin w-8 h-8 border-4 border-primary border-t-transparent rounded-full mx-auto mt-20"></div>;
  }

  // Filter out the org user itself
  let filtered = (members || []).filter(m => m.role !== 'organization');

  // Apply role filter
  if (filterRole !== 'all') filtered = filtered.filter(m => m.role === filterRole);

  // Apply search
  if (search) {
    const q = search.toLowerCase();
    filtered = filtered.filter(m => m.name.toLowerCase().includes(q) || m.email.toLowerCase().includes(q));
  }

  const mentorCount = (members || []).filter(m => m.role === 'mentor').length;
  const studentCount = (members || []).filter(m => m.role === 'student').length;
  const facultyCount = (members || []).filter(m => m.role === 'faculty').length;

  const getRoleIcon = (role: string) => {
    if (role === 'mentor') return <GraduationCap className="w-4 h-4 text-blue-500" />;
    if (role === 'faculty') return <UsersIcon className="w-4 h-4 text-purple-500" />;
    return <UsersIcon className="w-4 h-4 text-emerald-500" />;
  };

  const getRoleBadge = (role: string) => {
    if (role === 'mentor') return 'bg-blue-100 text-blue-700 dark:bg-blue-900/30 dark:text-blue-400 border-blue-200 dark:border-blue-800';
    if (role === 'faculty') return 'bg-purple-100 text-purple-700 dark:bg-purple-900/30 dark:text-purple-400 border-purple-200 dark:border-purple-800';
    return 'bg-emerald-100 text-emerald-700 dark:bg-emerald-900/30 dark:text-emerald-400 border-emerald-200 dark:border-emerald-800';
  };

  return (
    <div className="space-y-6 animate-fade-in max-w-6xl mx-auto">
      {/* Header */}
      <div className="flex justify-between items-center">
        <div>
          <h2 className="text-2xl font-bold dark:text-white">Manage Members</h2>
          <p className="text-sm text-slate-500">Create, edit, and remove mentors & students in your organization</p>
        </div>
        <button onClick={() => setShowAddModal(true)} className="bg-primary hover:bg-blue-700 text-white px-4 py-2 rounded-lg text-sm font-medium transition-colors flex items-center gap-2 shadow-sm">
          <UserPlus className="w-4 h-4" /> Add User
        </button>
      </div>

      {/* Stats Cards */}
      <div className="grid grid-cols-1 sm:grid-cols-4 gap-4">
        <div className="bg-white dark:bg-panel p-4 rounded-xl border border-slate-200 dark:border-slate-800 shadow-sm">
          <p className="text-sm text-slate-500 font-medium">Total Members</p>
          <h3 className="text-2xl font-bold mt-1 dark:text-white">{mentorCount + studentCount + facultyCount}</h3>
        </div>
        <div className="bg-white dark:bg-panel p-4 rounded-xl border border-slate-200 dark:border-slate-800 shadow-sm">
          <p className="text-sm text-purple-500 font-medium flex items-center gap-1"><UsersIcon className="w-4 h-4" /> Faculty</p>
          <h3 className="text-2xl font-bold mt-1 dark:text-white">{facultyCount}</h3>
        </div>
        <div className="bg-white dark:bg-panel p-4 rounded-xl border border-slate-200 dark:border-slate-800 shadow-sm">
          <p className="text-sm text-blue-500 font-medium flex items-center gap-1"><GraduationCap className="w-4 h-4" /> Mentors</p>
          <h3 className="text-2xl font-bold mt-1 dark:text-white">{mentorCount}</h3>
        </div>
        <div className="bg-white dark:bg-panel p-4 rounded-xl border border-slate-200 dark:border-slate-800 shadow-sm">
          <p className="text-sm text-emerald-500 font-medium flex items-center gap-1"><UsersIcon className="w-4 h-4" /> Students</p>
          <h3 className="text-2xl font-bold mt-1 dark:text-white">{studentCount}</h3>
        </div>
      </div>

      {/* Filter Bar */}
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
            <option value="faculty">Faculty</option>
            <option value="mentor">Mentors</option>
            <option value="student">Students</option>
          </select>
        </div>
      </div>

      {/* Members Table */}
      <div className="bg-white dark:bg-panel rounded-xl border border-slate-200 dark:border-slate-800 shadow-sm overflow-hidden">
        <table className="w-full text-left text-sm">
          <thead className="bg-slate-50 dark:bg-slate-800/50 text-slate-500 border-b border-slate-200 dark:border-slate-800">
            <tr>
              <th className="px-4 py-4 font-medium">Id</th>
              <th className="px-4 py-4 font-medium">Name</th>
              <th className="px-4 py-4 font-medium">Email</th>
              <th className="px-4 py-4 font-medium">Contact No.</th>
              <th className="px-4 py-4 font-medium">Roles</th>
              <th className="px-4 py-4 font-medium">Added Date</th>
              <th className="px-4 py-4 font-medium">Updated Date</th>
              <th className="px-4 py-4 font-medium text-right">Actions</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-200 dark:divide-slate-800">
            {filtered.length === 0 ? (
              <tr>
                <td colSpan={4} className="px-6 py-8 text-center text-slate-500">
                  {search || filterRole !== 'all' ? 'No members match your filters.' : 'No members found. Click "Add User" to get started.'}
                </td>
              </tr>
            ) : (
              filtered.map(m => (
                <tr key={m.uid} className="hover:bg-slate-50 dark:hover:bg-slate-800/30 transition-colors">
                  <td className="px-4 py-4 text-xs font-mono text-slate-500 whitespace-nowrap">{m.customId || '-'}</td>
                  <td className="px-4 py-4">
                    <div className="flex items-center gap-3">
                      <div className="w-8 h-8 rounded-full bg-slate-200 dark:bg-slate-700 flex items-center justify-center font-bold text-slate-600 dark:text-slate-300 text-xs shrink-0">
                        {m.name.charAt(0)}
                      </div>
                      <span className="font-medium text-slate-900 dark:text-slate-100 whitespace-nowrap">{m.name}</span>
                    </div>
                  </td>
                  <td className="px-4 py-4 text-slate-600 dark:text-slate-400">{m.email}</td>
                  <td className="px-4 py-4 text-slate-600 dark:text-slate-400">{m.contactNo || '-'}</td>
                  <td className="px-4 py-4">
                    <span className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs font-medium border capitalize whitespace-nowrap ${getRoleBadge(m.role)}`}>
                      {getRoleIcon(m.role)} {m.role}
                    </span>
                  </td>
                  <td className="px-4 py-4 text-slate-600 dark:text-slate-400 text-xs">{m.addedDate ? new Date(m.addedDate).toLocaleDateString() : '-'}</td>
                  <td className="px-4 py-4 text-slate-600 dark:text-slate-400 text-xs">{m.updatedDate ? new Date(m.updatedDate).toLocaleDateString() : '-'}</td>
                  <td className="px-4 py-4 text-right">
                    <div className="flex items-center justify-end gap-3">
                      <button onClick={() => openEdit(m)} className="text-primary hover:text-blue-700 text-xs font-medium inline-flex items-center gap-1">
                        <Pencil className="w-3 h-3" /> Edit
                      </button>
                      <button onClick={() => { if (confirm(`Delete ${m.name}?`)) deleteMutation.mutate(m.uid); }}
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

      {/* Add Users Modal (Manual + CSV tabs) */}
      {showAddModal && (
        <AddUsersModal
          isAdmin={isAdmin}
          orgId={orgId}
          orgOptions={organizationOptions}
          onClose={() => setShowAddModal(false)}
          onDone={() => { queryClient.invalidateQueries({ queryKey: ['org-members', orgId] }); queryClient.invalidateQueries({ queryKey: facultyUsersQueryKey }); }}
        />
      )}

      {/* Edit Member Modal */}
      {editingUser && (
        <div className="fixed inset-0 bg-black/50 z-50 flex items-center justify-center backdrop-blur-sm p-4">
          <div className="bg-white dark:bg-panel p-6 rounded-2xl shadow-2xl w-full max-w-md border border-slate-200 dark:border-slate-700 animate-fade-in">
            <div className="flex justify-between items-center mb-6">
              <h3 className="text-lg font-bold dark:text-white">Edit Member</h3>
              <button onClick={closeModal} className="text-slate-400 hover:text-slate-600 dark:hover:text-white"><X className="w-5 h-5" /></button>
            </div>
            <form onSubmit={e => { e.preventDefault(); updateMutation.mutate(); }} className="space-y-4">
              <div>
                <label className="block text-sm font-medium mb-1 dark:text-slate-200">Full Name</label>
                <input type="text" value={formName} onChange={e => setFormName(e.target.value)} required
                  className="w-full px-4 py-2 rounded-lg border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 dark:text-white focus:ring-2 focus:ring-primary outline-none" />
              </div>
              <div>
                <label className="block text-sm font-medium mb-1 dark:text-slate-200">Email</label>
                <input type="email" value={formEmail} onChange={e => setFormEmail(e.target.value)} required disabled
                  className="w-full px-4 py-2 rounded-lg border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 dark:text-white focus:ring-2 focus:ring-primary outline-none disabled:opacity-50 disabled:cursor-not-allowed" />
                <p className="text-xs text-slate-400 mt-1">Email cannot be changed after creation</p>
              </div>
              <div>
                <label className="block text-sm font-medium mb-1 dark:text-slate-200">Member ID (e.g. BN190165)</label>
                <input type="text" value={formCustomId} onChange={e => setFormCustomId(e.target.value)}
                  className="w-full px-4 py-2 rounded-lg border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 dark:text-white focus:ring-2 focus:ring-primary outline-none uppercase" />
              </div>
              <div>
                <label className="block text-sm font-medium mb-1 dark:text-slate-200">Contact No.</label>
                <input type="tel" value={formContactNo} onChange={e => setFormContactNo(e.target.value)}
                  className="w-full px-4 py-2 rounded-lg border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 dark:text-white focus:ring-2 focus:ring-primary outline-none" />
              </div>
              <div>
                <label className="block text-sm font-medium mb-1 dark:text-slate-200">Role</label>
                <select value={formRole} onChange={e => setFormRole(e.target.value as 'mentor' | 'student' | 'faculty')}
                  className="w-full px-4 py-2 rounded-lg border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 dark:text-white focus:ring-2 focus:ring-primary outline-none">
                  <option value="student">Student</option>
                  <option value="mentor">Mentor</option>
                  <option value="faculty">Faculty</option>
                </select>
              </div>
              <button type="submit" disabled={updateMutation.isPending}
                className="w-full bg-primary hover:bg-blue-700 disabled:bg-blue-400 text-white font-medium py-2 rounded-lg transition-colors">
                {updateMutation.isPending ? 'Saving...' : 'Save Changes'}
              </button>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}
