import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { X, Calendar, User, AlertCircle, CheckCircle2, Clock, Paperclip, History, ArrowRight, Loader2 } from 'lucide-react';
import { api } from '../../lib/api';
import type { Milestone, Task, TaskMilestoneHistoryEntry } from '../../types';

interface TaskDetailModalProps {
  isOpen: boolean;
  onClose: () => void;
  task: Task | null;
  milestoneTitle?: string;
  milestones?: Milestone[];
  canEdit?: boolean;
}

function formatDate(iso: string): string {
  if (!iso) return '';
  const d = new Date(iso);
  if (isNaN(d.getTime())) return iso;
  return d.toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' });
}

function describeMove(h: TaskMilestoneHistoryEntry, numbered: (id: string | null, title: string) => string): string {
  const from = h.from_milestone_id ? numbered(h.from_milestone_id, h.from_milestone_title || 'No milestone') : (h.from_milestone_title || 'No milestone');
  const to = h.to_milestone_id ? numbered(h.to_milestone_id, h.to_milestone_title || 'No milestone') : (h.to_milestone_title || 'No milestone');
  if (h.from_milestone_title && h.to_milestone_title) return `Moved from ${from} → ${to}`;
  if (h.to_milestone_title) return `Assigned to ${to}`;
  if (h.from_milestone_title) return `Removed from ${from}`;
  return 'Milestone changed';
}

