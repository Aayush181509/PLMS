import { useCallback, useMemo, useState } from 'react';
import { createPortal } from 'react-dom';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { api } from '../../lib/api';
import { Search, Upload, Download, X, CheckCircle2, XCircle, AlertTriangle, UserPlus, Users as UsersIcon, ClipboardList } from 'lucide-react';
import type { Classroom, EnrollableStudent } from '../../types';

const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

type Tab = 'select' | 'emails' | 'csv';
type EmailStatus = 'ok' | 'invalid' | 'enrolled' | 'unknown';

interface ClassifiedEmail {
  email: string;
  status: EmailStatus;
}

interface Summary {
  total: number;
  ok: number;
  failed: { email: string; error: string }[];
  alreadyEnrolled: number;
  skippedInvalid: number;
  skippedUnknown: number;
  skippedEnrolled: number;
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

const STATUS_META: Record<EmailStatus, { label: string; ok: boolean }> = {
  ok: { label: 'Ready to enroll', ok: true },
  invalid: { label: 'Invalid email format', ok: false },
  enrolled: { label: 'Already enrolled', ok: false },
  unknown: { label: 'No matching student account', ok: false },
};

export function EnrollStudentsModal({ classroom, onClose }: { classroom: Classroom; onClose: () => void }) {
  const queryClient = useQueryClient();
  const [tab, setTab] = useState<Tab>('select');
  const [search, setSearch] = useState('');
  const [selectedIds, setSelectedIds] = useState<Set<string>>(new Set());
  const [emailsText, setEmailsText] = useState('');
  const [csvEmails, setCsvEmails] = useState<string[]>([]);
  const [csvError, setCsvError] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [summary, setSummary] = useState<Summary | null>(null);

  const { data: available = [] } = useQuery({
    queryKey: ['enrollable-students', classroom.id],
    queryFn: () => api.getEnrollableStudents(classroom.id),
  });

  const enrolledEmails = useMemo(
    () => new Set((classroom.students || []).map(s => s.email.toLowerCase())),
    [classroom.students]
  );

  const studentMap = useMemo(() => {
    const m = new Map<string, EnrollableStudent>();
    (available || []).forEach(s => m.set(s.email.toLowerCase(), s));
    (classroom.students || []).forEach(s =>
      m.set(s.email.toLowerCase(), { id: s.user_id, email: s.email, name: s.name, role: 'student' })
    );
    return m;
  }, [available, classroom.students]);

  const classify = useCallback((raw: string): ClassifiedEmail => {
    const email = raw.trim().toLowerCase();
    if (!EMAIL_RE.test(email)) return { email, status: 'invalid' };
    if (enrolledEmails.has(email)) return { email, status: 'enrolled' };
    if (!studentMap.has(email)) return { email, status: 'unknown' };
    return { email, status: 'ok' };
  }, [enrolledEmails, studentMap]);

  const emailList = useMemo(
    () => Array.from(new Set(emailsText.split(/[\n,]+/).map(e => e.trim()).filter(Boolean).map(e => e.toLowerCase()))),
    [emailsText]
  );
  const classifiedEmails = useMemo(() => emailList.map(classify), [emailList, classify]);

  const classifiedCsv = useMemo(() => csvEmails.map(classify), [csvEmails, classify]);

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    return (available || []).filter(s =>
      !q || s.name.toLowerCase().includes(q) || s.email.toLowerCase().includes(q)
    );
  }, [available, search]);

  const selectedStudents = (available || []).filter(s => selectedIds.has(s.id));
  const allFilteredSelected = filtered.length > 0 && filtered.every(s => selectedIds.has(s.id));

  const toggleSelectAll = () => {
    setSelectedIds(prev => {
      const next = new Set(prev);
      if (allFilteredSelected) filtered.forEach(s => next.delete(s.id));
      else filtered.forEach(s => next.add(s.id));
      return next;
    });
  };

  const toggleStudent = (id: string) => {
    setSelectedIds(prev => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  };

  const handleCsvFile = (file: File | undefined) => {
    if (!file) return;
    const reader = new FileReader();
    reader.onload = (event) => {
      const text = (event.target?.result as string) || '';
      const lines = text.split(/\r?\n/).filter(l => l.trim() !== '');
      if (lines.length <= 1) {
        setCsvError('No data rows found in the CSV file.');
        setCsvEmails([]);
        return;
      }
      const headers = lines[0].split(',').map(h => h.trim().toLowerCase().replace(/^"|"$/g, ''));
      const emailIdx = headers.findIndex(h => h === 'email' || h === 'e-mail' || h === 'student_email');
      if (emailIdx === -1) {
        setCsvError('CSV must include an "Email" column.');
        setCsvEmails([]);
        return;
      }
      const emails = lines.slice(1)
        .map(line => splitCsvLine(line)[emailIdx]?.trim().replace(/^"|"$/g, '') || '')
        .filter(Boolean)
        .map(e => e.toLowerCase());
      setCsvEmails(emails);
      setCsvError('');
    };
    reader.readAsText(file);
  };

  const downloadTemplate = () => {
    const blob = new Blob(['Email\nstudent1@example.com\nstudent2@example.com\n'], { type: 'text/csv;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = 'enroll_students_template.csv';
    link.click();
    URL.revokeObjectURL(url);
  };

  const okEmails = classifiedEmails.filter(r => r.status === 'ok');
  const okCsv = classifiedCsv.filter(r => r.status === 'ok');
  const validCount = tab === 'select' ? selectedIds.size : tab === 'emails' ? okEmails.length : okCsv.length;

  const switchTab = (next: Tab) => {
    setTab(next);
    setSummary(null);
  };

  const submitRows = async (rows: { email: string; entry: { studentId?: string; email?: string } }[]) => {
    if (rows.length === 0) return;
    setSubmitting(true);
    try {
      const res = await api.enrollStudentsBatch(classroom.id, rows.map(r => r.entry));
      const failed = res.filter(r => !r.success).map(r => ({ email: r.email, error: r.error || 'Enrollment failed' }));
      const ok = res.filter(r => r.success).length;
      const alreadyEnrolled = res.filter(r => r.success && r.alreadyEnrolled).length;
      setSummary({
        total: res.length,
        ok,
        failed,
        alreadyEnrolled,
        skippedInvalid: tab === 'emails' ? classifiedEmails.filter(r => r.status === 'invalid').length : classifiedCsv.filter(r => r.status === 'invalid').length,
        skippedUnknown: tab === 'emails' ? classifiedEmails.filter(r => r.status === 'unknown').length : classifiedCsv.filter(r => r.status === 'unknown').length,
        skippedEnrolled: tab === 'emails' ? classifiedEmails.filter(r => r.status === 'enrolled').length : classifiedCsv.filter(r => r.status === 'enrolled').length,
      });
      if (ok > 0) queryClient.invalidateQueries({ queryKey: ['classrooms'] });
    } catch (e) {
      setSummary({
        total: rows.length,
        ok: 0,
        failed: rows.map(r => ({ email: r.email, error: (e as Error).message || 'Request failed' })),
        alreadyEnrolled: 0,
        skippedInvalid: 0,
        skippedUnknown: 0,
        skippedEnrolled: 0,
      });
    } finally {
      setSubmitting(false);
    }
  };

  const handleSubmit = () => {
    if (tab === 'select') {
      submitRows(selectedStudents.map(s => ({ email: s.email, entry: { studentId: s.id } })));
    } else {
      const rows = tab === 'emails' ? okEmails : okCsv;
      submitRows(rows.map(r => ({ email: r.email, entry: { email: r.email } })));
    }
  };

  const renderStatus = (status: EmailStatus) => {
    const meta = STATUS_META[status];
    if (meta.ok) {
      return <span className="inline-flex items-center gap-1 text-emerald-600 font-medium"><CheckCircle2 className="w-3.5 h-3.5" /> {meta.label}</span>;
    }
    if (status === 'unknown') {
      return <span className="inline-flex items-center gap-1 text-amber-600 font-medium"><AlertTriangle className="w-3.5 h-3.5" /> {meta.label}</span>;
    }
    return <span className="inline-flex items-center gap-1 text-red-500 font-medium"><XCircle className="w-3.5 h-3.5" /> {meta.label}</span>;
  };

  return createPortal(
    <div className="fixed inset-0 bg-black/50 z-50 flex items-center justify-center backdrop-blur-sm p-4">
      <div className="bg-white dark:bg-panel p-6 rounded-2xl shadow-2xl w-full max-w-4xl border border-slate-200 dark:border-slate-700 animate-fade-in max-h-[92vh] flex flex-col">
        <div className="flex justify-between items-center mb-4">
          <h3 className="text-lg font-bold dark:text-white">Enroll Students</h3>
          <button onClick={() => { setSummary(null); onClose(); }} className="text-slate-400 hover:text-slate-600 dark:hover:text-white"><X className="w-5 h-5" /></button>
        </div>

        <div className="flex gap-1 mb-5 bg-slate-100 dark:bg-slate-800 rounded-xl p-1 w-fit">
          {(['select', 'emails', 'csv'] as const).map(t => (
            <button
              key={t}
              onClick={() => switchTab(t)}
              className={`px-4 py-2 rounded-lg text-sm font-medium transition-colors flex items-center gap-2 ${tab === t ? 'bg-white dark:bg-slate-700 text-primary dark:text-white shadow-sm' : 'text-slate-500 hover:text-slate-700 dark:hover:text-slate-300'}`}
            >
              {t === 'select' ? (<><UsersIcon className="w-4 h-4" /> Select Students</>)
                : t === 'emails' ? (<><ClipboardList className="w-4 h-4" /> Paste Emails</>)
                : (<><Upload className="w-4 h-4" /> Upload CSV</>)}
            </button>
          ))}
        </div>

        <div className="flex-1 overflow-y-auto min-h-[280px]">
          {summary ? (
            <div className="space-y-4">
              <div className={`p-4 rounded-xl border ${summary.ok > 0 ? 'bg-emerald-50 dark:bg-emerald-900/20 border-emerald-200 dark:border-emerald-800' : 'bg-red-50 dark:bg-red-900/20 border-red-200 dark:border-red-800'}`}>
                <p className="font-bold dark:text-white flex items-center gap-2">
                  {summary.ok > 0 ? <CheckCircle2 className="w-5 h-5 text-emerald-500" /> : <XCircle className="w-5 h-5 text-red-500" />}
                  {summary.ok} of {summary.total} students enrolled successfully
                </p>
                {summary.alreadyEnrolled > 0 && (
                  <p className="text-xs text-slate-600 dark:text-slate-400 mt-1">
                    {summary.alreadyEnrolled} already enrolled (skipped).
                  </p>
                )}
                {(summary.skippedInvalid + summary.skippedUnknown + summary.skippedEnrolled) > 0 && (
                  <p className="text-xs text-amber-600 dark:text-amber-400 mt-1 flex items-center gap-1">
                    <AlertTriangle className="w-3.5 h-3.5" /> Skipped {summary.skippedUnknown} unmatched, {summary.skippedEnrolled} already-enrolled, {summary.skippedInvalid} invalid email(s).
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
                          <th className="px-4 py-2 font-medium">Email</th>
                          <th className="px-4 py-2 font-medium">Reason</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-red-100 dark:divide-red-900/40">
                        {summary.failed.map(f => (
                          <tr key={f.email}>
                            <td className="px-4 py-2 text-slate-800 dark:text-slate-200">{f.email}</td>
                            <td className="px-4 py-2 text-red-500 text-xs">{f.error}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              )}
            </div>
          ) : tab === 'select' ? (
            <div className="space-y-4">
              <div className="relative">
                <Search className="w-4 h-4 absolute left-3 top-1/2 -translate-y-1/2 text-slate-400" />
                <input
                  type="text"
                  value={search}
                  onChange={e => setSearch(e.target.value)}
                  placeholder="Search students by name or email..."
                  className="w-full pl-9 pr-4 py-2 rounded-lg border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 dark:text-white text-sm outline-none focus:ring-2 focus:ring-primary"
                />
              </div>

              <div className="flex items-center justify-between">
                <label className="flex items-center gap-2 text-sm font-medium dark:text-slate-200 cursor-pointer">
                  <input type="checkbox" checked={allFilteredSelected} onChange={toggleSelectAll} className="w-4 h-4 rounded" />
                  Select all {filtered.length} shown
                </label>
                <span className="text-sm text-slate-500 dark:text-slate-400">{available.length} students available</span>
              </div>

              {selectedStudents.length > 0 && (
                <div className="border border-slate-200 dark:border-slate-700 rounded-xl p-3 bg-slate-50 dark:bg-slate-800/50">
                  <p className="text-xs font-semibold text-slate-500 dark:text-slate-400 mb-2">
                    {selectedStudents.length} student{selectedStudents.length === 1 ? '' : 's'} selected
                  </p>
                  <div className="flex flex-wrap gap-2">
                    {selectedStudents.map(s => (
                      <span key={s.id} className="inline-flex items-center gap-1.5 bg-white dark:bg-slate-700 border border-slate-200 dark:border-slate-600 rounded-full pl-3 pr-2 py-1 text-xs text-slate-700 dark:text-slate-200">
                        {s.name || s.email}
                        <button onClick={() => toggleStudent(s.id)} className="text-slate-400 hover:text-red-500 transition-colors" aria-label={`Remove ${s.name || s.email}`}>
                          <X className="w-3.5 h-3.5" />
                        </button>
                      </span>
                    ))}
                  </div>
                </div>
              )}

              <div className="border border-slate-200 dark:border-slate-700 rounded-xl overflow-hidden max-h-72 overflow-y-auto">
                {filtered.length === 0 ? (
                  <div className="p-6 text-center text-sm text-slate-500">No enrollable students found.</div>
                ) : (
                  filtered.map(s => (
                    <label key={s.id} className="flex items-center gap-3 px-4 py-2.5 hover:bg-slate-50 dark:hover:bg-slate-800/30 cursor-pointer border-b border-slate-100 dark:border-slate-800/50 last:border-b-0">
                      <input type="checkbox" checked={selectedIds.has(s.id)} onChange={() => toggleStudent(s.id)} className="w-4 h-4 rounded" />
                      <div className="w-8 h-8 rounded-full bg-blue-100 dark:bg-blue-900/30 flex items-center justify-center text-primary font-bold text-xs">
                        {s.name.charAt(0).toUpperCase()}
                      </div>
                      <div className="min-w-0">
                        <p className="text-sm font-semibold dark:text-white truncate">{s.name || '—'}</p>
                        <p className="text-xs text-slate-500 truncate">{s.email}</p>
                      </div>
                    </label>
                  ))
                )}
              </div>
            </div>
          ) : tab === 'emails' ? (
            <div className="space-y-4">
              <div>
                <label className="block text-sm font-medium mb-2 dark:text-slate-200">Paste student emails</label>
                <textarea
                  value={emailsText}
                  onChange={e => setEmailsText(e.target.value)}
                  placeholder="student1@example.com, student2@example.com&#10;student3@example.com"
                  rows={5}
                  className="w-full px-4 py-2 rounded-lg border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 dark:text-white text-sm outline-none focus:ring-2 focus:ring-primary resize-y"
                />
                <p className="text-xs text-slate-400 mt-1">Separate emails with commas or new lines. Only matching existing student accounts will be enrolled; unmatched ones are flagged and skipped.</p>
              </div>

              {classifiedEmails.length > 0 && (
                <div className="border border-slate-200 dark:border-slate-700 rounded-xl overflow-hidden">
                  <div className="bg-slate-50 dark:bg-slate-800 px-4 py-2 border-b border-slate-200 dark:border-slate-700 flex justify-between items-center">
                    <span className="text-xs font-semibold text-slate-500 dark:text-slate-400">
                      {classifiedEmails.length} parsed · {okEmails.length} ready · {classifiedEmails.filter(r => r.status !== 'ok').length} flagged
                    </span>
                  </div>
                  <div className="max-h-56 overflow-y-auto">
                    <table className="w-full text-left text-xs">
                      <thead className="bg-slate-100 dark:bg-slate-800/80 sticky top-0">
                        <tr>
                          <th className="px-4 py-2 font-medium text-slate-600 dark:text-slate-300">Email</th>
                          <th className="px-4 py-2 font-medium text-slate-600 dark:text-slate-300">Status</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100 dark:divide-slate-700/50">
                        {classifiedEmails.map(r => (
                          <tr key={r.email} className={r.status !== 'ok' ? 'bg-red-50/50 dark:bg-red-900/10' : ''}>
                            <td className="px-4 py-2 text-slate-800 dark:text-slate-200">{r.email}</td>
                            <td className="px-4 py-2">{renderStatus(r.status)}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              )}
            </div>
          ) : (
            <div className="space-y-5">
              <div className="bg-blue-50 dark:bg-blue-900/20 p-4 rounded-xl border border-blue-100 dark:border-blue-800">
                <h4 className="text-sm font-bold text-blue-800 dark:text-blue-300 mb-2 flex items-center gap-2">
                  <Download className="w-4 h-4" /> Instructions
                </h4>
                <p className="text-xs text-blue-600 dark:text-blue-400 mb-3">
                  Upload a CSV with an <strong>Email</strong> column. Rows are matched against existing student accounts in this organization. Invalid formats, unknown emails, and already-enrolled students are flagged and skipped; only matching, not-yet-enrolled students will be enrolled.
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

              {classifiedCsv.length > 0 && (
                <div className="border border-slate-200 dark:border-slate-700 rounded-xl overflow-hidden">
                  <div className="bg-slate-50 dark:bg-slate-800 px-4 py-2 border-b border-slate-200 dark:border-slate-700 flex justify-between items-center">
                    <span className="text-xs font-semibold text-slate-500 dark:text-slate-400">
                      Preview ({classifiedCsv.length} rows · {okCsv.length} ready · {classifiedCsv.filter(r => r.status !== 'ok').length} flagged)
                    </span>
                  </div>
                  <div className="max-h-56 overflow-y-auto">
                    <table className="w-full text-left text-xs">
                      <thead className="bg-slate-100 dark:bg-slate-800/80 sticky top-0">
                        <tr>
                          <th className="px-4 py-2 font-medium text-slate-600 dark:text-slate-300">Email</th>
                          <th className="px-4 py-2 font-medium text-slate-600 dark:text-slate-300">Status</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100 dark:divide-slate-700/50">
                        {classifiedCsv.map(r => (
                          <tr key={r.email} className={r.status !== 'ok' ? 'bg-red-50/50 dark:bg-red-900/10' : ''}>
                            <td className="px-4 py-2 text-slate-800 dark:text-slate-200">{r.email}</td>
                            <td className="px-4 py-2">{renderStatus(r.status)}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              )}
            </div>
          )}
        </div>

        <div className="mt-5 pt-4 border-t border-slate-200 dark:border-slate-700 flex items-center justify-between gap-3">
          {summary ? (
            <>
              <p className="text-sm text-slate-500 dark:text-slate-400">Enrolled students appear in the roster below.</p>
              <div className="flex gap-2">
                {summary.failed.length > 0 && (
                  <button
                    onClick={() => submitRows(summary.failed.map(f => ({ email: f.email, entry: { email: f.email } })))}
                    disabled={submitting}
                    className="bg-amber-600 hover:bg-amber-700 disabled:opacity-50 text-white px-4 py-2 rounded-lg text-sm font-medium transition-colors"
                  >
                    {submitting ? 'Retrying...' : `Retry Failed (${summary.failed.length})`}
                  </button>
                )}
                <button onClick={() => { queryClient.invalidateQueries({ queryKey: ['classrooms'] }); onClose(); }} className="bg-primary hover:bg-blue-700 text-white px-4 py-2 rounded-lg text-sm font-medium transition-colors">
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
                onClick={handleSubmit}
                disabled={submitting || validCount === 0}
                className="bg-primary hover:bg-blue-700 disabled:bg-blue-400 text-white px-5 py-2 rounded-lg text-sm font-medium transition-colors flex items-center gap-2"
              >
                {submitting ? 'Enrolling...' : (<><UserPlus className="w-4 h-4" /> Enroll {validCount} Student{validCount === 1 ? '' : 's'}</>)}
              </button>
            </>
          )}
        </div>
      </div>
    </div>,
    document.body
  );
}
