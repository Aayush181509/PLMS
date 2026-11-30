import { useRef, useState } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { api } from '../../lib/api';
import { ApiError } from '../../api/client';
import { useAuthStore } from '../../store/authStore';
import { FileText, UploadCloud, Eye, Download, Loader2, CheckCircle2, AlertCircle } from 'lucide-react';
import type { Milestone, MilestoneSummary } from '../../types';

const ALLOWED_EXTENSIONS = new Set(['.pdf', '.doc', '.docx', '.txt']);
const MAX_SIZE = 10 * 1024 * 1024;

function formatBytes(bytes: number): string {
  if (!bytes) return '—';
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export function MilestoneSummaryPanel({ milestone, embedded = false }: { milestone: Milestone; embedded?: boolean }) {
  const user = useAuthStore(s => s.user);
  const queryClient = useQueryClient();
  const fileInputRef = useRef<HTMLInputElement>(null);
  const [uploadError, setUploadError] = useState('');
  const [uploadSuccess, setUploadSuccess] = useState('');
  const [actionError, setActionError] = useState('');

  const milestoneId = milestone.id || milestone.milestone_id;
  const canUpload = user?.role === 'student' || user?.role === 'mentor';

  const { data: summaries = [], isLoading } = useQuery({
    queryKey: ['milestone-summaries', milestoneId],
    queryFn: () => api.getMilestoneSummaries(milestoneId),
  });

  const uploadMutation = useMutation({
    mutationFn: (file: File) => api.uploadMilestoneSummary(milestoneId, file),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['milestone-summaries', milestoneId] });
      setUploadError('');
      setUploadSuccess('Summary uploaded successfully.');
      window.setTimeout(() => setUploadSuccess(''), 4000);
    },
    onError: (err: unknown) => {
      setUploadSuccess('');
      setUploadError(err instanceof ApiError ? err.message : 'Failed to upload summary.');
    },
  });

  const onFileSelected = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    e.target.value = '';
    if (!file) return;
    const dot = file.name.lastIndexOf('.');
    const ext = dot >= 0 ? file.name.slice(dot).toLowerCase() : '';
    if (!ALLOWED_EXTENSIONS.has(ext)) {
      setUploadSuccess('');
      setUploadError('Unsupported file type. Allowed: .pdf, .doc, .docx, .txt');
      return;
    }
    if (file.size > MAX_SIZE) {
      setUploadSuccess('');
      setUploadError('File is too large. Maximum allowed size is 10MB.');
      return;
    }
    setUploadError('');
    uploadMutation.mutate(file);
  };

  const handleView = async (s: MilestoneSummary) => {
    setActionError('');
    const win = window.open('', '_blank');
    try {
      const result = await api.fetchSummaryFile(s.id, s.milestone_id, 'inline');
      const url = URL.createObjectURL(result.blob);
      if (win) win.location.href = url;
      else window.location.href = url;
      window.setTimeout(() => URL.revokeObjectURL(url), 30000);
    } catch (err) {
      if (win) win.close();
      setActionError(err instanceof ApiError ? err.message : 'Failed to open file.');
    }
  };

  const handleDownload = async (s: MilestoneSummary) => {
    setActionError('');
    try {
      const result = await api.fetchSummaryFile(s.id, s.milestone_id, 'attachment');
      const url = URL.createObjectURL(result.blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = result.filename || s.filename;
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      window.setTimeout(() => URL.revokeObjectURL(url), 5000);
    } catch (err) {
      setActionError(err instanceof ApiError ? err.message : 'Failed to download file.');
    }
  };

  return (
    <div
      className={embedded ? '' : 'mt-4 pt-4 border-t border-slate-100 dark:border-slate-800/60'}
      onClick={e => e.stopPropagation()}
    >
      <div className="flex items-center justify-between gap-3">
        <h5 className="text-xs font-bold text-slate-400 uppercase tracking-wider flex items-center gap-1.5">
          <FileText className="w-3.5 h-3.5" /> Milestone Summaries
          {summaries.length > 0 && <span className="text-slate-300 dark:text-slate-500">({summaries.length})</span>}
        </h5>
        {canUpload && (
          <>
            <input
              ref={fileInputRef}
              type="file"
              accept=".pdf,.doc,.docx,.txt"
              className="hidden"
              onChange={onFileSelected}
            />
            <button
              onClick={() => fileInputRef.current?.click()}
              disabled={uploadMutation.isPending}
              className="bg-primary hover:bg-blue-700 disabled:bg-blue-400 text-white px-3 py-1.5 rounded-lg text-xs font-semibold flex items-center gap-1.5 transition-colors"
            >
              {uploadMutation.isPending ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <UploadCloud className="w-3.5 h-3.5" />}
              {uploadMutation.isPending ? 'Uploading...' : (summaries.some(s => s.uploader_id === user?.uid) ? 'Upload More' : 'Submit Summary')}
            </button>
          </>
        )}
      </div>

      {isLoading && (
        <div className="flex justify-center py-3">
          <div className="w-4 h-4 border-2 border-primary border-t-transparent rounded-full animate-spin"></div>
        </div>
      )}

      {uploadSuccess && (
        <div className="mt-3 flex items-center gap-2 text-xs text-emerald-600 dark:text-emerald-400 font-medium">
          <CheckCircle2 className="w-4 h-4" /> {uploadSuccess}
        </div>
      )}
      {(uploadError || actionError) && (
        <div className="mt-3 flex items-center gap-2 text-xs text-red-600 dark:text-red-400 font-medium">
          <AlertCircle className="w-4 h-4 shrink-0" /> {uploadError || actionError}
        </div>
      )}

      {!isLoading && summaries.length > 0 && (
        <div className="mt-3 space-y-2">
          {summaries.map(s => (
            <div key={s.id} className="flex items-center justify-between gap-2 bg-slate-50 dark:bg-slate-800/60 border border-slate-200 dark:border-slate-700 rounded-xl px-3 py-2">
              <div className="min-w-0">
                <p className="text-xs font-semibold text-slate-700 dark:text-slate-200 truncate" title={s.filename}>{s.filename}</p>
                <p className="text-[10px] text-slate-400">
                  {s.uploader_name} · {s.created_at ? new Date(s.created_at).toLocaleString() : ''} · {formatBytes(s.size)}
                </p>
              </div>
              <div className="flex items-center gap-1 shrink-0">
                <button onClick={() => handleView(s)} className="p-1.5 text-slate-500 hover:text-primary rounded-lg hover:bg-slate-200/60 dark:hover:bg-slate-700" title="View">
                  <Eye className="w-3.5 h-3.5" />
                </button>
                <button onClick={() => handleDownload(s)} className="p-1.5 text-slate-500 hover:text-primary rounded-lg hover:bg-slate-200/60 dark:hover:bg-slate-700" title="Download">
                  <Download className="w-3.5 h-3.5" />
                </button>
              </div>
            </div>
          ))}
        </div>
      )}

      {!isLoading && summaries.length === 0 && (
        <p className="mt-2 text-[11px] text-slate-400">No summaries submitted yet{canUpload ? ' — click above to upload' : ''}.</p>
      )}
    </div>
  );
}
