import { useState, useMemo, useEffect } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { api } from '../../lib/api';
import { useAuthStore } from '../../store/authStore';
import { 
  ArrowLeft, Plus, Trash2, Pencil, Calendar, Award, 
  AlertTriangle, MessageSquare, Star, CheckCircle2, 
  BookOpen, ChevronDown, Check, GitBranch, Copy,
  FileText, Folder, ChevronRight, Download, ExternalLink
} from 'lucide-react';
import type { Project, Milestone, Task, Comment, MentorFeedback, ProjectRole, ProjectStatus, TaskStatus, RepoAccessLevel, RepoTreeItem, RepoBranch } from '../../lib/api';
import { MilestoneModal } from './MilestoneModal';
import { TaskModal } from './TaskModal';
import { MilestoneTaskView } from './MilestoneTaskView';
import { MilestoneSummaryPanel } from './MilestoneSummaryPanel';
import { EvaluationsTab } from './EvaluationsTab';

type ActiveTab = 'overview' | 'timeline' | 'milestones' | 'tasks' | 'team' | 'monitoring' | 'evaluations' | 'repository' | 'code';

interface ProjectWorkspaceProps {
  project: Project;
  orgId: string;
  isOrg: boolean;
  isAdmin: boolean;
  onBack: () => void;
}