export function TaskDetailModal({ isOpen, onClose, task, milestoneTitle, milestones = [], canEdit = false }: TaskDetailModalProps) {
  const queryClient = useQueryClient();
  const taskId = task?.id || '';
  const projectId = task?.projectId || '';

  const [currentMilestoneId, setCurrentMilestoneId] = useState(task?.milestone_id || '');
  const [pendingMove, setPendingMove] = useState<{ targetId: string; targetTitle: string } | null>(null);
  const [moveSuccess, setMoveSuccess] = useState('');

  const { data: history = [], isLoading: historyLoading } = useQuery({
    queryKey: ['task-history', taskId],
    queryFn: () => api.getTaskMilestoneHistory(taskId),
    enabled: !!taskId,
  });

  const moveMutation = useMutation({
    mutationFn: (targetId: string) => api.updateTask(taskId, { milestone_id: targetId || null }),
    onSuccess: (_data, targetId) => {
      setCurrentMilestoneId(targetId);
      const target = milestones.find(m => (m.id || m.milestone_id) === targetId);
      setMoveSuccess(target ? `Moved to "${target.title}"` : 'Moved to "No milestone"');
      queryClient.invalidateQueries({ queryKey: ['tasks', projectId] });
      queryClient.invalidateQueries({ queryKey: ['tasks-by-milestone'] });
      queryClient.invalidateQueries({ queryKey: ['milestones', projectId] });
      queryClient.invalidateQueries({ queryKey: ['project', projectId] });
      queryClient.invalidateQueries({ queryKey: ['task-history', taskId] });
    },
  });

  if (!isOpen || !task) return null;

  const currentMilestone = milestones.find(m => (m.id || m.milestone_id) === currentMilestoneId);
  const headerMilestoneLabel = currentMilestone ? currentMilestone.title : (milestoneTitle || '');

  // Progress/submissions tied to the current milestone warrant an explicit
  // confirmation before the task is moved away.
  const taskHasProgress = task.status === 'In Progress' || task.status === 'Completed';
  const milestoneHasProgress = !!currentMilestone && (currentMilestone.completion_percentage || 0) > 0;
  const needsConfirmation = taskHasProgress || milestoneHasProgress;

  // 1-based position of each milestone within the project, so history entries
  // read "Milestone 1: Research -> Milestone 2: Prototype" like the spec.
  const milestoneOrder = new Map<string, number>();
  milestones
    .slice()
    .sort((a, b) => (a.created_at || '').localeCompare(b.created_at || ''))
    .forEach((m, i) => milestoneOrder.set(m.id || m.milestone_id, i + 1));
  const numbered = (id: string | null, title: string) => {
    const n = id ? milestoneOrder.get(id) : undefined;
    return n ? `Milestone ${n}: ${title}` : title;
  };

  function handleMoveSelect(value: string) {
    if (value === currentMilestoneId) return;
    setMoveSuccess('');
    const target = milestones.find(m => (m.id || m.milestone_id) === value);
    const targetTitle = target ? target.title : 'No milestone';
    if (needsConfirmation) {
      setPendingMove({ targetId: value, targetTitle });
    } else {
      moveMutation.mutate(value);
    }
  }

  const priorityColor = 
    task.priority?.toLowerCase() === 'high' || task.priority?.toLowerCase() === 'critical' ? 'bg-red-100 text-red-700 dark:bg-red-900/30 dark:text-red-400 border-red-200 dark:border-red-800' :
    task.priority?.toLowerCase() === 'medium' ? 'bg-amber-100 text-amber-700 dark:bg-amber-900/30 dark:text-amber-400 border-amber-200 dark:border-amber-800' :
    'bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300 border-slate-200 dark:border-slate-700';

  const statusColor = 
    task.status === 'Completed' ? 'bg-emerald-100 text-emerald-700 dark:bg-emerald-900/30 dark:text-emerald-400' :
    task.status === 'In Progress' ? 'bg-blue-100 text-blue-700 dark:bg-blue-900/30 dark:text-blue-400' :
    'bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300';

  return (
    <div className="fixed inset-0 bg-black/50 z-50 flex items-center justify-center p-4 backdrop-blur-sm animate-fade-in">
      <div className="bg-white dark:bg-panel rounded-2xl shadow-2xl w-full max-w-lg border border-slate-200 dark:border-slate-800 overflow-hidden flex flex-col max-h-[90vh]">
        {/* Header */}
        <div className="p-6 border-b border-slate-100 dark:border-slate-800 flex justify-between items-start bg-slate-50/50 dark:bg-slate-900/30">
          <div>
            {headerMilestoneLabel && (
              <span className="text-xs font-semibold text-primary uppercase tracking-wider block mb-1">
                Milestone: {headerMilestoneLabel}
              </span>
            )}
            <h3 className="text-xl font-bold dark:text-white">{task.task_title || task.title}</h3>
          </div>
          <button onClick={onClose} className="text-slate-400 hover:text-slate-600 dark:hover:text-white p-1 rounded-lg hover:bg-slate-100 dark:hover:bg-slate-800 transition-colors">
            <X className="w-5 h-5" />
          </button>
        </div>

        {/* Content */}
        <div className="p-6 space-y-6 overflow-y-auto flex-1">
          {/* Status & Priority Badges */}
          <div className="flex items-center gap-3 flex-wrap">
            <span className={`px-3 py-1 text-xs font-semibold rounded-full flex items-center gap-1.5 ${statusColor}`}>
              {task.status === 'Completed' && <CheckCircle2 className="w-3.5 h-3.5" />}
              {task.status === 'In Progress' && <Clock className="w-3.5 h-3.5" />}
              {task.status === 'To Do' && <AlertCircle className="w-3.5 h-3.5" />}
              {task.status}
            </span>
            <span className={`px-3 py-1 text-xs font-semibold rounded-full border ${priorityColor}`}>
              Priority: {task.priority || 'Medium'}
            </span>
          </div>

          {/* Move to Milestone */}
          {canEdit && (
            <div>
              <label className="block text-xs font-semibold uppercase tracking-wider text-slate-400 dark:text-slate-500 mb-2">
                Move to Milestone
              </label>
              <select
                value={currentMilestoneId}
                onChange={e => handleMoveSelect(e.target.value)}
                disabled={moveMutation.isPending}
                className="w-full px-3 py-2 text-sm rounded-lg border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 dark:text-white focus:ring-2 focus:ring-primary outline-none disabled:opacity-60"
              >
                <option value="">No milestone</option>
                {milestones.map(m => (
                  <option key={m.id || m.milestone_id} value={m.id || m.milestone_id}>{m.title}</option>
                ))}
              </select>
              {moveMutation.isPending && (
                <p className="text-xs text-slate-400 mt-1.5 flex items-center gap-1.5">
                  <Loader2 className="w-3.5 h-3.5 animate-spin" /> Moving task...
                </p>
              )}
              {moveSuccess && (
                <p className="text-xs text-emerald-600 dark:text-emerald-400 mt-1.5 flex items-center gap-1.5">
                  <CheckCircle2 className="w-3.5 h-3.5" /> {moveSuccess}
                </p>
              )}
              {moveMutation.isError && (
                <p className="text-xs text-red-500 mt-1.5">Failed to move task. The milestone may belong to a different project.</p>
              )}
            </div>
          )}

          {/* Description */}
          <div>
            <h4 className="text-xs font-semibold uppercase tracking-wider text-slate-400 dark:text-slate-500 mb-2">Description</h4>
            <p className="text-sm text-slate-700 dark:text-slate-300 whitespace-pre-line leading-relaxed bg-slate-50 dark:bg-slate-900/50 p-4 rounded-xl border border-slate-100 dark:border-slate-800/50">
              {task.description || 'No description provided.'}
            </p>
          </div>

          {/* Key Info Grid */}
          <div className="grid grid-cols-2 gap-4">
            <div className="bg-slate-50 dark:bg-slate-900/40 p-3.5 rounded-xl border border-slate-100 dark:border-slate-800">
              <span className="text-xs text-slate-400 flex items-center gap-1 mb-1">
                <User className="w-3.5 h-3.5" /> Assignee
              </span>
              <span className="text-sm font-semibold text-slate-800 dark:text-slate-200">
                {task.assignee || 'Unassigned'}
              </span>
            </div>

            <div className="bg-slate-50 dark:bg-slate-900/40 p-3.5 rounded-xl border border-slate-100 dark:border-slate-800">
              <span className="text-xs text-slate-400 flex items-center gap-1 mb-1">
                <Calendar className="w-3.5 h-3.5" /> Deadline
              </span>
              <span className="text-sm font-semibold text-slate-800 dark:text-slate-200">
                {task.deadline || 'No deadline'}
              </span>
            </div>
          </div>

          {/* Dependencies if any */}
          {task.dependencies && task.dependencies.length > 0 && (
            <div>
              <h4 className="text-xs font-semibold uppercase tracking-wider text-slate-400 dark:text-slate-500 mb-2">Dependencies</h4>
              <div className="flex flex-wrap gap-2">
                {task.dependencies.map((depId, idx) => (
                  <span key={idx} className="text-xs bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-400 px-2.5 py-1 rounded-md">
                    Task #{depId}
                  </span>
                ))}
              </div>
            </div>
          )}

          {/* Attachments if any */}
          {task.attachments && task.attachments.length > 0 && (
            <div>
              <h4 className="text-xs font-semibold uppercase tracking-wider text-slate-400 dark:text-slate-500 mb-2">Attachments</h4>
              <div className="space-y-1.5">
                {task.attachments.map((att, idx) => (
                  <a key={idx} href={att} target="_blank" rel="noreferrer" className="flex items-center gap-2 text-xs text-primary hover:underline bg-blue-50 dark:bg-blue-900/20 p-2 rounded-lg">
                    <Paperclip className="w-3.5 h-3.5" /> {att}
                  </a>
                ))}
              </div>
            </div>
          )}

          {/* Milestone History / Audit Trail */}
          <div>
            <h4 className="text-xs font-semibold uppercase tracking-wider text-slate-400 dark:text-slate-500 mb-2 flex items-center gap-1.5">
              <History className="w-3.5 h-3.5" /> Milestone History
            </h4>
            {historyLoading ? (
              <div className="text-xs text-slate-400 flex items-center gap-2 py-2">
                <Loader2 className="w-3.5 h-3.5 animate-spin" /> Loading history...
              </div>
            ) : history.length === 0 ? (
              <p className="text-xs text-slate-400 py-2 bg-slate-50 dark:bg-slate-900/40 rounded-lg border border-slate-100 dark:border-slate-800 px-3">
                No milestone changes recorded yet.
              </p>
            ) : (
              <ul className="space-y-2">
                {history.map(h => (
                  <li key={h.id} className="text-xs bg-slate-50 dark:bg-slate-900/40 p-3 rounded-lg border border-slate-100 dark:border-slate-800">
                    <div className="flex items-start gap-2">
                      <ArrowRight className="w-3.5 h-3.5 text-primary mt-0.5 flex-shrink-0" />
                      <div>
                        <p className="font-semibold text-slate-700 dark:text-slate-300">
                          {describeMove(h, numbered)}
                        </p>
                        <p className="text-slate-400 mt-0.5">
                          by {h.changed_by} · {formatDate(h.changed_at)}
                        </p>
                      </div>
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </div>

        {/* Footer */}
        <div className="p-4 border-t border-slate-100 dark:border-slate-800 bg-slate-50/50 dark:bg-slate-900/30 flex justify-end">
          <button onClick={onClose} className="px-4 py-2 bg-slate-200 dark:bg-slate-700 hover:bg-slate-300 dark:hover:bg-slate-600 text-slate-800 dark:text-white rounded-lg text-sm font-medium transition-colors">
            Close
          </button>
        </div>
      </div>

      {/* Move confirmation overlay */}
      {pendingMove && (
        <div className="fixed inset-0 bg-black/60 z-[60] flex items-center justify-center p-4">
          <div className="bg-white dark:bg-panel rounded-2xl shadow-2xl w-full max-w-sm p-6 border border-slate-200 dark:border-slate-700 animate-fade-in">
            <div className="flex items-center gap-2 mb-3">
              <AlertCircle className="w-5 h-5 text-amber-500" />
              <h4 className="text-base font-bold dark:text-white">Move task to another milestone?</h4>
            </div>
            <p className="text-sm text-slate-600 dark:text-slate-300 leading-relaxed">
              This task has progress or submissions tied to{' '}
              <strong className="dark:text-white">{currentMilestone ? currentMilestone.title : milestoneTitle || 'the current milestone'}</strong>.
              Moving it to <strong className="dark:text-white">{pendingMove.targetTitle}</strong> will detach it from the current milestone's progress.
            </p>
            <div className="flex justify-end gap-3 mt-5">
              <button
                onClick={() => setPendingMove(null)}
                className="px-4 py-2 bg-slate-200 dark:bg-slate-700 hover:bg-slate-300 dark:hover:bg-slate-600 text-slate-800 dark:text-white rounded-lg text-sm font-medium transition-colors"
              >
                Cancel
              </button>
              <button
                onClick={() => {
                  moveMutation.mutate(pendingMove.targetId);
                  setPendingMove(null);
                }}
                className="px-4 py-2 bg-primary hover:bg-blue-700 text-white rounded-lg text-sm font-medium transition-colors"
              >
                Move Task
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
