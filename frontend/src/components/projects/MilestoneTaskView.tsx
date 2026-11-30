import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { api } from '../../lib/api';
import { useAuthStore } from '../../store/authStore';
import { TaskDetailModal } from './TaskDetailModal';
import { TaskModal } from './TaskModal';
import { MilestoneSummaryPanel } from './MilestoneSummaryPanel';
import { ArrowLeft, Calendar, User, CheckSquare, Layers, Pencil } from 'lucide-react';
import type { Milestone, Task } from '../../types';

interface MilestoneTaskViewProps {
  milestone: Milestone;
  onBack: () => void;
}

export function MilestoneTaskView({ milestone, onBack }: MilestoneTaskViewProps) {
  const [selectedTask, setSelectedTask] = useState<Task | null>(null);
  const [editingTask, setEditingTask] = useState<Task | null>(null);
  const [showTaskModal, setShowTaskModal] = useState<boolean>(false);

  const user = useAuthStore(s => s.user);
  const canEdit = !!user && ['admin', 'organization', 'faculty', 'mentor'].includes(user.role);

  const milestoneId = milestone.id || milestone.milestone_id;
  const projectId = milestone.project_id;

  const { data: tasks, isLoading } = useQuery({
    queryKey: ['tasks-by-milestone', milestoneId],
    queryFn: () => api.getTasksByMilestone(milestoneId),
    enabled: !!milestoneId
  });

  const { data: project } = useQuery({
    queryKey: ['project', projectId],
    queryFn: () => api.getProject(projectId),
    enabled: !!projectId
  });

  const { data: milestones } = useQuery({
    queryKey: ['milestones', projectId],
    queryFn: () => api.getMilestonesByProject(projectId),
    enabled: !!projectId
  });

  const { data: allTasks } = useQuery({
    queryKey: ['tasks', projectId],
    queryFn: () => api.getTasksByProject(projectId),
    enabled: !!projectId
  });

  const milestoneTasks = tasks || [];
  const completedCount = milestoneTasks.filter(t => t.status === 'Completed').length;
  const computedProgress = milestoneTasks.length > 0 ? Math.round((completedCount / milestoneTasks.length) * 100) : milestone.completion_percentage;

  const computedStatus = milestone.status === 'Blocked' ? 'Blocked' :
    computedProgress === 100 ? 'Completed' :
    computedProgress > 0 ? 'In Progress' :
    milestone.status === 'Delayed' ? 'Delayed' : 'Pending';

  return (
    <div className="space-y-6 animate-fade-in">
      {/* Back Button */}
      <button 
        onClick={onBack}
        className="inline-flex items-center gap-2 text-sm font-semibold text-slate-600 hover:text-primary dark:text-slate-400 dark:hover:text-white transition-colors"
      >
        <ArrowLeft className="w-4 h-4" /> Back to Milestones
      </button>

      {/* Milestone Header Card */}
      <div className="bg-white dark:bg-panel p-6 rounded-2xl border border-slate-200 dark:border-slate-800 shadow-sm space-y-4">
        <div className="flex flex-col md:flex-row justify-between items-start md:items-center gap-4">
          <div className="space-y-1">
            <div className="flex items-center gap-3 flex-wrap">
              <h2 className="text-xl font-bold dark:text-white">{milestone.title}</h2>
              <span className={`px-2.5 py-0.5 text-xs font-semibold rounded-full ${
                computedStatus === 'Completed' ? 'bg-emerald-100 text-emerald-700 dark:bg-emerald-900/30 dark:text-emerald-400' :
                computedStatus === 'Blocked' ? 'bg-red-100 text-red-700 dark:bg-red-900/30 dark:text-red-400' :
                computedStatus === 'In Progress' ? 'bg-blue-100 text-blue-700 dark:bg-blue-900/30 dark:text-blue-400' :
                'bg-slate-100 text-slate-700 dark:bg-slate-800'
              }`}>
                {computedStatus}
              </span>
            </div>
            <p className="text-sm text-slate-500 dark:text-slate-400 mt-1">{milestone.description}</p>
          </div>

          <div className="w-full md:w-56 space-y-1 bg-slate-50 dark:bg-slate-900/40 p-3.5 rounded-xl border border-slate-100 dark:border-slate-800 shrink-0">
            <div className="flex justify-between items-center text-xs mb-1">
              <span className="text-slate-500 font-medium">Task Completion</span>
              <span className="font-bold dark:text-white">{computedProgress}%</span>
            </div>
            <div className="w-full bg-slate-200 dark:bg-slate-800 h-2 rounded-full overflow-hidden">
              <div className="bg-primary h-full rounded-full transition-all duration-300" style={{ width: `${computedProgress}%` }}></div>
            </div>
            <div className="text-[11px] text-slate-400 text-right mt-1">
              {completedCount} of {milestoneTasks.length} tasks completed
            </div>
          </div>
        </div>

        <div className="flex items-center gap-4 text-xs text-slate-400 pt-3 border-t border-slate-100 dark:border-slate-800">
          <span className="flex items-center gap-1.5">
            <Calendar className="w-3.5 h-3.5 text-slate-500" /> Deadline: <strong className="text-slate-700 dark:text-slate-300">{milestone.deadline}</strong>
          </span>
        </div>

        <MilestoneSummaryPanel milestone={milestone} embedded />
      </div>

      {/* Scoped Tasks Section */}
      <div className="bg-white dark:bg-panel p-6 rounded-2xl border border-slate-200 dark:border-slate-800 shadow-sm space-y-4">
        <div className="flex justify-between items-center">
          <div className="flex items-center gap-2">
            <CheckSquare className="w-5 h-5 text-primary" />
            <h3 className="text-lg font-bold dark:text-white">Tasks Scoped to Milestone</h3>
            <span className="bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300 text-xs font-semibold px-2 py-0.5 rounded-full">
              {milestoneTasks.length}
            </span>
          </div>
        </div>

        {isLoading ? (
          <div className="py-12 flex justify-center">
            <div className="animate-spin w-6 h-6 border-2 border-primary border-t-transparent rounded-full"></div>
          </div>
        ) : milestoneTasks.length === 0 ? (
          <div className="py-12 text-center bg-slate-50 dark:bg-slate-900/30 rounded-xl border border-dashed border-slate-200 dark:border-slate-800">
            <Layers className="w-8 h-8 mx-auto text-slate-400 mb-2" />
            <p className="text-sm font-medium text-slate-600 dark:text-slate-400">No tasks linked to this milestone yet.</p>
          </div>
        ) : (
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            {milestoneTasks.map(t => {
              const statusBadge = 
                t.status === 'Completed' ? 'bg-emerald-100 text-emerald-700 dark:bg-emerald-900/30 dark:text-emerald-400' :
                t.status === 'In Progress' ? 'bg-blue-100 text-blue-700 dark:bg-blue-900/30 dark:text-blue-400' :
                'bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300';

              const priorityBadge = 
                t.priority?.toLowerCase() === 'high' || t.priority?.toLowerCase() === 'critical' ? 'bg-red-100 text-red-700 dark:bg-red-900/30 dark:text-red-400' :
                t.priority?.toLowerCase() === 'medium' ? 'bg-amber-100 text-amber-700 dark:bg-amber-900/30 dark:text-amber-400' :
                'bg-slate-100 text-slate-700 dark:bg-slate-800';

              return (
                <div 
                  key={t.id}
                  onClick={() => setSelectedTask(t)}
                  className="bg-white dark:bg-slate-900/60 p-4 rounded-xl border border-slate-200 dark:border-slate-800 shadow-sm hover:shadow-md hover:border-primary/50 dark:hover:border-primary/50 cursor-pointer transition-all space-y-3 group"
                >
                  <div className="flex justify-between items-start gap-2">
                    <h4 className="font-semibold text-sm dark:text-white group-hover:text-primary transition-colors">
                      {t.task_title || t.title}
                    </h4>
                    <div className="flex items-center gap-1.5 shrink-0">
                      <span className={`px-2 py-0.5 text-[10px] font-semibold rounded ${priorityBadge}`}>
                        {t.priority || 'Medium'}
                      </span>
                      <span className={`px-2 py-0.5 text-[10px] font-semibold rounded ${statusBadge}`}>
                        {t.status}
                      </span>
                      {canEdit && (
                        <button
                          type="button"
                          onClick={(e) => {
                            e.stopPropagation();
                            setEditingTask(t);
                            setShowTaskModal(true);
                          }}
                          className="p-1 px-2 text-xs font-semibold text-slate-500 hover:text-primary dark:text-slate-400 dark:hover:text-white bg-slate-100 dark:bg-slate-800 hover:bg-slate-200 dark:hover:bg-slate-700 rounded transition-colors inline-flex items-center gap-1 shrink-0 ml-1"
                          title="Edit Task"
                        >
                          <Pencil className="w-3.5 h-3.5" />
                          <span>Edit</span>
                        </button>
                      )}
                    </div>
                  </div>

                  {t.description && (
                    <p className="text-xs text-slate-500 dark:text-slate-400 line-clamp-2">
                      {t.description}
                    </p>
                  )}

                  <div className="flex items-center justify-between text-xs text-slate-400 pt-2 border-t border-slate-100 dark:border-slate-800/60">
                    <span className="flex items-center gap-1">
                      <User className="w-3.5 h-3.5 text-slate-400" />
                      <span className="text-slate-600 dark:text-slate-300 font-medium">{t.assignee || 'Unassigned'}</span>
                    </span>
                    <span className="flex items-center gap-1">
                      <Calendar className="w-3.5 h-3.5 text-slate-400" />
                      <span>{t.deadline || 'No deadline'}</span>
                    </span>
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </div>

      {/* Task Detail Modal */}
      {selectedTask && (
        <TaskDetailModal 
          key={selectedTask.id}
          isOpen={!!selectedTask}
          onClose={() => setSelectedTask(null)}
          task={selectedTask}
          milestoneTitle={milestone.title}
          milestones={milestones || []}
          canEdit={canEdit}
        />
      )}

      {/* Task Modal for Editing */}
      {showTaskModal && (
        <TaskModal
          isOpen={showTaskModal}
          onClose={() => {
            setShowTaskModal(false);
            setEditingTask(null);
          }}
          task={editingTask}
          projectId={projectId}
          orgId={project?.orgId || ''}
          milestones={milestones || []}
          teamMembers={project?.team_members || []}
          tasks={allTasks || []}
        />
      )}
    </div>
  );
}