export function ProjectWorkspace({ project, orgId, isOrg, isAdmin, onBack }: ProjectWorkspaceProps) {
  const user = useAuthStore(s => s.user);
  const isMentor = user?.role === 'mentor';
  const isFaculty = user?.role === 'faculty';
  const isStudent = user?.role === 'student';
  const queryClient = useQueryClient();

  const [showStatusDropdown, setShowStatusDropdown] = useState(false);
  const [activeTab, setActiveTab] = useState<ActiveTab>('overview');

  const [showMilestoneModal, setShowMilestoneModal] = useState(false);
  const [editingMilestone, setEditingMilestone] = useState<Milestone | null>(null);
  const [selectedMilestone, setSelectedMilestone] = useState<Milestone | null>(null);
  
  const [showTaskModal, setShowTaskModal] = useState(false);
  const [editingTask, setEditingTask] = useState<Task | null>(null);
  const [selectedMilestoneFilter, setSelectedMilestoneFilter] = useState<string>('all');

  const [newComment, setNewComment] = useState('');
  const [feedbackText, setFeedbackText] = useState('');
  const [feedbackRating, setFeedbackRating] = useState(5);
  const [feedbackRisk, setFeedbackRisk] = useState<'Low Risk' | 'Medium Risk' | 'High Risk'>('Low Risk');

  const [newMemberEmail, setNewMemberEmail] = useState('');
  const [newMemberRole, setNewMemberRole] = useState<ProjectRole>('Developer');
  const [newMemberDept, setNewMemberDept] = useState('');
  const [newMentorEmail, setNewMentorEmail] = useState('');

  const { data: milestones, isLoading: msLoading } = useQuery({
    queryKey: ['milestones', project.id],
    queryFn: () => api.getMilestonesByProject(project.id)
  });

  const { data: tasks } = useQuery({
    queryKey: ['tasks', project.id],
    queryFn: () => api.getTasksByProject(project.id)
  });

  const filteredTasks = useMemo(() => {
    if (!tasks) return [];
    if (selectedMilestoneFilter && selectedMilestoneFilter !== 'all') {
      return tasks.filter(t => t.milestone_id === selectedMilestoneFilter);
    }
    return tasks;
  }, [tasks, selectedMilestoneFilter]);

  const { data: comments, refetch: refetchComments } = useQuery({
    queryKey: ['comments', project.id],
    queryFn: () => api.getCommentsByProject(project.id)
  });

  const { data: feedbacks, refetch: refetchFeedback } = useQuery({
    queryKey: ['feedback', project.id],
    queryFn: () => api.getFeedbackByProject(project.id)
  });

  const updateProjMutation = useMutation({
    mutationFn: (args: { id: string, data: Partial<Project> }) => api.updateProject(args.id, args.data),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['projects', orgId] });
    }
  });

  const deleteMsMutation = useMutation({
    mutationFn: (id: string) => api.deleteMilestone(id),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['milestones', project.id] })
  });

  const updateTaskMutation = useMutation({
    mutationFn: (args: { id: string, data: Partial<Task> }) => api.updateTask(args.id, args.data),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['tasks', project.id] })
  });

  const deleteTaskMutation = useMutation({
    mutationFn: (id: string) => api.deleteTask(id),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['tasks', project.id] })
  });

  const commentMutation = useMutation({
    mutationFn: (c: Omit<Comment, 'id' | 'comment_id'>) => api.createComment(c),
    onSuccess: () => {
      setNewComment('');
      refetchComments();
    }
  });

  const feedbackMutation = useMutation({
    mutationFn: (f: Omit<MentorFeedback, 'id' | 'feedback_id'>) => api.createFeedback(f),
    onSuccess: () => {
      setFeedbackText('');
      refetchFeedback();
    }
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

  const handleAddMember = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newMemberEmail) return;
    try {
      const usersList = await api.getUsersByOrg(project.orgId || orgId);
      const userToAssign = usersList.find(u => u.email === newMemberEmail);
      if (!userToAssign) {
        alert("No user found in your organization with this email.");
        return;
      }
      const updatedMembers = [
        ...(project.team_members || []),
        {
          user_id: userToAssign.uid,
          full_name: userToAssign.name,
          email: userToAssign.email,
          role: newMemberRole,
          department: newMemberDept || 'General',
          joined_date: new Date().toISOString().split('T')[0],
          repo_access: 'write' as RepoAccessLevel
        }
      ];
      updateProjMutation.mutate({ id: project.id, data: { team_members: updatedMembers } });
      setNewMemberEmail('');
      setNewMemberDept('');
    } catch (error) {
      console.error("Error adding member:", error);
      alert("Failed to add member.");
    }
  };

  const handleRemoveMember = (userId: string) => {
    const updatedMembers = (project.team_members || []).filter(m => m.user_id !== userId);
    updateProjMutation.mutate({ id: project.id, data: { team_members: updatedMembers } });
  };

  const handleAddMentor = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newMentorEmail) return;
    if ((project.mentors || []).length >= 2) {
      alert("Constraint Enforced: A technology project can have a maximum of 2 mentors.");
      return;
    }
    try {
      const usersList = await api.getUsers();
      const mentorToAssign = usersList.find(u => u.email === newMentorEmail && (u.role === 'mentor' || u.role === 'faculty'));
      if (!mentorToAssign) {
        alert("No mentor or faculty user found with this email.");
        return;
      }
      const updatedMentors = [
        ...(project.mentors || []),
        {
          mentor_id: mentorToAssign.uid,
          name: mentorToAssign.name,
          email: mentorToAssign.email,
          department: 'Engineering',
          expertise: 'Senior Supervisor'
        }
      ];
      updateProjMutation.mutate({ id: project.id, data: { mentors: updatedMentors } });
      setNewMentorEmail('');
    } catch (error) {
      console.error("Error adding mentor:", error);
      alert("Failed to add mentor.");
    }
  };

  const handleRemoveMentor = (mentorId: string) => {
    const updatedMentors = (project.mentors || []).filter(m => m.mentor_id !== mentorId);
    updateProjMutation.mutate({ id: project.id, data: { mentors: updatedMentors } });
  };

  const getMilestoneProgress = (msId: string) => {
    const msTasks = tasks?.filter(t => t.milestone_id === msId) || [];
    if (msTasks.length === 0) return 0;
    const completed = msTasks.filter(t => t.status === 'Completed').length;
    return Math.round((completed / msTasks.length) * 100);
  };

  const timelineProgress = useMemo(() => {
    if (!tasks || tasks.length === 0) return 0;
    const completed = tasks.filter(t => t.status === 'Completed').length;
    return Math.round((completed / tasks.length) * 100);
  }, [tasks]);

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row justify-between items-start sm:items-center gap-4 bg-white dark:bg-panel p-6 rounded-2xl border border-slate-200 dark:border-slate-800 shadow-sm">
        <div className="flex items-start gap-4">
          <button onClick={onBack} className="p-2 bg-slate-100 dark:bg-slate-800 rounded-xl hover:bg-slate-200 dark:hover:bg-slate-700 transition-colors">
            <ArrowLeft className="w-5 h-5 dark:text-slate-200" />
          </button>
          <div>
            <h2 className="text-2xl font-bold dark:text-white flex items-center gap-2 flex-wrap">
              {project.project_name}
              {(isAdmin || isOrg || isMentor) ? (
                <div className="relative">
                  <button 
                    onClick={() => setShowStatusDropdown(v => !v)} 
                    onBlur={() => setTimeout(() => setShowStatusDropdown(false), 150)}
                    className={`px-2 py-0.5 text-xs font-semibold rounded capitalize flex items-center gap-1 transition-colors ${
                      project.status === 'Completed' ? 'bg-emerald-100 text-emerald-700 dark:bg-emerald-900/30 dark:text-emerald-400 hover:bg-emerald-200' :
                      project.status === 'In Progress' ? 'bg-blue-100 text-blue-700 dark:bg-blue-900/30 dark:text-blue-400 hover:bg-blue-200' :
                      project.status === 'On Hold' ? 'bg-amber-100 text-amber-700 dark:bg-amber-900/30 dark:text-amber-400 hover:bg-amber-200' :
                      project.status === 'Cancelled' ? 'bg-red-100 text-red-700 dark:bg-red-900/30 dark:text-red-400 hover:bg-red-200' :
                      project.status === 'Archived' ? 'bg-slate-200 text-slate-600 dark:bg-slate-700 dark:text-slate-400 hover:bg-slate-300' :
                      'bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-400 hover:bg-slate-200'
                    }`}
                  >
                    {project.status}
                    <ChevronDown className="w-3 h-3" />
                  </button>
                  {showStatusDropdown && (
                    <div className="absolute top-full left-0 mt-1 bg-white dark:bg-slate-800 border border-slate-200 dark:border-slate-700 rounded-xl shadow-xl z-50 py-1 min-w-[160px]">
                      {(['Draft', 'Planning', 'In Progress', 'On Hold', 'Completed', 'Cancelled', 'Archived'] as ProjectStatus[]).map(s => (
                        <button
                          key={s}
                          onMouseDown={(e) => {
                            e.preventDefault();
                            if (s !== project.status) {
                              updateProjMutation.mutate({ id: project.id, data: { status: s } });
                            }
                            setShowStatusDropdown(false);
                          }}
                          className={`w-full text-left px-3 py-1.5 text-xs font-medium flex items-center gap-2 hover:bg-slate-100 dark:hover:bg-slate-700 capitalize ${
                            s === project.status ? 'text-primary font-bold' : 'text-slate-700 dark:text-slate-300'
                          }`}
                        >
                          <span className={`w-2 h-2 rounded-full shrink-0 ${
                            s === 'Completed' ? 'bg-emerald-500' :
                            s === 'In Progress' ? 'bg-blue-500' :
                            s === 'On Hold' ? 'bg-amber-500' :
                            s === 'Cancelled' ? 'bg-red-500' :
                            s === 'Archived' ? 'bg-slate-400' :
                            'bg-slate-300'
                          }`}></span>
                          {s}
                          {s === project.status && <Check className="w-3 h-3 ml-auto text-primary" />}
                        </button>
                      ))}
                    </div>
                  )}
                </div>
              ) : (
                <span className={`px-2 py-0.5 text-xs font-semibold rounded capitalize ${
                  project.status === 'Completed' ? 'bg-emerald-100 text-emerald-700 dark:bg-emerald-900/30 dark:text-emerald-400' :
                  project.status === 'In Progress' ? 'bg-blue-100 text-blue-700 dark:bg-blue-900/30 dark:text-blue-400' :
                  project.status === 'On Hold' ? 'bg-amber-100 text-amber-700 dark:bg-amber-900/30 dark:text-amber-400' :
                  project.status === 'Cancelled' ? 'bg-red-100 text-red-700 dark:bg-red-900/30 dark:text-red-400' :
                  project.status === 'Archived' ? 'bg-slate-200 text-slate-600 dark:bg-slate-700 dark:text-slate-400' :
                  'bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-400'
                }`}>{project.status}</span>
              )}
            </h2>
            <p className="text-sm text-slate-500 mt-1 max-w-2xl">{project.description}</p>
          </div>
        </div>
        <div className="flex items-center gap-3">
          <div className="text-right">
            <span className="text-xs text-slate-500 font-medium">Timeline Progress</span>
            <div className="flex items-center gap-2 mt-1">
              <div className="w-32 bg-slate-100 dark:bg-slate-800 h-2.5 rounded-full overflow-hidden">
                <div className="bg-primary h-full rounded-full transition-all duration-300" style={{ width: `${timelineProgress}%` }}></div>
              </div>
              <span className="text-sm font-bold dark:text-white">{timelineProgress}%</span>
            </div>
          </div>
        </div>
      </div>

      <div className="flex border-b border-slate-200 dark:border-slate-800 overflow-x-auto gap-4 scrollbar-none">
        {['overview', 'timeline', 'milestones', 'tasks', 'team', 'monitoring', 'evaluations', 'repository', 'code'].map((tab) => (
          <button 
            key={tab} 
            onClick={() => setActiveTab(tab as ActiveTab)} 
            className={`pb-3 text-sm font-semibold border-b-2 px-1 transition-all whitespace-nowrap capitalize ${activeTab === tab ? 'border-primary text-primary' : 'border-transparent text-slate-500 hover:text-slate-800 dark:hover:text-white'}`}
          >
            {tab === 'timeline' ? 'Gantt Timeline' : tab === 'team' ? 'Team Members' : tab === 'repository' ? 'Repository' : tab}
          </button>
        ))}
      </div>

      <div className="mt-4">
        {activeTab === 'overview' && (
          <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
            <div className="col-span-2 space-y-6">
              <div className="bg-white dark:bg-panel p-6 rounded-2xl border border-slate-200 dark:border-slate-800">
                <h3 className="text-lg font-bold dark:text-white mb-4 flex items-center gap-2"><BookOpen className="w-5 h-5 text-indigo-500" /> Project Objectives & Scope</h3>
                <p className="text-slate-600 dark:text-slate-400 text-sm leading-relaxed whitespace-pre-line">{project.description}</p>
                
                <div className="grid grid-cols-2 md:grid-cols-4 gap-4 mt-6 pt-6 border-t border-slate-100 dark:border-slate-800 text-center">
                  <div className="p-3 bg-slate-50 dark:bg-slate-800/50 rounded-xl">
                    <p className="text-xs text-slate-400">Start Date</p>
                    <p className="text-sm font-bold dark:text-white mt-1">{project.start_date}</p>
                  </div>
                  <div className="p-3 bg-slate-50 dark:bg-slate-800/50 rounded-xl">
                    <p className="text-xs text-slate-400">Target End Date</p>
                    <p className="text-sm font-bold dark:text-white mt-1">{project.end_date}</p>
                  </div>
                  <div className="p-3 bg-slate-50 dark:bg-slate-800/50 rounded-xl">
                    <p className="text-xs text-slate-400">Assigned Team Size</p>
                    <p className="text-sm font-bold dark:text-white mt-1">{(project.team_members || []).length} Members</p>
                  </div>
                  <div className="p-3 bg-slate-50 dark:bg-slate-800/50 rounded-xl">
                    <p className="text-xs text-slate-400">Milestone Count</p>
                    <p className="text-sm font-bold dark:text-white mt-1">{(milestones || []).length} Milestones</p>
                  </div>
                </div>
              </div>

              <div className="bg-white dark:bg-panel p-6 rounded-2xl border border-slate-200 dark:border-slate-800 space-y-4">
                <h3 className="text-lg font-bold dark:text-white flex items-center gap-2"><MessageSquare className="w-5 h-5 text-purple-500" /> Recent Activity Thread</h3>
                <div className="space-y-4 max-h-[300px] overflow-y-auto pr-2">
                  {comments && comments.length > 0 ? (
                    comments.map(c => (
                      <div key={c.id} className="p-3.5 bg-slate-50 dark:bg-slate-800/40 rounded-xl text-sm space-y-1">
                        <div className="flex justify-between items-center">
                          <span className="font-bold text-slate-900 dark:text-slate-100">{c.author}</span>
                          <span className="text-[10px] text-slate-400">{new Date(c.timestamp).toLocaleString()}</span>
                        </div>
                        <p className="text-slate-600 dark:text-slate-300">{c.message}</p>
                      </div>
                    ))
                  ) : (
                    <p className="text-slate-500 text-sm text-center py-6">No comments or activities logged yet.</p>
                  )}
                </div>
                <form onSubmit={(e) => {
                  e.preventDefault();
                  if (!newComment) return;
                  commentMutation.mutate({
                    project_id: project.id,
                    author: user?.name || 'Unknown',
                    message: newComment,
                    timestamp: new Date().toISOString()
                  });
                }} className="flex gap-2">
                  <input type="text" placeholder="Type a project update..." value={newComment} onChange={e => setNewComment(e.target.value)}
                    className="flex-1 px-4 py-2 text-sm rounded-lg border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 dark:text-white outline-none" />
                  <button type="submit" className="bg-slate-800 hover:bg-slate-700 text-white text-sm px-4 py-2 rounded-lg font-medium transition-colors">Post</button>
                </form>
              </div>
            </div>

            <div className="space-y-6">
              <div className="bg-white dark:bg-panel p-6 rounded-2xl border border-slate-200 dark:border-slate-800">
                <h3 className="text-sm font-bold text-slate-400 uppercase mb-4">Supervising Mentors</h3>
                <div className="space-y-4">
                  {project.mentors && project.mentors.length > 0 ? (
                    project.mentors.map(m => (
                      <div key={m.mentor_id} className="flex items-center gap-3">
                        <div className="w-10 h-10 rounded-full bg-slate-200 dark:bg-slate-700 flex items-center justify-center font-bold text-slate-600 dark:text-slate-300">
                          {(m.name || '?').charAt(0)}
                        </div>
                        <div>
                          <h4 className="text-sm font-bold dark:text-white">{m.name}</h4>
                          <p className="text-xs text-slate-500">{m.designation || 'Faculty Mentor'}</p>
                        </div>
                      </div>
                    ))
                  ) : (
                    <p className="text-slate-500 text-xs">No supervising mentors assigned yet.</p>
                  )}
                </div>
              </div>

              <div className="bg-white dark:bg-panel p-6 rounded-2xl border border-slate-200 dark:border-slate-800">
                <h3 className="text-sm font-bold text-slate-400 uppercase mb-4">Team Assignees</h3>
                <div className="space-y-4">
                  {project.team_members && project.team_members.length > 0 ? (
                    project.team_members.map(m => (
                      <div key={m.user_id} className="flex items-center gap-3">
                        <div className="w-10 h-10 rounded-full bg-slate-200 dark:bg-slate-700 flex items-center justify-center font-bold text-slate-600 dark:text-slate-300">
                          {(m.full_name || m.name || '?').charAt(0)}
                        </div>
                        <div>
                          <h4 className="text-sm font-bold dark:text-white">{m.full_name || m.name}</h4>
                          <p className="text-xs text-slate-500">{m.role} · {m.department}</p>
                        </div>
                      </div>
                    ))
                  ) : (
                    <p className="text-slate-500 text-xs">No team members assigned.</p>
                  )}
                </div>
              </div>
            </div>
          </div>
        )}

        {activeTab === 'milestones' && (
          selectedMilestone ? (
            <MilestoneTaskView 
              milestone={selectedMilestone}
              onBack={() => setSelectedMilestone(null)}
            />
          ) : (
            <div className="space-y-6">
              <div className="flex justify-between items-center bg-white dark:bg-panel p-4 rounded-xl border border-slate-200 dark:border-slate-800">
                <div>
                  <h3 className="font-bold dark:text-white">Milestones Board</h3>
                  <p className="text-xs text-slate-500">Track key lifecycle points. Deadlines are automatically checked against task plans.</p>
                </div>
                {(isAdmin || isMentor || isFaculty) && (
                  <button onClick={() => { setEditingMilestone(null); setShowMilestoneModal(true); }} className="bg-primary hover:bg-blue-700 text-white px-3 py-1.5 rounded-lg text-xs font-semibold flex items-center gap-1.5 transition-colors">
                    <Plus className="w-4 h-4" /> Add Milestone
                  </button>
                )}
              </div>

              <div className="space-y-4">
                {msLoading ? (
                  <div className="animate-spin w-6 h-6 border-2 border-primary border-t-transparent rounded-full mx-auto"></div>
                ) : !milestones || milestones.length === 0 ? (
                  <div className="bg-white dark:bg-panel p-8 text-center rounded-xl border border-slate-200 dark:border-slate-800">
                    <Award className="w-10 h-10 mx-auto text-slate-300 mb-2" />
                    <p className="text-slate-500 text-sm">No milestones logged yet.</p>
                  </div>
                ) : (
                  milestones.map(ms => {
                     const calculatedProgress = getMilestoneProgress(ms.milestone_id);
                     const computedStatus = ms.status === 'Blocked' ? 'Blocked' :
                       calculatedProgress === 100 ? 'Completed' :
                       calculatedProgress > 0 ? 'In Progress' :
                       ms.status === 'Delayed' ? 'Delayed' : 'Pending';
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
                               computedStatus === 'Completed' ? 'bg-emerald-100 text-emerald-700 dark:bg-emerald-900/30 dark:text-emerald-400' :
                               computedStatus === 'Blocked' ? 'bg-red-100 text-red-700 dark:bg-red-900/30 dark:text-red-400' :
                               computedStatus === 'In Progress' ? 'bg-blue-100 text-blue-700 dark:bg-blue-900/30 dark:text-blue-400' :
                               'bg-slate-100 text-slate-700 dark:bg-slate-800'
                             }`}>
                               {computedStatus}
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
                          {(isAdmin || isMentor || isFaculty) && (
                            <>
                              <button onClick={(e) => { e.stopPropagation(); setEditingMilestone(ms); setShowMilestoneModal(true); }} className="p-1.5 text-slate-500 hover:text-primary rounded hover:bg-slate-100 dark:hover:bg-slate-800">
                                <Pencil className="w-4 h-4" />
                              </button>
                              <button onClick={(e) => { e.stopPropagation(); if (confirm("Delete this milestone?")) deleteMsMutation.mutate(ms.id); }} className="p-1.5 text-red-500 hover:text-red-700 rounded hover:bg-slate-100 dark:hover:bg-slate-800">
                                <Trash2 className="w-4 h-4" />
                              </button>
                            </>
                          )}
                        </div>
                      </div>
                     );
                  })
                )}
              </div>
            </div>
          )
        )}

        {activeTab === 'tasks' && (
          <div className="space-y-6">
            <div className="flex flex-col sm:flex-row justify-between items-start sm:items-center gap-4 bg-white dark:bg-panel p-4 rounded-xl border border-slate-200 dark:border-slate-800">
              <div>
                <h3 className="font-bold dark:text-white">Task Dependency & Schedule Board</h3>
                <p className="text-xs text-slate-500">Tasks have strict dependency checks — you cannot complete a task if its parent dependencies are incomplete.</p>
              </div>
              <div className="flex flex-wrap items-center gap-3">
                <div className="flex items-center gap-2">
                  <label htmlFor="milestone-filter" className="text-xs font-medium text-slate-600 dark:text-slate-400 whitespace-nowrap">Filter by Milestone:</label>
                  <select
                    id="milestone-filter"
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

            <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-6">
              {(['To Do', 'In Progress', 'Completed'] as TaskStatus[]).map(columnStatus => {
                const colTasks = filteredTasks.filter(t => t.status === columnStatus);
                return (
                  <div key={columnStatus} className="bg-slate-50 dark:bg-slate-900/50 p-4 rounded-2xl border border-slate-200 dark:border-slate-800 space-y-4 flex flex-col min-h-[400px]">
                    <div className="flex justify-between items-center">
                      <span className="font-bold text-sm text-slate-700 dark:text-slate-300 capitalize">{columnStatus}</span>
                      <span className="bg-slate-200 dark:bg-slate-800 text-slate-600 dark:text-slate-400 text-xs px-2 py-0.5 rounded-full font-bold">{colTasks.length}</span>
                    </div>

                    <div className="space-y-3 flex-1 overflow-y-auto max-h-[500px] pr-1">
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
                                <h5 className="font-bold text-sm text-slate-900 dark:text-slate-100 line-clamp-1">{t.task_title}</h5>
                                <p className="text-xs text-slate-500 mt-1 line-clamp-2">{t.description}</p>
                              </div>

                              {t.dependencies && t.dependencies.length > 0 && (
                                <div className="pt-2 border-t border-slate-100 dark:border-slate-800 space-y-1">
                                  <span className="text-[10px] font-bold text-slate-400 block">Depends on:</span>
                                  <div className="flex flex-wrap gap-1">
                                    {t.dependencies.map(depId => {
                                      const depTask = tasks?.find(tsk => tsk.id === depId);
                                      return (
                                        <span key={depId} className={`text-[9px] px-1.5 py-0.5 rounded font-medium ${depTask?.status === 'Completed' ? 'bg-emerald-100 text-emerald-700' : 'bg-orange-100 text-orange-700'}`}>
                                          {depTask?.task_title || 'Unknown Task'}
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
          </div>
        )}

        {activeTab === 'team' && (
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
            <div className="bg-white dark:bg-panel p-6 rounded-2xl border border-slate-200 dark:border-slate-800 space-y-6">
              <div className="flex justify-between items-center pb-4 border-b border-slate-100 dark:border-slate-800">
                <div>
                  <h3 className="font-bold dark:text-white">Assigned Students / Group Members</h3>
                  <p className="text-xs text-slate-500">Assign specialists and developers to drive implementation.</p>
                </div>
              </div>

              <div className="space-y-4">
                {!project.team_members || project.team_members.length === 0 ? (
                  <p className="text-slate-500 text-xs">No team members assigned.</p>
                ) : (
                  project.team_members.map(m => (
                    <div key={m.user_id} className="flex justify-between items-center bg-slate-50 dark:bg-slate-800/40 p-3.5 rounded-xl">
                      <div className="flex items-center gap-3">
                        <div className="w-10 h-10 rounded-full bg-slate-200 dark:bg-slate-700 flex items-center justify-center font-bold text-slate-600 dark:text-slate-300">
                          {(m.full_name || m.name || '?').charAt(0)}
                        </div>
                        <div>
                          <h4 className="text-sm font-bold dark:text-white">{m.full_name || m.name}</h4>
                          <p className="text-xs text-slate-500">{m.role} · {m.department} · Joined {m.joined_date}</p>
                        </div>
                      </div>
                      {(isOrg || isAdmin) && (
                        <button onClick={() => handleRemoveMember(m.user_id)} className="text-red-500 hover:text-red-700 text-xs font-semibold p-1 hover:bg-red-50 dark:hover:bg-red-950/30 rounded">Remove</button>
                      )}
                    </div>
                  ))
                )}
              </div>

              {(isOrg || isAdmin) && (
                <form onSubmit={handleAddMember} className="pt-4 border-t border-slate-100 dark:border-slate-800 space-y-3">
                  <h4 className="text-sm font-bold dark:text-white">Assign a Member</h4>
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                    <input type="email" placeholder="Member email..." value={newMemberEmail} onChange={e => setNewMemberEmail(e.target.value)} required
                      className="px-3 py-1.5 text-xs rounded border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 dark:text-white outline-none" />
                    <select value={newMemberRole} onChange={e => setNewMemberRole(e.target.value as ProjectRole)}
                      className="px-3 py-1.5 text-xs rounded border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 dark:text-white outline-none">
                      <option value="Developer">Developer</option>
                      <option value="Designer">Designer</option>
                      <option value="QA">QA</option>
                      <option value="Analyst">Analyst</option>
                      <option value="Student">Student</option>
                      <option value="Contributor">Contributor</option>
                      <option value="Project Owner">Project Owner</option>
                    </select>
                  </div>
                  <div className="flex gap-2">
                    <input type="text" placeholder="Department (e.g. CS)..." value={newMemberDept} onChange={e => setNewMemberDept(e.target.value)}
                      className="flex-1 px-3 py-1.5 text-xs rounded border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 dark:text-white outline-none" />
                    <button type="submit" className="bg-primary hover:bg-blue-700 text-white text-xs px-4 py-1.5 rounded font-semibold transition-colors">Assign</button>
                  </div>
                </form>
              )}
            </div>

            <div className="bg-white dark:bg-panel p-6 rounded-2xl border border-slate-200 dark:border-slate-800 space-y-6">
              <div className="flex justify-between items-center pb-4 border-b border-slate-100 dark:border-slate-800">
                <div>
                  <h3 className="font-bold dark:text-white">Supervising Mentors</h3>
                  <p className="text-xs text-slate-500">Every tech project can have a **maximum of 2 mentors**.</p>
                </div>
                <span className="bg-indigo-100 text-indigo-700 text-[10px] font-bold px-2 py-0.5 rounded">
                  {(project.mentors || []).length} / 2 Max
                </span>
              </div>

              <div className="space-y-4">
                {!project.mentors || project.mentors.length === 0 ? (
                  <p className="text-slate-500 text-xs">No supervising mentors assigned.</p>
                ) : (
                  project.mentors.map(m => (
                    <div key={m.mentor_id} className="flex justify-between items-center bg-slate-50 dark:bg-slate-800/40 p-3.5 rounded-xl">
                      <div className="flex items-center gap-3">
                        <div className="w-10 h-10 rounded-full bg-slate-200 dark:bg-slate-700 flex items-center justify-center font-bold text-slate-600 dark:text-slate-300">
                          {(m.name || '?').charAt(0)}
                        </div>
                        <div>
                          <h4 className="text-sm font-bold dark:text-white">{m.name}</h4>
                          <p className="text-xs text-slate-500">{m.email} · {m.expertise || 'Adviser'}</p>
                        </div>
                      </div>
                      {(isOrg || isAdmin) && (
                        <button onClick={() => handleRemoveMentor(m.mentor_id)} className="text-red-500 hover:text-red-700 text-xs font-semibold p-1 hover:bg-red-50 dark:hover:bg-red-950/30 rounded">Remove</button>
                      )}
                    </div>
                  ))
                )}
              </div>

              {(isOrg || isAdmin) && (project.mentors || []).length < 2 && (
                <form onSubmit={handleAddMentor} className="pt-4 border-t border-slate-100 dark:border-slate-800 space-y-3">
                  <h4 className="text-sm font-bold dark:text-white">Assign a Mentor</h4>
                  <div className="flex gap-2">
                    <input type="email" placeholder="Mentor email..." value={newMentorEmail} onChange={e => setNewMentorEmail(e.target.value)} required
                      className="flex-1 px-3 py-1.5 text-xs rounded border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 dark:text-white outline-none" />
                    <button type="submit" className="bg-primary hover:bg-blue-700 text-white text-xs px-4 py-1.5 rounded font-semibold transition-colors">Assign</button>
                  </div>
                </form>
              )}

              {(project.mentors || []).length >= 2 && (
                <div className="flex items-center gap-2 p-3 bg-amber-50 text-amber-700 border border-amber-200 rounded-xl text-xs">
                  <AlertTriangle className="w-4 h-4 shrink-0" />
                  <span>Maximum of 2 mentors assigned. Remove one to assign another supervisor.</span>
                </div>
              )}
            </div>
          </div>
        )}

        {activeTab === 'monitoring' && (
          <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
            <div className="lg:col-span-1 space-y-6">
              {(isAdmin || isMentor || isFaculty) && (
                <div className="bg-white dark:bg-panel p-6 rounded-2xl border border-slate-200 dark:border-slate-800 space-y-4">
                <div>
                  <h3 className="font-bold dark:text-white">Post Monitor Feedback</h3>
                  <p className="text-xs text-slate-500">Mentors can rate progress (1-5), set risk flags, and provide guidance.</p>
                </div>

                <form onSubmit={e => {
                  e.preventDefault();
                  if (!feedbackText) return;
                  feedbackMutation.mutate({
                    project_id: project.id,
                    mentor_id: user?.email || 'Unknown',
                    feedback_text: feedbackText,
                    rating: feedbackRating,
                    risk_flag: feedbackRisk,
                    timestamp: new Date().toISOString()
                  });
                }} className="space-y-4">
                  <div>
                    <label className="block text-xs font-semibold mb-1 text-slate-500">Progress Rating (1 - 5 Stars)</label>
                    <div className="flex gap-2">
                      {[1, 2, 3, 4, 5].map(val => (
                        <button key={val} type="button" onClick={() => setFeedbackRating(val)} className="p-1 hover:scale-110 transition-transform">
                          <Star className={`w-6 h-6 ${val <= feedbackRating ? 'text-amber-400 fill-amber-400' : 'text-slate-300'}`} />
                        </button>
                      ))}
                    </div>
                  </div>

                  <div>
                    <label className="block text-xs font-semibold mb-1 text-slate-500">Risk Severity Flag</label>
                    <select value={feedbackRisk} onChange={e => setFeedbackRisk(e.target.value as any)}
                      className="w-full px-3 py-1.5 text-xs rounded border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 dark:text-white outline-none">
                      <option value="Low Risk">🟢 Low Risk (Under Control)</option>
                      <option value="Medium Risk">🟡 Medium Risk (Needs Attention)</option>
                      <option value="High Risk">🔴 High Risk (Blocked / Danger)</option>
                    </select>
                  </div>

                  <div>
                    <label className="block text-xs font-semibold mb-1 text-slate-500">Observation & Remarks</label>
                    <textarea rows={4} placeholder="Type observation logs, issues, or advice..." value={feedbackText} onChange={e => setFeedbackText(e.target.value)} required
                      className="w-full p-3 text-xs rounded-xl border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 dark:text-white outline-none resize-none"></textarea>
                  </div>

                  <button type="submit" className="w-full bg-primary hover:bg-blue-700 text-white font-medium py-2 rounded-lg text-xs transition-colors">
                    Post Supervisor Log
                  </button>
                </form>
              </div>
              )}
            </div>

            <div className="lg:col-span-2 space-y-4">
              <h3 className="text-base font-bold dark:text-white">Supervisor Monitoring Logs & Risk Audits</h3>
              <div className="space-y-4">
                {!feedbacks || feedbacks.length === 0 ? (
                  <div className="bg-white dark:bg-panel p-8 text-center rounded-xl border border-slate-200 dark:border-slate-800">
                    <CheckCircle2 className="w-10 h-10 mx-auto text-emerald-500 mb-2" />
                    <p className="text-slate-500 text-sm">No supervisor risks or logs submitted yet.</p>
                  </div>
                ) : (
                  feedbacks.map(f => (
                    <div key={f.id} className="bg-white dark:bg-panel p-5 rounded-2xl border border-slate-200 dark:border-slate-800 shadow-sm space-y-3">
                      <div className="flex justify-between items-start flex-wrap gap-2">
                        <div className="flex items-center gap-2">
                          <div className="w-8 h-8 rounded-full bg-slate-100 dark:bg-slate-800 flex items-center justify-center font-bold text-primary text-xs">
                            {(f.mentor_id || '?').charAt(0).toUpperCase()}
                          </div>
                          <div>
                            <h5 className="font-bold text-sm dark:text-white">{f.mentor_id}</h5>
                            <p className="text-[10px] text-slate-400">{new Date(f.timestamp).toLocaleString()}</p>
                          </div>
                        </div>
                        <div className="flex items-center gap-2">
                          <span className={`text-[10px] font-bold px-2 py-0.5 rounded-full ${
                            f.risk_flag === 'High Risk' ? 'bg-red-100 text-red-700' :
                            f.risk_flag === 'Medium Risk' ? 'bg-amber-100 text-amber-700' :
                            'bg-emerald-100 text-emerald-700'
                          }`}>
                            {f.risk_flag}
                          </span>
                          <div className="flex gap-0.5">
                            {[1, 2, 3, 4, 5].map(val => (
                              <Star key={val} className={`w-3.5 h-3.5 ${val <= f.rating ? 'text-amber-400 fill-amber-400' : 'text-slate-200'}`} />
                            ))}
                          </div>
                        </div>
                      </div>
                      <p className="text-xs text-slate-600 dark:text-slate-350 leading-relaxed bg-slate-50 dark:bg-slate-800/30 p-3 rounded-lg">{f.feedback_text}</p>
                    </div>
                  ))
                )}
              </div>
            </div>
          </div>
        )}

        {activeTab === 'timeline' && (
          <div className="bg-white dark:bg-panel p-6 rounded-2xl border border-slate-200 dark:border-slate-800 shadow-sm animate-fade-in">
            <h3 className="font-bold text-lg dark:text-white mb-6">Project Timeline</h3>
            {(!project.start_date || !project.end_date) ? (
              <div className="text-center py-8 text-slate-500">Project Start and End dates must be set to view the timeline.</div>
            ) : (
              <div className="relative w-full overflow-x-auto pb-4">
                <div className="min-w-[800px]">
                  <div className="flex border-b border-slate-200 dark:border-slate-700 pb-2 mb-4 text-xs font-bold text-slate-400">
                    <div className="w-1/4">Phases & Tasks</div>
                    <div className="w-3/4 flex justify-between relative">
                      <span>Start: {project.start_date}</span>
                      <span>End: {project.end_date}</span>
                    </div>
                  </div>

                  {(() => {
                    const pStart = new Date(project.start_date).getTime();
                    const pEnd = new Date(project.end_date).getTime();
                    const totalDuration = pEnd - pStart || 1;

                    const getLeftPct = (dateStr: string) => {
                      if (!dateStr) return 0;
                      const d = new Date(dateStr).getTime();
                      if (d < pStart) return 0;
                      return ((d - pStart) / totalDuration) * 100;
                    };
                    
                    const getWidthPct = (startStr: string, endStr: string) => {
                      if (!startStr || !endStr) return 0;
                      const s = Math.max(new Date(startStr).getTime(), pStart);
                      const e = Math.min(new Date(endStr).getTime(), pEnd);
                      const w = ((e - s) / totalDuration) * 100;
                      return Math.max(w, 2); 
                    };

                    return (
                      <div className="space-y-6">
                        {(milestones || []).map(ms => {
                          const msStartStr = project.start_date; 
                          const left = getLeftPct(msStartStr);
                          const width = getWidthPct(msStartStr, ms.deadline);
                          const msProgress = getMilestoneProgress(ms.milestone_id);
                          const msFillClass = msProgress === 100 ? 'bg-green-500/40 border-green-500' : msProgress > 0 ? 'bg-blue-500/40 border-blue-500' : 'bg-slate-300/50 border-slate-400';
                          
                          return (
                            <div key={ms.id} className="relative">
                              <div className="flex items-center text-sm font-bold text-slate-700 dark:text-slate-300 mb-1">
                                <div className="w-1/4 truncate pr-4" title={ms.title}>{ms.title}</div>
                                <div className="w-3/4 h-6 bg-slate-100 dark:bg-slate-800 rounded relative">
                                  <div 
                                    className={`absolute top-0 bottom-0 ${msFillClass} border rounded-md transition-all duration-300 ${msProgress === 100 ? '' : 'border-dashed'}`} 
                                    style={{ left: `${left}%`, width: `${Math.max(width * msProgress / 100, msProgress > 0 ? 1 : 0)}%` }}
                                  ></div>
                                  <div 
                                    className="absolute top-0 bottom-0 border border-slate-300 dark:border-slate-600 rounded-md" 
                                    style={{ left: `${left}%`, width: `${width}%` }}
                                  ></div>
                                </div>
                              </div>
                              
                              {(tasks || []).filter(t => t.milestone_id === ms.id).map(t => {
                                const dObj = new Date(t.deadline);
                                dObj.setDate(dObj.getDate() - 3);
                                const tStartStr = dObj.toISOString().split('T')[0];
                                
                                const tLeft = getLeftPct(tStartStr);
                                const tWidth = getWidthPct(tStartStr, t.deadline);
                                const overlayClass = t.status === 'Completed' ? 'bg-green-500/30 border-green-500' : t.status === 'Blocked' ? 'bg-red-500/30 border-red-500' : 'bg-blue-500/30 border-blue-500';

                                return (
                                  <div key={t.id} className="flex items-center text-xs font-medium text-slate-500 mb-1">
                                    <div className="w-1/4 pl-4 truncate pr-4">- {t.task_title}</div>
                                    <div className="w-3/4 h-4 bg-slate-100 dark:bg-slate-800 rounded relative">
                                      <div 
                                        className={`absolute top-0 bottom-0 ${overlayClass} border rounded-md ${t.status === 'Completed' ? '' : 'border-dashed'}`} 
                                        style={{ left: `${tLeft}%`, width: `${tWidth}%` }}
                                      ></div>
                                    </div>
                                  </div>
                                );
                              })}
                            </div>
                          );
                        })}
                      </div>
                    );
                  })()}
                </div>
              </div>
            )}
          </div>
        )}

        {activeTab === 'evaluations' && (
          <EvaluationsTab projectId={project.id} />
        )}

        {activeTab === 'repository' && (
          <div className="space-y-6">
            <div className="bg-white dark:bg-panel p-6 rounded-2xl border border-slate-200 dark:border-slate-800">
              <h3 className="font-bold text-lg dark:text-white mb-4 flex items-center gap-2">
                <GitBranch className="w-5 h-5 text-amber-600" /> Repository Access
              </h3>
              {project.gitlab_project_id ? (
                <div className="space-y-4">
                  <div>
                    <label className="block text-xs font-semibold mb-1 text-slate-500">HTTP Clone URL</label>
                    <div className="flex gap-2">
                      <code className="flex-1 bg-slate-100 dark:bg-slate-800 px-3 py-2 rounded-lg text-sm font-mono text-slate-900 dark:text-slate-100 break-all">
                        {(project.repo_url || '').replace(/\/+$/, '')}.git
                      </code>
                      <button
                        onClick={() => {
                          navigator.clipboard.writeText(`${(project.repo_url || '').replace(/\/+$/, '')}.git`);
                        }}
                        className="px-3 py-2 bg-primary hover:bg-blue-700 text-white text-sm font-medium rounded-lg transition-colors flex items-center gap-2"
                      >
                        <Copy className="w-4 h-4" />
                        Copy
                      </button>
                    </div>
                    <p className="text-xs text-slate-500 mt-1">
                      Use this URL with your Git token as password: <code className="font-mono">git clone {(project.repo_url || '').replace(/\/+$/, '')}.git</code>
                    </p>
                  </div>

                  <div className="pt-4 border-t border-slate-100 dark:border-slate-800">
                    <label className="block text-xs font-semibold mb-1 text-slate-500">SSH Clone URL</label>
                    <div className="flex gap-2">
                      <code className="flex-1 bg-slate-100 dark:bg-slate-800 px-3 py-2 rounded-lg text-sm font-mono text-slate-900 dark:text-slate-100 break-all">
                        {(project.repo_url || '').replace('http:', 'ssh:').replace('https:', 'ssh:').replace(/\/plms\//, ':plms/').replace(/\/+$/, '')}.git
                      </code>
                      <button
                        onClick={() => {
                          const sshUrl = (project.repo_url || '').replace('http:', 'ssh:').replace('https:', 'ssh:').replace(/\/plms\//, ':plms/').replace(/\/+$/, '') + '.git';
                          navigator.clipboard.writeText(sshUrl);
                        }}
                        className="px-3 py-2 bg-slate-200 dark:bg-slate-700 hover:bg-slate-300 dark:hover:bg-slate-600 text-slate-700 dark:text-slate-200 text-sm font-medium rounded-lg transition-colors flex items-center gap-2"
                      >
                        <Copy className="w-4 h-4" />
                        Copy
                      </button>
                    </div>
                    <p className="text-xs text-slate-500 mt-1">Requires SSH key configured in GitLab profile.</p>
                  </div>

                  <div className="pt-4 border-t border-slate-100 dark:border-slate-800">
                    <a
                      href={project.repo_url || '#'}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="inline-flex items-center gap-2 text-primary hover:underline text-sm font-medium"
                    >
                      <GitBranch className="w-4 h-4" />
                      View on GitLab
                    </a>
                  </div>
                </div>
              ) : (
                <div className="text-center py-8 text-slate-500">
                  <GitBranch className="w-10 h-10 mx-auto text-slate-300 mb-2" />
                  <p className="text-sm">No repository provisioned yet.</p>
                  <p className="text-xs mt-1">Repository will be created automatically when the project is created, or use the <span className="font-medium text-primary">Retry</span> button if provisioning failed.</p>
                </div>
              )}
            </div>

            {(isAdmin || isOrg || isFaculty) && project.gitlab_project_id && (
              <div className="bg-white dark:bg-panel p-6 rounded-2xl border border-slate-200 dark:border-slate-800">
                <h3 className="font-bold text-lg dark:text-white mb-4 flex items-center gap-2">
                  <GitBranch className="w-5 h-5 text-amber-600" /> Repository Management
                </h3>
                <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
                  <button
                    onClick={() => api.freezeRepo(project.id).then(() => queryClient.invalidateQueries({ queryKey: ['projects', orgId] }))}
                    className="p-4 bg-slate-50 dark:bg-slate-800/50 rounded-xl border border-slate-200 dark:border-slate-700 text-left hover:border-primary transition-colors"
                  >
                    <p className="font-medium dark:text-white">{project.repo_frozen ? 'Unfreeze' : 'Freeze'} Repository</p>
                    <p className="text-xs text-slate-500 mt-1">
                      {project.repo_frozen
                        ? 'Allow write access (students can push again)'
                        : 'Make read-only for students (mentors/faculty keep write access)'}
                    </p>
                  </button>
                  <button
                    onClick={() => api.retryRepo(project.id).then(() => queryClient.invalidateQueries({ queryKey: ['projects', orgId] }))}
                    disabled={project.repo_status !== 'failed'}
                    className="p-4 bg-slate-50 dark:bg-slate-800/50 rounded-xl border border-slate-200 dark:border-slate-700 text-left hover:border-primary transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
                  >
                    <p className="font-medium dark:text-white">Retry Provisioning</p>
                    <p className="text-xs text-slate-500 mt-1">Re-attempt repository creation (only if failed)</p>
                  </button>
                  <a
                    href={`${import.meta.env.VITE_API_URL || ''}/api/core/gitlab/open?repo=${project.id}`}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="p-4 bg-slate-50 dark:bg-slate-800/50 rounded-xl border border-slate-200 dark:border-slate-700 text-left hover:border-primary transition-colors flex items-center justify-center"
                  >
                    <p className="font-medium dark:text-white">Open in GitLab</p>
                    <p className="text-xs text-slate-500 mt-1">Launch GitLab with SSO for this repository</p>
                  </a>
                </div>
              </div>
            )}
          </div>
        )}

        {activeTab === 'code' && (
          <CodeTab project={project} orgId={orgId} queryClient={queryClient} />
        )}
      </div>

      <MilestoneModal
        isOpen={showMilestoneModal}
        onClose={() => setShowMilestoneModal(false)}
        milestone={editingMilestone}
        projectId={project.id}
        projectEndDate={project.end_date}
        userEmail={user?.email || ''}
      />

      <TaskModal
        isOpen={showTaskModal}
        onClose={() => setShowTaskModal(false)}
        task={editingTask}
        projectId={project.id}
        orgId={project.orgId || orgId}
        milestones={milestones || []}
        teamMembers={project.team_members || []}
        tasks={tasks || []}
      />
    </div>
  );
}

function CodeTab({ project, orgId, queryClient }: { project: Project; orgId: string; queryClient: any }) {
  const [currentPath, setCurrentPath] = useState<string>('');
  const [selectedFile, setSelectedFile] = useState<RepoTreeItem | null>(null);
  const [fileContent, setFileContent] = useState<string>('');
  const [isLoadingFile, setIsLoadingFile] = useState(false);
  const [branches, setBranches] = useState<RepoBranch[]>([]);
  const [selectedBranch, setSelectedBranch] = useState<string>('main');
  const [treeItems, setTreeItems] = useState<RepoTreeItem[]>([]);
  const [expandedPaths, setExpandedPaths] = useState<Set<string>>(new Set(['']));
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (project.gitlab_project_id) {
      loadBranches();
      loadTree();
    }
  }, [project.gitlab_project_id, selectedBranch]);

  const loadBranches = async () => {
    try {
      const data = await api.getRepoBranches(project.id);
      setBranches(data);
      const defaultBranch = data.find(b => b.default)?.name || 'main';
      setSelectedBranch(defaultBranch);
    } catch (e) {
      console.error('Failed to load branches:', e);
    }
  };

  const loadTree = async (path: string = '') => {
    if (!project.gitlab_project_id) return;
    try {
      setError(null);
      const items = await api.getRepoTree(project.id, path, selectedBranch, false);
      setTreeItems(prev => {
        const filtered = prev.filter(item => item.path !== path);
        return [...filtered, ...items].sort((a, b) => {
          if (a.type !== b.type) return a.type === 'tree' ? -1 : 1;
          return a.name.localeCompare(b.name);
        });
      });
      setExpandedPaths(prev => new Set([...prev, path]));
    } catch (e) {
      console.error('Failed to load tree:', e);
      setError('Failed to load repository contents');
    }
  };

  const handleItemClick = (item: RepoTreeItem) => {
    if (item.type === 'tree') {
      const isExpanded = expandedPaths.has(item.path);
      if (isExpanded) {
        setExpandedPaths(prev => {
          const next = new Set(prev);
          next.delete(item.path);
          return next;
        });
      } else {
        loadTree(item.path);
      }
    } else {
      setSelectedFile(item);
      loadFileContent(item.path);
    }
  };

  const loadFileContent = async (path: string) => {
    setIsLoadingFile(true);
    setFileContent('');
    try {
      const file = await api.getRepoFile(project.id, path, selectedBranch);
      setFileContent(file.content);
    } catch (e) {
      console.error('Failed to load file:', e);
      setFileContent('Error loading file');
    } finally {
      setIsLoadingFile(false);
    }
  };

  const handleBranchChange = (branch: string) => {
    setSelectedBranch(branch);
    setCurrentPath('');
    setTreeItems([]);
    setExpandedPaths(new Set(['']));
    setSelectedFile(null);
    setFileContent('');
  };

  const getFileLanguage = (filename: string): string => {
    const ext = filename.split('.').pop()?.toLowerCase() || '';
    const langMap: Record<string, string> = {
      'js': 'javascript', 'ts': 'typescript', 'jsx': 'javascript', 'tsx': 'typescript',
      'py': 'python', 'java': 'java', 'cpp': 'cpp', 'c': 'c', 'cs': 'csharp',
      'go': 'go', 'rs': 'rust', 'rb': 'ruby', 'php': 'php', 'swift': 'swift',
      'kt': 'kotlin', 'scala': 'scala', 'html': 'html', 'css': 'css', 'scss': 'scss',
      'json': 'json', 'xml': 'xml', 'yaml': 'yaml', 'yml': 'yaml', 'md': 'markdown',
      'sql': 'sql', 'sh': 'bash', 'bash': 'bash', 'zsh': 'bash', 'dockerfile': 'dockerfile',
      'toml': 'toml', 'ini': 'ini', 'cfg': 'ini', 'conf': 'ini'
    };
    return langMap[ext] || 'plaintext';
  };

  if (!project.gitlab_project_id) {
    return (
      <div className="text-center py-16">
        <GitBranch className="w-16 h-16 mx-auto text-slate-300 mb-4" />
        <p className="text-slate-500 text-lg">No repository provisioned yet</p>
        <p className="text-slate-400 text-sm mt-2">Repository will be created automatically when the project is created</p>
      </div>
    );
  }

  return (
    <div className="h-[calc(100vh-320px)] min-h-[500px] flex bg-white dark:bg-slate-950 rounded-2xl border border-slate-200 dark:border-slate-800 overflow-hidden">
      <div className="w-72 border-r border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-900 flex flex-col">
        <div className="p-4 border-b border-slate-200 dark:border-slate-800">
          <h3 className="font-bold dark:text-white mb-3 flex items-center gap-2">
            <GitBranch className="w-5 h-5 text-amber-600" /> Code
          </h3>
          <select
            value={selectedBranch}
            onChange={e => handleBranchChange(e.target.value)}
            className="w-full px-3 py-2 text-sm rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 text-slate-700 dark:text-slate-200 outline-none focus:ring-2 focus:ring-primary"
          >
            {branches.map(b => (
              <option key={b.name} value={b.name}>
                {b.name} {b.default && '(default)'}
              </option>
            ))}
          </select>
        </div>

        <div className="flex-1 overflow-y-auto p-2">
          {error && (
            <div className="mb-2 p-2 bg-red-50 dark:bg-red-900/30 text-red-700 dark:text-red-400 text-xs rounded">
              {error}
            </div>
          )}
          <FileTree
            items={treeItems.filter(item => item.path.startsWith(currentPath) && item.path.split('/').length === currentPath.split('/').length + (currentPath ? 1 : 0))}
            expandedPaths={expandedPaths}
            onItemClick={handleItemClick}
            selectedFile={selectedFile}
            currentPath={currentPath}
            onNavigateUp={() => {
              const parts = currentPath.split('/').filter(Boolean);
              parts.pop();
              const newPath = parts.join('/');
              setCurrentPath(newPath);
            }}
          />
        </div>
      </div>

      <div className="flex-1 flex flex-col min-w-0">
        <div className="p-3 border-b border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-900">
          {selectedFile ? (
            <div className="flex items-center gap-2 text-sm">
              <span className="text-slate-400">/</span>
              {selectedFile.path.split('/').map((part, idx, arr) => (
                <span key={idx} className={idx === arr.length - 1 ? 'font-medium dark:text-white' : 'text-slate-500'}>
                  {part}{idx < arr.length - 1 && <span className="text-slate-400">/</span>}
                </span>
              ))}
            </div>
          ) : (
            <p className="text-sm text-slate-500">Select a file to view its contents</p>
          )}
        </div>

        <div className="flex-1 overflow-auto p-4">
          {selectedFile ? (
            <pre className="bg-slate-900 text-slate-100 p-4 rounded-lg font-mono text-sm leading-relaxed max-h-full overflow-auto">
              <code className={`language-${getFileLanguage(selectedFile.name)}`}>
                {isLoadingFile ? 'Loading...' : fileContent}
              </code>
            </pre>
          ) : (
            <div className="flex flex-col items-center justify-center h-full text-slate-500">
              <FileText className="w-16 h-16 mb-4 text-slate-300" />
              <p className="text-lg">No file selected</p>
              <p className="text-sm mt-1">Click on a file in the tree to view its contents</p>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

interface FileTreeProps {
  items: RepoTreeItem[];
  expandedPaths: Set<string>;
  onItemClick: (item: RepoTreeItem) => void;
  selectedFile: RepoTreeItem | null;
  currentPath: string;
  onNavigateUp: () => void;
}

function FileTree({ items, expandedPaths, onItemClick, selectedFile, currentPath, onNavigateUp }: FileTreeProps) {
  const grouped = useMemo(() => {
    const groups: Record<string, RepoTreeItem[]> = {};
    items.forEach(item => {
      const parent = item.path.substring(0, item.path.lastIndexOf('/'));
      if (!groups[parent]) groups[parent] = [];
      groups[parent].push(item);
    });
    return groups;
  }, [items]);

  const renderItems = (parentPath: string, depth: number = 0) => {
    const children = grouped[parentPath] || [];
    return children.map(item => (
      <div key={item.path} style={{ paddingLeft: `${depth * 16 + 8}px` }}>
        <div
          className={`flex items-center gap-2 px-2 py-1.5 rounded cursor-pointer transition-colors ${
            selectedFile?.path === item.path
              ? 'bg-primary/10 text-primary'
              : 'hover:bg-slate-100 dark:hover:bg-slate-800'
          }`}
          onClick={() => onItemClick(item)}
        >
          {item.type === 'tree' ? (
            <>
              <ChevronRight
                className={`w-4 h-4 text-slate-400 transition-transform ${expandedPaths.has(item.path) ? 'rotate-90' : ''}`}
              />
              <Folder className="w-4 h-4 text-amber-500" />
              <span className="text-sm font-medium dark:text-white">{item.name}</span>
            </>
          ) : (
            <>
              <span className="w-4" />
              <FileText className="w-4 h-4 text-slate-400" />
              <span className="text-sm dark:text-slate-200">{item.name}</span>
            </>
          )}
        </div>
        {item.type === 'tree' && expandedPaths.has(item.path) && renderItems(item.path, depth + 1)}
      </div>
    ));
  };

  return (
    <div className="space-y-0.5">
      {currentPath && (
        <div
          className="flex items-center gap-2 px-2 py-1.5 rounded cursor-pointer hover:bg-slate-100 dark:hover:bg-slate-800"
          onClick={onNavigateUp}
        >
          <ChevronRight className="w-4 h-4 text-slate-400 -rotate-90" />
          <Folder className="w-4 h-4 text-amber-500" />
          <span className="text-sm font-medium dark:text-white">..</span>
        </div>
      )}
      {renderItems(currentPath)}
      {items.length === 0 && !currentPath && (
        <div className="text-center py-8 text-slate-400 text-sm">Empty repository</div>
      )}
    </div>
  );
}
