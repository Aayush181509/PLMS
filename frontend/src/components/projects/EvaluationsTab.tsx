import { useMemo, useState } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { api } from '../../lib/api';
import { ApiError } from '../../api/client';
import { useAuthStore } from '../../store/authStore';
import {
  EVALUATION_SECTIONS,
  EVALUATION_TOTAL_MAX,
  EVALUATION_REMARK_MAX_LENGTH,
} from '../../lib/evaluations';
import { Award, Pencil, X, CheckCircle2, Loader2, AlertCircle } from 'lucide-react';
import type {
  ProjectEvaluation,
  ProjectEvaluationPayload,
  EvaluationSectionKey,
} from '../../types';

type Draft = Record<EvaluationSectionKey, { score: string; remarks: string }>;

function emptyDraft(): Draft {
  return EVALUATION_SECTIONS.reduce((acc, section) => {
    acc[section.key] = { score: '0', remarks: '' };
    return acc;
  }, {} as Draft);
}

function draftFrom(evaluation: ProjectEvaluation | null): Draft {
  if (!evaluation) return emptyDraft();
  return EVALUATION_SECTIONS.reduce((acc, section) => {
    acc[section.key] = {
      score: String(evaluation[`${section.key}_score` as keyof ProjectEvaluation] ?? 0),
      remarks: (evaluation[`${section.key}_remarks` as keyof ProjectEvaluation] as string) || '',
    };
    return acc;
  }, {} as Draft);
}

interface EvaluationsTabProps {
  projectId: string;
}

