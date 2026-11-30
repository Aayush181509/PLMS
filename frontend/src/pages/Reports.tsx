import { useMemo } from 'react';
import { useQuery } from '@tanstack/react-query';
import { api } from '../lib/api';
import { useAuthStore } from '../store/authStore';
import { BarChart3, TrendingUp, CheckCircle2, AlertTriangle, Layers } from 'lucide-react';
import { cn } from '../components/layout/AppLayout';

export function Reports() {
  const user = useAuthStore(s => s.user);
  const orgId = user?.orgId || '';
  const isAdmin = user?.role === 'admin';

  // 1. Fetch Projects (backend handles scoping)
  const { data: rawProjects, isLoading: projectsLoading } = useQuery({
    queryKey: ['projects', orgId],
    queryFn: () => orgId ? api.getProjectsByOrg(orgId) : api.getProjects(),
    enabled: !!orgId || isAdmin
  });

  const projects = useMemo(() => rawProjects || [], [rawProjects]);

  // 2. Fetch Tasks (For all visible projects)
  const { data: tasks, isLoading: tasksLoading } = useQuery({
    queryKey: ['tasks', 'reports', projects.map(p => p.id)],
    queryFn: () => api.getTasksByProjects(projects.map(p => p.id)),
    enabled: projects.length > 0
  });

  if (projectsLoading || tasksLoading) {
    return <div className="flex justify-center items-center h-full"><div className="w-8 h-8 border-4 border-primary border-t-transparent rounded-full animate-spin"></div></div>;
  }

  // --- Metrics Calculations ---
  const totalProjects = projects.length;
  const avgProgress = projects.length > 0 ? Math.round(projects.reduce((acc, p) => acc + p.progress, 0) / projects.length) : 0;

  const totalTasks = tasks?.length || 0;
  const completedTasks = tasks?.filter(t => t.status === 'Completed').length || 0;
  const taskCompletionRate = totalTasks > 0 ? Math.round((completedTasks / totalTasks) * 100) : 0;

  const criticalTasks = tasks?.filter(t => t.priority === 'Critical' && t.status !== 'Completed').length || 0;

  return (
    <div className="h-full flex flex-col animate-fade-in max-w-6xl mx-auto space-y-8">
      <div>
        <h2 className="text-2xl font-bold dark:text-white flex items-center gap-2">
          <BarChart3 className="w-6 h-6 text-primary" /> Analytics & Reports
        </h2>
        <p className="text-sm text-slate-500 mt-1">Real-time metrics for your assigned projects and task velocities.</p>
      </div>

      {/* KPI Stats Grid */}
      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-6">
        <StatCard title="Total Projects" value={totalProjects.toString()} icon={<Layers />} color="text-blue-500" bg="bg-blue-100 dark:bg-blue-900/30" />
        <StatCard title="Avg. Project Progress" value={`${avgProgress}%`} icon={<TrendingUp />} color="text-green-500" bg="bg-green-100 dark:bg-green-900/30" />
        <StatCard title="Task Completion Rate" value={`${taskCompletionRate}%`} icon={<CheckCircle2 />} color="text-purple-500" bg="bg-purple-100 dark:bg-purple-900/30" />
        <StatCard title="Critical Pending Tasks" value={criticalTasks.toString()} icon={<AlertTriangle />} color="text-red-500" bg="bg-red-100 dark:bg-red-900/30" />
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        {/* Project Health Chart (CSS progress bars) */}
        <div className="bg-white dark:bg-panel p-6 rounded-2xl border border-slate-200 dark:border-slate-800 shadow-sm">
          <h3 className="font-bold text-lg text-slate-800 dark:text-white mb-6">Project Progress Tracker</h3>
          {projects.length === 0 ? (
            <p className="text-sm text-slate-500">No projects to display.</p>
          ) : (
            <div className="space-y-6">
              {projects.map(p => (
                <div key={p.id}>
                  <div className="flex justify-between text-sm mb-2">
                    <span className="font-medium text-slate-700 dark:text-slate-200 truncate pr-4">{p.project_name}</span>
                    <span className="text-slate-500 font-bold">{p.progress}%</span>
                  </div>
                  <div className="w-full bg-slate-100 dark:bg-slate-800 rounded-full h-2.5 overflow-hidden flex">
                    <div className={cn("h-2.5 rounded-full transition-all duration-1000", p.progress === 100 ? "bg-green-500" : "bg-primary")} style={{ width: `${p.progress}%` }}></div>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>

        {/* Task Velocity (CSS blocks) */}
        <div className="bg-white dark:bg-panel p-6 rounded-2xl border border-slate-200 dark:border-slate-800 shadow-sm">
          <h3 className="font-bold text-lg text-slate-800 dark:text-white mb-6">Aggregated Task Status</h3>
          {totalTasks === 0 ? (
             <p className="text-sm text-slate-500">No tasks to display.</p>
          ) : (
            <div className="space-y-4">
              <TaskStatusRow label="To Do" count={tasks!.filter(t => t.status === 'To Do').length} total={totalTasks} color="bg-slate-300 dark:bg-slate-600" />
              <TaskStatusRow label="In Progress" count={tasks!.filter(t => t.status === 'In Progress').length} total={totalTasks} color="bg-blue-500" />
              <TaskStatusRow label="Review" count={tasks!.filter(t => t.status === 'Review').length} total={totalTasks} color="bg-purple-500" />
              <TaskStatusRow label="Blocked" count={tasks!.filter(t => t.status === 'Blocked').length} total={totalTasks} color="bg-red-500" />
              <TaskStatusRow label="Completed" count={completedTasks} total={totalTasks} color="bg-green-500" />
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

function StatCard({ title, value, icon, color, bg }: { title: string, value: string, icon: React.ReactNode, color: string, bg: string }) {
  return (
    <div className="bg-white dark:bg-panel p-6 rounded-2xl border border-slate-200 dark:border-slate-800 shadow-sm flex items-center gap-4">
      <div className={`w-14 h-14 rounded-xl flex items-center justify-center ${bg} ${color}`}>
        {icon}
      </div>
      <div>
        <p className="text-sm font-medium text-slate-500 dark:text-slate-400">{title}</p>
        <h4 className="text-2xl font-black text-slate-900 dark:text-white mt-0.5">{value}</h4>
      </div>
    </div>
  );
}

function TaskStatusRow({ label, count, total, color }: { label: string, count: number, total: number, color: string }) {
  const percentage = Math.round((count / total) * 100) || 0;
  return (
    <div className="flex items-center gap-4">
      <div className="w-24 text-sm font-medium text-slate-600 dark:text-slate-300">{label}</div>
      <div className="flex-1 bg-slate-100 dark:bg-slate-800 rounded-full h-3 overflow-hidden">
        <div className={`h-full ${color} rounded-full`} style={{ width: `${percentage}%` }}></div>
      </div>
      <div className="w-12 text-right text-sm font-bold text-slate-500">{count}</div>
    </div>
  );
}
