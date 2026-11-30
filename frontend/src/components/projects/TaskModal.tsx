import { useState, useEffect } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { api } from '../../lib/api';
import { useAuthStore } from '../../store/authStore';
import { X } from 'lucide-react';
import type { Task, TaskPriority, TaskStatus, Milestone } from '../../types';

interface TaskModalProps {
  isOpen: boolean;
  onClose: () => void;
  task: Task | null;
  projectId: string;
  orgId: string;
  milestones: Milestone[];
  teamMembers: any[];
  tasks: Task[]; // For dependency selection
}

export function TaskModal({ isOpen, onClose, task, projectId, orgId, milestones, teamMembers, tasks }: TaskModalProps) {
  const queryClient = useQueryClient();
  const user = useAuthStore(s => s.user);

  const isStudent = user?.role === 'student';
  const isAssigned = !!user && !!task && (
    (user.uid && task.assignee_id === user.uid) ||
    (user.name && task.assignee === user.name) ||
    (user.email && task.assignee === user.email)
  );
  const canChangeStatus = !isStudent || isAssigned;

  const [taskTitle, setTaskTitle] = useState('');
  const [taskDesc, setTaskDesc] = useState('');
  const [taskAssignee, setTaskAssignee] = useState('');
  const [taskPriority, setTaskPriority] = useState<TaskPriority>('Medium');
  const [taskDeadline, setTaskDeadline] = useState('');
  const [taskStatus, setTaskStatus] = useState<TaskStatus>('To Do');
  const [taskMilestoneId, setTaskMilestoneId] = useState('');
  const [taskDeps, setTaskDeps] = useState<string[]>([]);

  useEffect(() => {
    if (task) {
      setTaskTitle(task.task_title || task.title || '');
      setTaskDesc(task.description || '');
      setTaskAssignee(task.assignee_id || task.assignee || '');
      setTaskPriority(task.priority || 'Medium');
      setTaskDeadline(task.deadline || task.dueDate || '');
      setTaskStatus(task.status || 'To Do');
      setTaskMilestoneId(task.milestone_id || '');
      setTaskDeps(task.dependencies || []);
    } else {
      setTaskTitle('');
      setTaskDesc('');
      setTaskAssignee('');
      setTaskPriority('Medium');
      setTaskDeadline('');
      setTaskStatus('To Do');
      setTaskMilestoneId('');
      setTaskDeps([]);
    }
  }, [task]);

  const createTaskMutation = useMutation({
    mutationFn: (t: Omit<Task, 'id' | 'task_id'>) => api.createTask(t),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['tasks'] });
      queryClient.invalidateQueries({ queryKey: ['tasks-by-milestone'] });
      queryClient.invalidateQueries({ queryKey: ['milestones'] });
      onClose();
    }
  });

  const updateTaskMutation = useMutation({
    mutationFn: (args: { id: string, data: Partial<Task> }) => api.updateTask(args.id, args.data),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['tasks'] });
      queryClient.invalidateQueries({ queryKey: ['tasks-by-milestone'] });
      queryClient.invalidateQueries({ queryKey: ['milestones'] });
      onClose();
    }
  });

  const getMilestoneDeadlineWarning = (dl: string, msId: string) => {
    const ms = milestones.find(m => (m.id || m.milestone_id) === msId);
    if (ms && dl && ms.deadline && new Date(dl) > new Date(ms.deadline)) {
      return `Warning: Task deadline (${dl}) exceeds Milestone deadline (${ms.deadline})`;
    }
    return null;
  };

  const handleDependencyChange = (depId: string) => {
    if (taskDeps.includes(depId)) {
      setTaskDeps(taskDeps.filter(id => id !== depId));
    } else {
      setTaskDeps([...taskDeps, depId]);
    }
  };

  if (!isOpen) return null;

  return (
    <div className="fixed inset-0 bg-black/50 z-50 flex items-center justify-center backdrop-blur-sm">
      <div className="bg-white dark:bg-panel p-6 rounded-2xl shadow-2xl w-full max-w-md border border-slate-200 dark:border-slate-700 animate-fade-in max-h-[90vh] overflow-y-auto">
        <div className="flex justify-between items-center mb-6 sticky top-0 bg-white dark:bg-panel pb-2 z-10 border-b border-slate-100 dark:border-slate-800">
          <h3 className="text-lg font-bold dark:text-white">{task ? 'Edit Task' : 'Add Task'}</h3>
          <button onClick={onClose} className="text-slate-400 hover:text-slate-600 dark:hover:text-white"><X className="w-5 h-5" /></button>
        </div>
        <form onSubmit={e => {
          e.preventDefault();
          const warning = getMilestoneDeadlineWarning(taskDeadline, taskMilestoneId);
          if (warning && !window.confirm(`${warning}\n\nDo you want to proceed anyway?`)) {
            return;
          }

          const payload = {
            orgId,
            projectId: projectId,
            milestone_id: taskMilestoneId,
            title: taskTitle,
            task_title: taskTitle,
            description: taskDesc,
            assignee: taskAssignee,
            assignee_id: taskAssignee,
            priority: taskPriority,
            deadline: taskDeadline,
            dueDate: taskDeadline,
            status: taskStatus,
            dependencies: taskDeps,
            created_at: task ? task.created_at : new Date().toISOString(),
            updated_at: new Date().toISOString()
          };

          if (task) {
            updateTaskMutation.mutate({ id: task.id, data: payload });
          } else {
            createTaskMutation.mutate(payload);
          }
        }} className="space-y-4">
          <div>
            <label className="block text-sm font-medium mb-1 dark:text-slate-200">Task Title</label>
            <input type="text" value={taskTitle} onChange={e => setTaskTitle(e.target.value)} required
              className="w-full px-4 py-2 rounded-lg border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 dark:text-white focus:ring-2 focus:ring-primary outline-none" />
          </div>
          <div>
            <label className="block text-sm font-medium mb-1 dark:text-slate-200">Description</label>
            <textarea rows={2} value={taskDesc} onChange={e => setTaskDesc(e.target.value)} required
              className="w-full px-4 py-2 rounded-lg border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 dark:text-white focus:ring-2 focus:ring-primary outline-none resize-none"></textarea>
          </div>
          <div>
            <label className="block text-sm font-medium mb-1 dark:text-slate-200">
              Belongs to Milestone {isStudent && <span className="text-xs text-slate-400 font-normal">(Faculty/Mentor only)</span>}
            </label>
            <select disabled={isStudent} value={taskMilestoneId} onChange={e => setTaskMilestoneId(e.target.value)}
              className="w-full px-4 py-2 rounded-lg border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 dark:text-white focus:ring-2 focus:ring-primary outline-none disabled:opacity-60 disabled:cursor-not-allowed">
              <option value="">-- No Milestone / Unassigned --</option>
              {milestones.map(m => (
                <option key={m.id || m.milestone_id} value={m.id || m.milestone_id}>{m.title}</option>
              ))}
            </select>
          </div>
          <div className="grid grid-cols-2 gap-4">
            <div>
              <label className="block text-sm font-medium mb-1 dark:text-slate-200">Assignee</label>
              <select value={taskAssignee} onChange={e => setTaskAssignee(e.target.value)}
                className="w-full px-4 py-2 rounded-lg border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 dark:text-white focus:ring-2 focus:ring-primary outline-none">
                <option value="">-- Unassigned --</option>
                {teamMembers.map((m: any) => (
                  <option key={m.user_id || m.id || m.email} value={m.user_id || m.id || m.full_name || m.name}>
                    {m.full_name || m.name || m.email} {m.role ? `(${m.role})` : ''}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="block text-sm font-medium mb-1 dark:text-slate-200">Priority</label>
              <select value={taskPriority} onChange={e => setTaskPriority(e.target.value as TaskPriority)}
                className="w-full px-4 py-2 rounded-lg border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 dark:text-white focus:ring-2 focus:ring-primary outline-none">
                <option value="Low">Low</option>
                <option value="Medium">Medium</option>
                <option value="High">High</option>
                <option value="Critical">Critical</option>
              </select>
            </div>
          </div>
          <div className="grid grid-cols-2 gap-4">
            <div>
              <label className="block text-xs font-semibold mb-1 text-slate-500">Deadline</label>
              <input type="date" value={taskDeadline} onChange={e => setTaskDeadline(e.target.value)} required
                className="w-full px-3 py-1.5 text-sm rounded border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 dark:text-white outline-none" />
            </div>
            {task && (
              <div>
                <label className="block text-xs font-semibold mb-1 text-slate-500">Status</label>
                <select disabled={!canChangeStatus} value={taskStatus} onChange={e => setTaskStatus(e.target.value as TaskStatus)}
                  className="w-full px-3 py-1.5 text-sm rounded border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 dark:text-white outline-none disabled:opacity-60 disabled:cursor-not-allowed">
                  <option value="To Do">To Do</option>
                  <option value="In Progress">In Progress</option>
                  <option value="Completed">Completed</option>
                </select>
              </div>
            )}
          </div>
          
          {/* Dependencies Selection */}
          {tasks && tasks.length > 0 && (
            <div className="pt-2">
              <label className="block text-sm font-medium mb-2 dark:text-slate-200">Dependencies (Optional)</label>
              <div className="max-h-32 overflow-y-auto space-y-2 border border-slate-200 dark:border-slate-700 rounded-lg p-2 bg-slate-50 dark:bg-slate-900/50">
                {tasks.filter(t => t.id !== task?.id).map(t => (
                  <label key={t.id} className="flex items-center gap-2 text-sm text-slate-700 dark:text-slate-300 cursor-pointer">
                    <input type="checkbox" checked={taskDeps.includes(t.id)} onChange={() => handleDependencyChange(t.id)}
                      className="rounded border-slate-300 text-primary focus:ring-primary" />
                    <span className="line-clamp-1">{t.task_title}</span>
                  </label>
                ))}
              </div>
            </div>
          )}

          <button type="submit" disabled={createTaskMutation.isPending || updateTaskMutation.isPending}
            className="w-full bg-primary hover:bg-blue-700 text-white font-medium py-2 rounded-lg transition-colors mt-4">
            {task ? 'Save Changes' : 'Create Task'}
          </button>
        </form>
      </div>
    </div>
  );
}