export function EvaluationsTab({ projectId }: EvaluationsTabProps) {
  const user = useAuthStore(s => s.user);
  const queryClient = useQueryClient();

  // Only faculty may edit. This mirrors the backend gate; the server re-checks
  // the role on every write, so hiding the UI is a convenience, not the control.
  const canEdit = user?.role === 'faculty';

  const [isEditing, setIsEditing] = useState(false);
  const [draft, setDraft] = useState<Draft>(emptyDraft);
  const [formError, setFormError] = useState('');

  const { data: evaluation, isLoading, isError, error, refetch } = useQuery({
    queryKey: ['project-evaluation', projectId],
    queryFn: () => api.getProjectEvaluation(projectId),
  });

  const saveMutation = useMutation({
    mutationFn: (payload: ProjectEvaluationPayload) => api.saveProjectEvaluation(projectId, payload),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['project-evaluation', projectId] });
      setIsEditing(false);
      setFormError('');
    },
  });

  // The draft is only read while editing, and is (re)seeded on every transition
  // into or out of edit mode — so no effect is needed to keep it in sync with
  // the server. The read-only view always renders straight from `evaluation`.
  const startEditing = () => {
    setDraft(draftFrom(evaluation ?? null));
    setFormError('');
    saveMutation.reset();
    setIsEditing(true);
  };

  const cancelEditing = () => {
    setDraft(draftFrom(evaluation ?? null));
    setFormError('');
    saveMutation.reset();
    setIsEditing(false);
  };

  const total = useMemo(
    () =>
      EVALUATION_SECTIONS.reduce((sum, section) => {
        const value = Number(draft[section.key].score);
        return sum + (Number.isFinite(value) ? value : 0);
      }, 0),
    [draft]
  );

  const handleSave = () => {
    const errors: string[] = [];
    const payload: ProjectEvaluationPayload = {};

    for (const section of EVALUATION_SECTIONS) {
      const { score, remarks } = draft[section.key];
      const trimmedScore = score.trim();

      if (trimmedScore === '' || !Number.isFinite(Number(trimmedScore))) {
        errors.push(`${section.label} score must be a number.`);
      } else {
        const value = Number(trimmedScore);
        if (!Number.isInteger(value)) {
          errors.push(`${section.label} score must be a whole number.`);
        } else if (value < 0 || value > section.max) {
          errors.push(`${section.label} score must be between 0 and ${section.max}.`);
        } else {
          (payload as Record<string, number>)[`${section.key}_score`] = value;
        }
      }

      if (remarks.length > EVALUATION_REMARK_MAX_LENGTH) {
        errors.push(
          `${section.label} remarks must be ${EVALUATION_REMARK_MAX_LENGTH} characters or fewer.`
        );
      } else {
        (payload as Record<string, string>)[`${section.key}_remarks`] = remarks.trim();
      }
    }

    if (errors.length > 0) {
      setFormError(errors.join(' '));
      return;
    }

    setFormError('');
    saveMutation.mutate(payload);
  };

  // ── Loading ───────────────────────────────────────────────────────────────
  if (isLoading) {
    return (
      <div className="bg-white dark:bg-panel p-6 rounded-2xl border border-slate-200 dark:border-slate-800 shadow-sm">
        <div className="flex justify-center py-10">
          <Loader2 className="w-6 h-6 animate-spin text-primary" />
        </div>
      </div>
    );
  }

  // ── Error ─────────────────────────────────────────────────────────────────
  if (isError) {
    return (
      <div className="bg-white dark:bg-panel p-6 rounded-2xl border border-slate-200 dark:border-slate-800 shadow-sm space-y-4">
        <h3 className="font-bold text-lg dark:text-white">Final Project Evaluation</h3>
        <div className="flex items-start gap-2 p-3 rounded-xl bg-red-50 dark:bg-red-950/30 border border-red-200 dark:border-red-900 text-sm text-red-700 dark:text-red-400">
          <AlertCircle className="w-4 h-4 mt-0.5 shrink-0" />
          <span>{error instanceof ApiError ? error.message : 'Failed to load the evaluation.'}</span>
        </div>
        <button
          onClick={() => refetch()}
          className="px-3 py-1.5 rounded-lg text-xs font-semibold bg-slate-100 dark:bg-slate-800 text-slate-700 dark:text-slate-200 hover:bg-slate-200 dark:hover:bg-slate-700 transition-colors"
        >
          Try again
        </button>
      </div>
    );
  }

  // ── Empty state ───────────────────────────────────────────────────────────
  if (!evaluation && !isEditing) {
    return (
      <div className="bg-white dark:bg-panel p-6 rounded-2xl border border-slate-200 dark:border-slate-800 shadow-sm space-y-6">
        <div className="flex flex-col sm:flex-row justify-between items-start sm:items-center gap-4">
          <h3 className="font-bold text-lg dark:text-white">Final Project Evaluation</h3>
          {canEdit && (
            <button
              onClick={startEditing}
              className="bg-primary hover:bg-blue-700 text-white px-3 py-1.5 rounded-lg text-sm font-medium flex items-center gap-1.5 transition-colors"
            >
              <Pencil className="w-4 h-4" /> Edit evaluation
            </button>
          )}
        </div>
        <div className="text-center py-10 bg-slate-50 dark:bg-slate-900/50 rounded-xl border border-slate-200 dark:border-slate-800">
          <Award className="w-12 h-12 text-slate-300 mx-auto mb-3" />
          <p className="text-slate-500 text-sm">No evaluation yet</p>
          <p className="text-slate-400 text-xs mt-1">
            {canEdit
              ? 'Use "Edit evaluation" to score this project across all seven sections.'
              : 'Evaluations will appear here once faculty submit the grading rubric.'}
          </p>
        </div>
      </div>
    );
  }

  // ── Read / edit view ──────────────────────────────────────────────────────
  return (
    <div className="space-y-6 animate-fade-in">
      <div className="bg-white dark:bg-panel p-6 rounded-2xl border border-slate-200 dark:border-slate-800 shadow-sm space-y-6">
        <div className="flex flex-col sm:flex-row justify-between items-start sm:items-center gap-4">
          <div>
            <h3 className="font-bold text-lg dark:text-white">Final Project Evaluation</h3>
            {evaluation && (
              <p className="text-xs text-slate-500 mt-1">
                {evaluation.evaluated_by_name
                  ? `Last updated by ${evaluation.evaluated_by_name}`
                  : 'Not yet evaluated'}
                {evaluation.updated_at && ` · ${new Date(evaluation.updated_at).toLocaleString()}`}
              </p>
            )}
          </div>

          {canEdit && !isEditing && (
            <button
              onClick={startEditing}
              className="bg-primary hover:bg-blue-700 text-white px-3 py-1.5 rounded-lg text-sm font-medium flex items-center gap-1.5 transition-colors"
            >
              <Pencil className="w-4 h-4" /> Edit evaluation
            </button>
          )}

          {canEdit && isEditing && (
            <div className="flex items-center gap-2">
              <button
                onClick={cancelEditing}
                disabled={saveMutation.isPending}
                className="px-3 py-1.5 rounded-lg text-sm font-medium text-slate-600 dark:text-slate-300 bg-slate-100 dark:bg-slate-800 hover:bg-slate-200 dark:hover:bg-slate-700 flex items-center gap-1.5 transition-colors disabled:opacity-60"
              >
                <X className="w-4 h-4" /> Cancel
              </button>
              <button
                onClick={handleSave}
                disabled={saveMutation.isPending}
                className="bg-primary hover:bg-blue-700 disabled:bg-blue-400 text-white px-3 py-1.5 rounded-lg text-sm font-semibold flex items-center gap-1.5 transition-colors"
              >
                {saveMutation.isPending ? (
                  <Loader2 className="w-4 h-4 animate-spin" />
                ) : (
                  <CheckCircle2 className="w-4 h-4" />
                )}
                {saveMutation.isPending ? 'Saving...' : 'Save evaluation'}
              </button>
            </div>
          )}
        </div>

        {(formError || saveMutation.isError) && (
          <div className="flex items-start gap-2 p-3 rounded-xl bg-red-50 dark:bg-red-950/30 border border-red-200 dark:border-red-900 text-sm text-red-700 dark:text-red-400">
            <AlertCircle className="w-4 h-4 mt-0.5 shrink-0" />
            <span>
              {formError ||
                (saveMutation.error instanceof ApiError
                  ? saveMutation.error.message
                  : 'Failed to save the evaluation.')}
            </span>
          </div>
        )}

        {/* Total */}
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 p-4 rounded-xl bg-slate-50 dark:bg-slate-800/50 border border-slate-200 dark:border-slate-800">
          <div>
            <p className="text-xs font-bold text-slate-400 uppercase tracking-wider">Total Score</p>
            <p className="text-sm text-slate-500 dark:text-slate-400 mt-0.5">
              {isEditing ? 'Live total of the scores entered below' : 'Sum of all seven sections'}
            </p>
          </div>
          <div className="flex items-center gap-3">
            <div className="w-40 bg-slate-200 dark:bg-slate-700 h-2.5 rounded-full overflow-hidden">
              <div
                className="bg-primary h-full rounded-full transition-all duration-300"
                style={{
                  width: `${Math.min(
                    100,
                    ((isEditing ? total : evaluation?.total_score ?? 0) / EVALUATION_TOTAL_MAX) * 100
                  )}%`,
                }}
              ></div>
            </div>
            <span className="text-2xl font-bold dark:text-white whitespace-nowrap">
              {isEditing ? total : evaluation?.total_score ?? 0}
              <span className="text-sm font-semibold text-slate-400"> / {EVALUATION_TOTAL_MAX}</span>
            </span>
          </div>
        </div>

        {/* Sections */}
        <div className="space-y-4">
          {EVALUATION_SECTIONS.map(section => {
            const isReadOnly = !isEditing;
            const score = isEditing
              ? draft[section.key].score
              : String((evaluation?.[`${section.key}_score` as keyof ProjectEvaluation] as number) ?? 0);
            const remarks = isEditing
              ? draft[section.key].remarks
              : ((evaluation?.[`${section.key}_remarks` as keyof ProjectEvaluation] as string) || '');
            const numeric = Number(score);
            const valid = Number.isFinite(numeric) && numeric >= 0 && numeric <= section.max;
            const percent = valid ? Math.round((numeric / section.max) * 100) : 0;

            return (
              <div
                key={section.key}
                className="p-4 rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-panel space-y-3"
              >
                <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                  <div className="min-w-0">
                    <h4 className="text-sm font-bold dark:text-white">{section.label}</h4>
                    <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">
                      {section.description}
                    </p>
                  </div>

                  {isReadOnly ? (
                    <span className="text-sm font-bold dark:text-white whitespace-nowrap">
                      {score}
                      <span className="text-slate-400 font-semibold"> / {section.max}</span>
                    </span>
                  ) : (
                    <div className="flex items-center gap-2 shrink-0">
                      <input
                        type="number"
                        inputMode="numeric"
                        min={0}
                        max={section.max}
                        step={1}
                        value={score}
                        onChange={e =>
                          setDraft(prev => ({
                            ...prev,
                            [section.key]: { ...prev[section.key], score: e.target.value },
                          }))
                        }
                        aria-label={`${section.label} score`}
                        className={`w-20 px-3 py-1.5 text-sm rounded-lg border bg-white dark:bg-slate-800 dark:text-white outline-none focus:ring-2 focus:ring-primary ${
                          valid
                            ? 'border-slate-300 dark:border-slate-600'
                            : 'border-red-400 dark:border-red-500'
                        }`}
                      />
                      <span className="text-sm font-semibold text-slate-400">/ {section.max}</span>
                    </div>
                  )}
                </div>

                <div className="w-full bg-slate-100 dark:bg-slate-800 h-2 rounded-full overflow-hidden">
                  <div
                    className="bg-primary h-full rounded-full transition-all duration-300"
                    style={{ width: `${percent}%` }}
                  ></div>
                </div>

                {isReadOnly ? (
                  remarks ? (
                    <p className="text-xs text-slate-600 dark:text-slate-300 leading-relaxed bg-slate-50 dark:bg-slate-800/40 p-3 rounded-lg whitespace-pre-line">
                      {remarks}
                    </p>
                  ) : (
                    <p className="text-xs text-slate-400 italic">No remarks for this section.</p>
                  )
                ) : (
                  <textarea
                    rows={2}
                    value={remarks}
                    maxLength={EVALUATION_REMARK_MAX_LENGTH}
                    placeholder={`Remarks for ${section.label.toLowerCase()}...`}
                    onChange={e =>
                      setDraft(prev => ({
                        ...prev,
                        [section.key]: { ...prev[section.key], remarks: e.target.value },
                      }))
                    }
                    aria-label={`${section.label} remarks`}
                    className="w-full p-3 text-xs rounded-lg border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 dark:text-white outline-none focus:ring-2 focus:ring-primary resize-none"
                  ></textarea>
                )}
              </div>
            );
          })}
        </div>

        {!canEdit && (
          <p className="text-xs text-slate-400">
            This evaluation is read-only. Only faculty can edit scores and remarks.
          </p>
        )}
      </div>
    </div>
  );
}
