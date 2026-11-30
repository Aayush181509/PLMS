import { useState, useMemo } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { api } from '../lib/api';
import { useAuthStore } from '../store/authStore';
import { TaskModal } from '../components/projects/TaskModal';
import { Plus, Pencil, Trash2, AlertTriangle } from 'lucide-react';
import type { Task, TaskStatus } from '../types';

export function Kanban() {
  const user = useAuthStore(s => s.user);
  const orgId = user?.orgId || '';
  const isAdmin = user?.role === 'admin';
  const isMentor = user?.role === 'mentor';
  const isFaculty = user?.role === 'faculty';
  const isStudent = user?.role === 'student';
  const queryClient = useQueryClient();

  const { data: allProjects, isLoading: projLoading } = useQuery({
    queryKey: ['projects', orgId || 'all'],
    queryFn: () => isAdmin ? api.getProjects() : api.getProjectsByOrg(orgId),
    enabled: !!orgId || isAdmin
  });

  const projects = allProjects || [];

  const [selectedProjectId, setSelectedProjectId] = useState<string>('');
  const [selectedMilestoneFilter, setSelectedMilestoneFilter] = useState<string>('all');

  const selectedProject = projects.find(p => p.id === selectedProjectId);

  const { data: milestones } = useQuery({
    queryKey: ['milestones', selectedProjectId],
    queryFn: () => api.getMilestonesByProject(selectedProjectId),
    enabled: !!selectedProjectId
  });

  const { data: tasks, isLoading: tasksLoading } = useQuery({
    queryKey: ['tasks', selectedProjectId],
    queryFn: () => api.getTasksByProject(selectedProjectId),
    enabled: !!selectedProjectId
  });

  const filteredTasks = useMemo(() => {
    if (!tasks) return [];
    if (selectedMilestoneFilter && selectedMilestoneFilter !== 'all') {
      return tasks.filter(t => t.milestone_id === selectedMilestoneFilter);
    }
    return tasks;
  }, [tasks, selectedMilestoneFilter]);

  const [showTaskModal, setShowTaskModal] = useState(false);
  const [editingTask, setEditingTask] = useState<Task | null>(null);

  const updateTaskMutation = useMutation({
    mutationFn: (args: { id: string, data: Partial<Task> }) => api.updateTask(args.id, args.data),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['tasks', selectedProjectId] })
  });

  const deleteTaskMutation = useMutation({
    mutationFn: (id: string) => api.deleteTask(id),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['tasks', selectedProjectId] })
  });

  const validateTaskStatusChange = (t: Task, newStat: TaskStatus): { valid: boolean; reason?: string } => {
    if (newStat === 'Completed') {
      const incompleteDeps = (t.dependencies || []).map(depId => tasks?.find(tsk => tsk.id === depId)).filter(tsk => tsk && tsk.status !== 'Completed');
      if (incompleteDeps.length > 0) {
        return {
          valid: false,
          reason: `Cannot complete this task because its dependencies (${incompleteDeps.map(td => td?.task_title).join(', ')}) are not completed.`
        };
      }
    }
    return { valid: true };
  };

  const getMilestoneDeadlineWarning = (taskDl: string, msId: string) => {
    const ms = milestones?.find(m => m.milestone_id === msId);
    if (ms && taskDl && ms.deadline && new Date(taskDl) > new Date(ms.deadline)) {
      return `Warning: Task deadline (${taskDl}) exceeds Milestone deadline (${ms.deadline})`;
    }
    return null;
  };

  return (
    <div className="max-w-7xl mx-auto space-y-6">
      <div className="flex flex-col sm:flex-row justify-between items-start sm:items-center gap-4 bg-white dark:bg-panel p-6 rounded-2xl border border-slate-200 dark:border-slate-800 shadow-sm">
        <div>
          <h1 className="text-2xl font-bold dark:text-white">Global Task Board</h1>
          <p className="text-sm text-slate-500 mt-1">Manage and track tasks across your projects.</p>
        </div>
      </div>

      <div className="bg-white dark:bg-panel p-6 rounded-2xl border border-slate-200 dark:border-slate-800">
        <label className="block text-sm font-bold text-slate-700 dark:text-slate-300 mb-2">Select Project</label>
        {projLoading ? (
          <div className="animate-pulse h-10 bg-slate-100 dark:bg-slate-800 rounded-lg w-full max-w-md"></div>
        ) : (
          <select 
            value={selectedProjectId}
            onChange={e => setSelectedProjectId(e.target.value)}
            className="w-full max-w-md px-4 py-2 rounded-lg border border-slate-300 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 dark:text-white"
          >
            <option value="">-- Choose a project --</option>
            {projects.map(p => (
              <option key={p.id} value={p.id}>{p.project_name}</option>
            ))}
          </select>
        )}
      </div>

      {selectedProjectId && (
        <div className="space-y-6 animate-fade-in">
          <div className="flex flex-col sm:flex-row justify-between items-start sm:items-center gap-4 bg-white dark:bg-panel p-4 rounded-xl border border-slate-200 dark:border-slate-800">
            <div>
              <h3 className="font-bold dark:text-white">Task Dependency & Schedule Board</h3>
              <p className="text-xs text-slate-500">Tasks have strict dependency checks — you cannot complete a task if its parent dependencies are incomplete.</p>
            </div>
            <div className="flex flex-wrap items-center gap-3">
              <div className="flex items-center gap-2">
                <label htmlFor="kanban-milestone-filter" className="text-xs font-medium text-slate-600 dark:text-slate-400 whitespace-nowrap">Filter by Milestone:</label>
                <select
                  id="kanban-milestone-filter"
                  value={selectedMilestoneFilter}
                  onChange={(e) => setSelectedMilestoneFilter(e.target.value)}
                  className="px-3 py-1.5 text-xs rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 text-slate-700 dark:text-slate-200 outline-none focus:ring-2 focus:ring-primary"
                >
                  <option value="all">All Milestones</option>
                  {(milestones || []).map(m => (
                    <option key={m.id || m.milestone_id} value={m.id || m.milestone_id}>
                      {m.title}
                    </option>
                  ))}
                </select>
              </div>
              {(isAdmin || isMentor || isFaculty || isStudent) && (
                <button onClick={() => { setEditingTask(null); setShowTaskModal(true); }} className="bg-primary hover:bg-blue-700 text-white px-3 py-1.5 rounded-lg text-xs font-semibold flex items-center gap-1.5 transition-colors">
                  <Plus className="w-4 h-4" /> Add Task
                </button>
              )}
            </div>
          </div>

          {tasksLoading ? (
            <div className="flex justify-center p-12">
              <div className="animate-spin w-8 h-8 border-4 border-primary border-t-transparent rounded-full"></div>
            </div>
          ) : (
            <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-6">
              {(['To Do', 'In Progress', 'Completed'] as TaskStatus[]).map(columnStatus => {
                const colTasks = filteredTasks.filter(t => t.status === columnStatus);
                return (
                  <div key={columnStatus} className="bg-slate-50 dark:bg-slate-900/50 p-4 rounded-2xl border border-slate-200 dark:border-slate-800 space-y-4 flex flex-col min-h-[400px]">
                    <div className="flex justify-between items-center">
                      <span className="font-bold text-sm text-slate-700 dark:text-slate-300 capitalize">{columnStatus}</span>
                      <span className="bg-slate-200 dark:bg-slate-800 text-slate-600 dark:text-slate-400 text-xs px-2 py-0.5 rounded-full font-bold">{colTasks.length}</span>
                    </div>

                    <div className="space-y-3 flex-1 overflow-y-auto max-h-[600px] pr-1">
                      {colTasks.length === 0 ? (
                        <div className="text-center py-8 text-xs text-slate-400">Empty</div>
                      ) : (
                        colTasks.map(t => {
                          const dlWarning = getMilestoneDeadlineWarning(t.deadline, t.milestone_id);
                          return (
                            <div key={t.id} className="bg-white dark:bg-panel p-4 rounded-xl border border-slate-200 dark:border-slate-800 shadow-sm space-y-3 group hover:border-primary transition-all">
                              <div className="flex justify-between items-start">
                                <span className={`px-2 py-0.5 text-[10px] font-bold rounded capitalize ${
                                  t.priority === 'Critical' ? 'bg-red-100 text-red-700' :
                                  t.priority === 'High' ? 'bg-orange-100 text-orange-700' :
                                  'bg-slate-100 text-slate-600'
                                }`}>
                                  {t.priority}
                                </span>
                                {(isAdmin || isMentor || isFaculty || (isStudent && (t.assignee === user?.name || t.assignee === user?.email))) && (
                                  <div className="flex gap-1 opacity-0 group-hover:opacity-100 transition-opacity">
                                    <button onClick={() => { setEditingTask(t); setShowTaskModal(true); }} className="text-slate-400 hover:text-primary"><Pencil className="w-3.5 h-3.5" /></button>
                                    <button onClick={() => { if (confirm("Delete task?")) deleteTaskMutation.mutate(t.id); }} className="text-red-400 hover:text-red-600"><Trash2 className="w-3.5 h-3.5" /></button>
                                  </div>
                                )}
                              </div>

                              <div>
                                <h5 className="font-bold text-sm text-slate-900 dark:text-slate-100 line-clamp-1">{t.task_title || t.title}</h5>
                                <p className="text-xs text-slate-500 mt-1 line-clamp-2">{t.description}</p>
                              </div>

                              {t.dependencies && t.dependencies.length > 0 && (
                                <div className="pt-2 border-t border-slate-100 dark:border-slate-800 space-y-1">
                                  <span className="text-[10px] font-bold text-slate-400 block">Depends on:</span>
                                  <div className="flex flex-wrap gap-1">
                                    {t.dependencies.map(depId => {
                                      const depTask = tasks?.find(tsk => tsk.id === depId);
                                      return (
                                        <span key={depId} className={`text-[9px] px-1.5 py-0.5 rounded font-medium ${depTask?.status === 'Completed' ? 'bg-emerald-100 text-emerald-700 dark:bg-emerald-900/30 dark:text-emerald-400' : 'bg-orange-100 text-orange-700 dark:bg-orange-900/30 dark:text-orange-400'}`}>
                                          {depTask?.task_title || depTask?.title || 'Unknown Task'}
                                        </span>
                                      );
                                    })}
                                  </div>
                                </div>
                              )}

                              {dlWarning && (
                                <div className="flex items-center gap-1.5 p-2 bg-orange-50 text-orange-700 rounded-lg text-[10px] font-medium border border-orange-200">
                                  <AlertTriangle className="w-3.5 h-3.5 shrink-0" />
                                  <span>{dlWarning}</span>
                                </div>
                              )}

                              <div className="flex justify-between items-center pt-2 border-t border-slate-100 dark:border-slate-800 text-[10px] text-slate-500">
                                <span className="font-semibold">{t.assignee}</span>
                                {(() => {
                                  const isAssigned = !!user && (
                                    (user.uid && t.assignee_id === user.uid) ||
                                    (user.name && t.assignee === user.name) ||
                                    (user.email && t.assignee === user.email)
                                  );
                                  const canChangeStatus = isAdmin || isMentor || isFaculty || (isStudent && isAssigned);
                                  return (
                                    <select disabled={!canChangeStatus} value={t.status} onChange={e => {
                                      const newStat = e.target.value as TaskStatus;
                                      const validation = validateTaskStatusChange(t, newStat);
                                      if (!validation.valid) {
                                        alert(validation.reason);
                                        return;
                                      }
                                      updateTaskMutation.mutate({ id: t.id, data: { status: newStat } });
                                    }} className="bg-slate-50 dark:bg-slate-800 text-[10px] font-bold border border-slate-200 dark:border-slate-700 rounded p-1 outline-none text-slate-600 dark:text-slate-300 disabled:opacity-60 disabled:cursor-not-allowed">
                                      <option value="To Do">To Do</option>
                                      <option value="In Progress">In Progress</option>
                                      <option value="Completed">Completed</option>
                                    </select>
                                  );
                                })()}
                              </div>
                            </div>
                          );
                        })
                      )}
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </div>
      )}

      {showTaskModal && selectedProject && (
        <TaskModal
          isOpen={showTaskModal}
          onClose={() => setShowTaskModal(false)}
          task={editingTask}
          projectId={selectedProject.id}
          orgId={selectedProject.orgId || orgId}
          milestones={milestones || []}
          teamMembers={selectedProject.team_members || []}
          tasks={tasks || []}
        />
      )}
    </div>
  );
}
