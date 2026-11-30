import { useState } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { api } from '../lib/api';
import { useAuthStore } from '../store/authStore';
import { MilestoneModal } from '../components/projects/MilestoneModal';
import { MilestoneTaskView } from '../components/projects/MilestoneTaskView';
import { MilestoneSummaryPanel } from '../components/projects/MilestoneSummaryPanel';
import { Plus, Award, Calendar, Pencil, Trash2 } from 'lucide-react';
import type { Milestone } from '../types';

export function MentorMilestones() {
  const user = useAuthStore(s => s.user);
  const isMentor = user?.role === 'mentor';
  const isFaculty = user?.role === 'faculty';
  const queryClient = useQueryClient();

  // 1. Fetch Projects for this user (backend handles scoping)
  const { data: allProjects, isLoading: projLoading } = useQuery({
    queryKey: ['projects', user?.orgId || 'all'],
    queryFn: () => user?.orgId ? api.getProjectsByOrg(user.orgId) : api.getProjects(),
    enabled: !!user
  });

  const mentorProjects = allProjects || [];

  const [selectedProjectId, setSelectedProjectId] = useState<string>('');
  const [selectedMilestone, setSelectedMilestone] = useState<Milestone | null>(null);

  // 2. Fetch milestones for selected project
  const { data: milestones, isLoading: msLoading } = useQuery({
    queryKey: ['milestones', selectedProjectId],
    queryFn: () => api.getMilestonesByProject(selectedProjectId),
    enabled: !!selectedProjectId
  });

  const { data: tasks } = useQuery({
    queryKey: ['tasks', selectedProjectId],
    queryFn: () => api.getTasksByProject(selectedProjectId),
    enabled: !!selectedProjectId
  });

  const [showMilestoneModal, setShowMilestoneModal] = useState(false);
  const [editingMilestone, setEditingMilestone] = useState<Milestone | null>(null);

  const deleteMsMutation = useMutation({
    mutationFn: (id: string) => api.deleteMilestone(id),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['milestones', selectedProjectId] })
  });

  const getMilestoneProgress = (msId: string) => {
    const msTasks = tasks?.filter(t => t.milestone_id === msId) || [];
    if (msTasks.length === 0) return 0;
    const completed = msTasks.filter(t => t.status === 'Completed').length;
    return Math.round((completed / msTasks.length) * 100);
  };

  if (!user || (!isMentor && !isFaculty && user.role !== 'admin')) {
    return <div className="p-8 text-center text-slate-500">Access Denied. Mentors, Faculty, and Admins only.</div>;
  }

  return (
    <div className="max-w-6xl mx-auto space-y-6">
      <div className="flex flex-col sm:flex-row justify-between items-start sm:items-center gap-4 bg-white dark:bg-panel p-6 rounded-2xl border border-slate-200 dark:border-slate-800 shadow-sm">
        <div>
          <h1 className="text-2xl font-bold dark:text-white">Mentor Milestones Dashboard</h1>
          <p className="text-sm text-slate-500 mt-1">Manage project milestones across your assigned projects.</p>
        </div>
      </div>

      <div className="bg-white dark:bg-panel p-6 rounded-2xl border border-slate-200 dark:border-slate-800">
        <label className="block text-sm font-bold text-slate-700 dark:text-slate-300 mb-2">Select Project</label>
        {projLoading ? (
          <div className="animate-pulse h-10 bg-slate-100 dark:bg-slate-800 rounded-lg w-full max-w-md"></div>
        ) : (
          <select 
            value={selectedProjectId}
            onChange={e => {
              setSelectedProjectId(e.target.value);
              setSelectedMilestone(null);
            }}
            className="w-full max-w-md px-4 py-2 rounded-lg border border-slate-300 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 dark:text-white"
          >
            <option value="">-- Choose a project --</option>
            {mentorProjects.map(p => (
              <option key={p.id} value={p.id}>{p.project_name || p.title}</option>
            ))}
          </select>
        )}
      </div>

      {selectedProjectId && (
        selectedMilestone ? (
          <MilestoneTaskView
            milestone={selectedMilestone}
            onBack={() => setSelectedMilestone(null)}
          />
        ) : (
          <div className="space-y-6 animate-fade-in">
            <div className="flex justify-between items-center bg-white dark:bg-panel p-4 rounded-xl border border-slate-200 dark:border-slate-800">
              <div>
                <h3 className="font-bold dark:text-white">Milestones Board</h3>
                <p className="text-xs text-slate-500">Add, edit, or delete milestones for this specific project. Click a milestone card to view its tasks.</p>
              </div>
              <button 
                onClick={() => { setEditingMilestone(null); setShowMilestoneModal(true); }} 
                className="bg-primary hover:bg-blue-700 text-white px-3 py-1.5 rounded-lg text-xs font-semibold flex items-center gap-1.5 transition-colors"
              >
                <Plus className="w-4 h-4" /> Add Milestone
              </button>
            </div>

            <div className="space-y-4">
              {msLoading ? (
                <div className="animate-spin w-6 h-6 border-2 border-primary border-t-transparent rounded-full mx-auto mt-8"></div>
              ) : !milestones || milestones.length === 0 ? (
                <div className="bg-white dark:bg-panel p-8 text-center rounded-xl border border-slate-200 dark:border-slate-800">
                  <Award className="w-10 h-10 mx-auto text-slate-300 mb-2" />
                  <p className="text-slate-500 text-sm">No milestones logged for this project yet.</p>
                </div>
              ) : (
                milestones.map(ms => {
                  const calculatedProgress = getMilestoneProgress(ms.milestone_id);
                  return (
                    <div 
                      key={ms.id} 
                      onClick={() => setSelectedMilestone(ms)}
                      className="bg-white dark:bg-panel p-5 rounded-2xl border border-slate-200 dark:border-slate-800 shadow-sm hover:shadow-md hover:border-primary/50 dark:hover:border-primary/50 cursor-pointer transition-all flex flex-col md:flex-row justify-between items-start md:items-center gap-4 group"
                    >
                      <div className="space-y-2 flex-1">
                        <div className="flex items-center gap-3 flex-wrap">
                          <h4 className="text-base font-bold dark:text-white group-hover:text-primary transition-colors">{ms.title}</h4>
                          <span className={`px-2 py-0.5 text-xs font-semibold rounded ${
                            ms.status === 'Completed' ? 'bg-emerald-100 text-emerald-700 dark:bg-emerald-900/30 dark:text-emerald-400' :
                            ms.status === 'Blocked' ? 'bg-red-100 text-red-700 dark:bg-red-900/30 dark:text-red-400' :
                            'bg-slate-100 text-slate-700 dark:bg-slate-800'
                          }`}>
                            {ms.status}
                          </span>
                        </div>
                        <p className="text-sm text-slate-500 dark:text-slate-400">{ms.description}</p>
                        <div className="flex items-center gap-1 text-xs text-slate-400">
                          <Calendar className="w-3.5 h-3.5" /> Deadline: <span className="font-medium text-slate-600 dark:text-slate-300">{ms.deadline}</span>
                        </div>
                        <MilestoneSummaryPanel milestone={ms} />
                      </div>

                      <div className="w-full md:w-48 space-y-1">
                        <div className="flex justify-between items-center text-xs">
                          <span className="text-slate-500 font-medium">Task Completion</span>
                          <span className="font-bold dark:text-white">{calculatedProgress}%</span>
                        </div>
                        <div className="w-full bg-slate-100 dark:bg-slate-800 h-2 rounded-full overflow-hidden">
                          <div className="bg-primary h-full rounded-full transition-all duration-300" style={{ width: `${calculatedProgress}%` }}></div>
                        </div>
                      </div>

                      <div className="flex items-center gap-2 shrink-0">
                        <button onClick={(e) => { e.stopPropagation(); setEditingMilestone(ms); setShowMilestoneModal(true); }} className="p-1.5 text-slate-500 hover:text-primary rounded hover:bg-slate-100 dark:hover:bg-slate-800">
                          <Pencil className="w-4 h-4" />
                        </button>
                        <button onClick={(e) => { e.stopPropagation(); if (confirm("Delete this milestone?")) deleteMsMutation.mutate(ms.id); }} className="p-1.5 text-red-500 hover:text-red-700 rounded hover:bg-slate-100 dark:hover:bg-slate-800">
                          <Trash2 className="w-4 h-4" />
                        </button>
                      </div>
                    </div>
                  );
                })
              )}
            </div>
          </div>
        )
      )}

      {showMilestoneModal && selectedProjectId && (
        <MilestoneModal
          isOpen={showMilestoneModal}
          onClose={() => setShowMilestoneModal(false)}
          projectId={selectedProjectId}
          milestone={editingMilestone}
          projectEndDate={allProjects?.find(p => p.id === selectedProjectId)?.end_date || new Date().toISOString()}
          userEmail={user?.email || ''}
        />
      )}
    </div>
  );
}
