import { useState } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { api } from '../lib/api';
import { useAuthStore } from '../store/authStore';
import { Plus, Check, X, MessageSquare, Calendar } from 'lucide-react';
import type { WeeklyLog } from '../types';

export function Logs() {
  const user = useAuthStore(s => s.user);
  const orgId = user?.orgId || '';
  const isAdmin = user?.role === 'admin';
  const isMentor = user?.role === 'mentor';
  const isFaculty = user?.role === 'faculty';
  const isStudent = user?.role === 'student';
  const queryClient = useQueryClient();

  const [selectedProjectId, setSelectedProjectId] = useState<string>('');
  const [showLogModal, setShowLogModal] = useState(false);
  const [showReviewModal, setShowReviewModal] = useState<WeeklyLog | null>(null);
  const [activeTab, setActiveTab] = useState<'logs' | 'tasks'>('logs');
  
  // New Log Form State
  const [weekNum, setWeekNum] = useState<number>(1);
  const [logContent, setLogContent] = useState('');
  
  // Review Form State
  const [reviewFeedback, setReviewFeedback] = useState('');

  // 1. Fetch assigned projects (backend handles scoping)
  const { data: rawProjects, isLoading: projectsLoading } = useQuery({
    queryKey: ['projects', orgId],
    queryFn: () => orgId ? api.getProjectsByOrg(orgId) : api.getProjects(),
    enabled: !!orgId || isAdmin
  });

  const projects = rawProjects || [];

  // Set default selected project
  if (projects.length > 0 && !selectedProjectId) {
    setSelectedProjectId(projects[0].id);
  }

  // 2. Fetch logs for selected project
  const { data: logs, isLoading: logsLoading } = useQuery({
    queryKey: ['logs', selectedProjectId],
    queryFn: () => api.getLogsByProject(selectedProjectId),
    enabled: !!selectedProjectId
  });

  // 2b. Fetch tasks for the Tasks tab
  const { data: tasks, isLoading: tasksLoading } = useQuery({
    queryKey: ['tasks', selectedProjectId],
    queryFn: () => api.getTasksByProject(selectedProjectId),
    enabled: !!selectedProjectId
  });

  // 3. Mutations
  const createLogMutation = useMutation({
    mutationFn: (log: Omit<WeeklyLog, 'id'>) => api.createLog(log),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['logs'] });
      setShowLogModal(false);
      setLogContent('');
    }
  });

  const updateLogMutation = useMutation({
    mutationFn: (args: { id: string, data: Partial<WeeklyLog> }) => api.updateLog(args.id, args.data),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['logs'] });
      setShowReviewModal(null);
      setReviewFeedback('');
    }
  });

  const handleSubmitLog = (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedProjectId) return;
    
    createLogMutation.mutate({
      orgId: orgId,
      projectId: selectedProjectId,
      weekNumber: weekNum,
      author: user?.name || user?.email || 'Unknown',
      date: new Date().toISOString().split('T')[0],
      content: logContent,
      status: 'pending'
    });
  };

  const handleReview = (status: 'approved' | 'rejected') => {
    if (!showReviewModal) return;
    updateLogMutation.mutate({
      id: showReviewModal.id,
      data: {
        status,
        feedback: reviewFeedback
      }
    });
  };

  if (projectsLoading) {
    return <div className="flex justify-center items-center h-full"><div className="w-8 h-8 border-4 border-primary border-t-transparent rounded-full animate-spin"></div></div>;
  }

  const sortedLogs = logs ? [...logs].sort((a, b) => b.weekNumber - a.weekNumber) : [];

  return (
    <div className="h-full flex flex-col animate-fade-in max-w-5xl mx-auto space-y-6">
      <div className="flex flex-col sm:flex-row justify-between items-start sm:items-center gap-4 bg-white dark:bg-panel p-6 rounded-2xl border border-slate-200 dark:border-slate-800 shadow-sm">
        <div>
          <h2 className="text-2xl font-bold dark:text-white">Weekly Progress Logs</h2>
          <p className="text-sm text-slate-500 mt-1">Submit updates, roadblocks, and get mentor feedback.</p>
        </div>
        <div className="flex items-center gap-4 w-full sm:w-auto">
          <select 
            value={selectedProjectId} 
            onChange={(e) => setSelectedProjectId(e.target.value)}
            className="px-4 py-2 bg-slate-50 dark:bg-slate-900 border border-slate-200 dark:border-slate-700 rounded-lg text-sm font-medium focus:ring-2 focus:ring-primary outline-none flex-1 sm:flex-none dark:text-white"
          >
            {projects.length === 0 && <option value="">No projects assigned</option>}
            {projects.map(p => (
              <option key={p.id} value={p.id}>{p.project_name}</option>
            ))}
          </select>
          {isStudent && (
            <button 
              onClick={() => setShowLogModal(true)}
              disabled={!selectedProjectId}
              className="bg-primary hover:bg-blue-700 disabled:bg-slate-300 text-white px-4 py-2 rounded-lg text-sm font-semibold flex items-center gap-2 transition-colors whitespace-nowrap"
            >
              <Plus className="w-4 h-4" /> New Log
            </button>
          )}
        </div>
      </div>

      <div className="flex border-b border-slate-200 dark:border-slate-800 overflow-x-auto gap-4 scrollbar-none">
        {(['logs', 'tasks'] as const).map((tab) => (
          <button 
            key={tab} 
            onClick={() => setActiveTab(tab)} 
            className={`pb-3 text-sm font-semibold border-b-2 px-1 transition-all whitespace-nowrap capitalize ${activeTab === tab ? 'border-primary text-primary' : 'border-transparent text-slate-500 hover:text-slate-800 dark:hover:text-white'}`}
          >
            {tab === 'logs' ? 'Weekly Logs' : 'Tasks'}
          </button>
        ))}
      </div>

      {activeTab === 'logs' && (
        logsLoading ? (
          <div className="flex-1 flex justify-center items-center"><div className="w-8 h-8 border-4 border-primary border-t-transparent rounded-full animate-spin"></div></div>
        ) : (
        <div className="space-y-4 pb-10">
          {sortedLogs.length === 0 ? (
            <div className="text-center text-slate-500 py-16 bg-white dark:bg-panel rounded-2xl border border-slate-200 dark:border-slate-800">
              <Calendar className="w-12 h-12 mx-auto text-slate-300 mb-4" />
              <p>No logs found for this project yet.</p>
            </div>
          ) : (
            sortedLogs.map(log => (
              <div key={log.id} className="bg-white dark:bg-panel p-6 rounded-2xl border border-slate-200 dark:border-slate-800 shadow-sm relative overflow-hidden group flex flex-col md:flex-row gap-6">
                <div className={`absolute top-0 left-0 w-1.5 h-full ${
                  log.status === 'approved' ? 'bg-green-500' :
                  log.status === 'rejected' ? 'bg-red-500' : 'bg-orange-400'
                }`}></div>
                
                <div className="flex-1">
                  <div className="flex justify-between items-start mb-4">
                    <div className="flex items-center gap-4">
                      <div className="w-12 h-12 rounded-xl bg-slate-100 dark:bg-slate-800 flex items-center justify-center font-bold text-primary text-lg border border-slate-200 dark:border-slate-700">
                        W{log.weekNumber}
                      </div>
                      <div>
                        <h4 className="font-bold text-slate-900 dark:text-white text-lg">{log.author}</h4>
                        <p className="text-sm text-slate-500 flex items-center gap-1.5"><Calendar className="w-3.5 h-3.5" /> {log.date}</p>
                      </div>
                    </div>
                    <span className={`px-3 py-1 rounded-full text-xs font-bold uppercase tracking-wider ${
                      log.status === 'approved' ? 'bg-green-100 text-green-700 dark:bg-green-900/30 dark:text-green-400' :
                      log.status === 'rejected' ? 'bg-red-100 text-red-700 dark:bg-red-900/30 dark:text-red-400' :
                      'bg-orange-100 text-orange-700 dark:bg-orange-900/30 dark:text-orange-400'
                    }`}>
                      {log.status}
                    </span>
                  </div>
                  <div className="prose prose-sm dark:prose-invert max-w-none text-slate-700 dark:text-slate-300">
                    <p className="whitespace-pre-wrap">{log.content}</p>
                  </div>
                </div>

                {(log.feedback || isMentor || isFaculty) && (
                  <div className="w-full md:w-80 bg-slate-50 dark:bg-slate-900/50 rounded-xl p-4 border border-slate-200 dark:border-slate-800 flex flex-col">
                    <h5 className="text-sm font-bold text-slate-700 dark:text-slate-300 flex items-center gap-2 mb-3">
                      <MessageSquare className="w-4 h-4" /> Mentor Feedback
                    </h5>
                    {log.feedback ? (
                      <p className="text-sm text-slate-600 dark:text-slate-400 whitespace-pre-wrap flex-1">{log.feedback}</p>
                    ) : (
                      <p className="text-sm text-slate-400 italic flex-1">No feedback provided yet.</p>
                    )}
                    
                    {(isMentor || isFaculty) && log.status === 'pending' && (
                      <button 
                        onClick={() => {
                          setShowReviewModal(log);
                          setReviewFeedback(log.feedback || '');
                        }}
                        className="mt-4 w-full bg-white dark:bg-slate-800 border border-slate-300 dark:border-slate-600 hover:bg-slate-50 dark:hover:bg-slate-700 text-slate-700 dark:text-white px-4 py-2 rounded-lg text-sm font-medium transition-colors"
                      >
                        Review Log
                      </button>
                    )}
                  </div>
                )}
              </div>
            ))
          )}
        </div>
      ))}

      {activeTab === 'tasks' && (
        <div className="bg-white dark:bg-panel rounded-2xl border border-slate-200 dark:border-slate-800 shadow-sm overflow-hidden">
          <div className="p-6 border-b border-slate-200 dark:border-slate-800 flex justify-between items-center">
            <div>
              <h3 className="font-bold dark:text-white">Project Tasks</h3>
              <p className="text-xs text-slate-500 mt-0.5">{tasks?.length ?? 0} tasks in the selected project</p>
            </div>
          </div>
          {tasksLoading ? (
            <div className="flex justify-center items-center py-16"><div className="w-8 h-8 border-4 border-primary border-t-transparent rounded-full animate-spin"></div></div>
          ) : tasks && tasks.length > 0 ? (
            <ul className="divide-y divide-slate-100 dark:divide-slate-800">
              {tasks.map(t => (
                <li key={t.id} className="p-5 flex flex-col sm:flex-row sm:items-center gap-3 hover:bg-slate-50 dark:hover:bg-slate-800/40 transition-colors">
                  <div className="flex-1 min-w-0">
                    <div className="flex items-center gap-2">
                      <h4 className="font-semibold text-sm text-slate-900 dark:text-white line-clamp-1">{t.task_title || t.title}</h4>
                      <span className={`px-2 py-0.5 text-[10px] font-bold rounded capitalize shrink-0 ${
                        t.status === 'Completed' ? 'bg-green-100 text-green-700 dark:bg-green-900/30 dark:text-green-400' :
                        t.status === 'In Progress' ? 'bg-blue-100 text-blue-700 dark:bg-blue-900/30 dark:text-blue-400' :
                        'bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-300'
                      }`}>
                        {t.status}
                      </span>
                    </div>
                    <p className="text-xs text-slate-500 mt-1 line-clamp-2">{t.description}</p>
                  </div>
                  <div className="flex items-center gap-3 shrink-0 flex-wrap">
                    <span className="text-xs text-slate-500">Assignee: <span className="font-medium text-slate-700 dark:text-slate-300">{t.assignee || 'Unassigned'}</span></span>
                    <span className={`px-2 py-0.5 text-[10px] font-bold rounded capitalize ${
                      t.priority === 'Critical' ? 'bg-red-100 text-red-700 dark:bg-red-900/30 dark:text-red-400' :
                      t.priority === 'High' || t.priority === 'high' ? 'bg-orange-100 text-orange-700 dark:bg-orange-900/30 dark:text-orange-400' :
                      t.priority === 'Medium' || t.priority === 'medium' ? 'bg-yellow-100 text-yellow-700 dark:bg-yellow-900/30 dark:text-yellow-400' :
                      'bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-300'
                    }`}>
                      {t.priority}
                    </span>
                    <span className="text-[10px] text-slate-400">Due {t.deadline}</span>
                  </div>
                </li>
              ))}
            </ul>
          ) : (
            <div className="text-center text-slate-500 py-16">
              <Calendar className="w-12 h-12 mx-auto text-slate-300 mb-4" />
              <p>No tasks found for this project yet.</p>
            </div>
          )}
        </div>
      )}

      {/* New Log Modal */}
      {showLogModal && (
        <div className="fixed inset-0 bg-black/50 z-50 flex items-center justify-center backdrop-blur-sm p-4">
          <div className="bg-white dark:bg-panel p-6 rounded-2xl shadow-2xl w-full max-w-lg border border-slate-200 dark:border-slate-700">
            <div className="flex justify-between items-center mb-6">
              <h3 className="text-xl font-bold dark:text-white">Submit Weekly Log</h3>
              <button onClick={() => setShowLogModal(false)} className="text-slate-400 hover:text-slate-600 dark:hover:text-white"><X className="w-5 h-5" /></button>
            </div>
            
            <form onSubmit={handleSubmitLog} className="space-y-4">
              <div>
                <label className="block text-sm font-medium mb-1 dark:text-slate-200">Week Number</label>
                <input 
                  type="number" 
                  min="1"
                  value={weekNum} 
                  onChange={e => setWeekNum(parseInt(e.target.value) || 1)} 
                  required
                  className="w-24 px-4 py-2 rounded-lg border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 dark:text-white focus:ring-2 focus:ring-primary outline-none" 
                />
              </div>
              
              <div>
                <label className="block text-sm font-medium mb-1 dark:text-slate-200">Progress & Blockers</label>
                <textarea 
                  rows={6} 
                  value={logContent} 
                  onChange={e => setLogContent(e.target.value)} 
                  required
                  placeholder="What did you accomplish this week? Any blockers? What's the plan for next week?"
                  className="w-full px-4 py-3 rounded-lg border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 dark:text-white focus:ring-2 focus:ring-primary outline-none resize-none"
                ></textarea>
              </div>
              
              <div className="pt-2">
                <button 
                  type="submit" 
                  disabled={createLogMutation.isPending}
                  className="w-full bg-primary hover:bg-blue-700 disabled:bg-blue-400 text-white font-medium py-2.5 rounded-lg transition-colors flex justify-center items-center gap-2"
                >
                  Submit Log
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Review Modal (Mentor Only) */}
      {showReviewModal && (
        <div className="fixed inset-0 bg-black/50 z-50 flex items-center justify-center backdrop-blur-sm p-4">
          <div className="bg-white dark:bg-panel p-6 rounded-2xl shadow-2xl w-full max-w-lg border border-slate-200 dark:border-slate-700">
            <div className="flex justify-between items-center mb-4">
              <h3 className="text-xl font-bold dark:text-white">Review Week {showReviewModal.weekNumber} Log</h3>
              <button onClick={() => setShowReviewModal(null)} className="text-slate-400 hover:text-slate-600 dark:hover:text-white"><X className="w-5 h-5" /></button>
            </div>
            
            <div className="mb-6 bg-slate-50 dark:bg-slate-900/50 p-4 rounded-xl border border-slate-200 dark:border-slate-800">
              <p className="text-sm font-medium text-slate-500 mb-1">Student: {showReviewModal.author}</p>
              <p className="text-sm text-slate-700 dark:text-slate-300 whitespace-pre-wrap">{showReviewModal.content}</p>
            </div>

            <div className="space-y-4">
              <div>
                <label className="block text-sm font-medium mb-1 dark:text-slate-200">Feedback / Advice</label>
                <textarea 
                  rows={4} 
                  value={reviewFeedback} 
                  onChange={e => setReviewFeedback(e.target.value)} 
                  placeholder="Provide constructive feedback..."
                  className="w-full px-4 py-3 rounded-lg border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 dark:text-white focus:ring-2 focus:ring-primary outline-none resize-none"
                ></textarea>
              </div>
              
              <div className="flex gap-3 pt-2">
                <button 
                  onClick={() => handleReview('rejected')}
                  disabled={updateLogMutation.isPending}
                  className="flex-1 bg-red-100 text-red-700 hover:bg-red-200 dark:bg-red-900/30 dark:text-red-400 dark:hover:bg-red-900/50 font-semibold py-2.5 rounded-lg transition-colors flex justify-center items-center gap-2"
                >
                  <X className="w-4 h-4" /> Request Revision
                </button>
                <button 
                  onClick={() => handleReview('approved')}
                  disabled={updateLogMutation.isPending}
                  className="flex-1 bg-green-500 hover:bg-green-600 text-white font-semibold py-2.5 rounded-lg transition-colors flex justify-center items-center gap-2"
                >
                  <Check className="w-4 h-4" /> Approve Log
                </button>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
