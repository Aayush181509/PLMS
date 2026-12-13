import { useState } from 'react';
import { 
  Search, 
  Filter, 
  Trash2, 
  Pencil, 
  Archive, 
  Calendar, 
  ChevronRight, 
  Briefcase,
  Building2,
  GitBranch
} from 'lucide-react';
import type { Project } from '../../types';

interface ProjectListProps {
  projects: Project[];
  isOrg: boolean;
  userRole?: string;
  onSelectProject: (id: string) => void;
  onEditProject: (p: Project) => void;
  onArchiveProject: (id: string) => void;
  onDeleteProject: (id: string) => void;
}

export function ProjectList({ 
  projects, 
  isOrg, 
  userRole,
  onSelectProject, 
  onEditProject, 
  onArchiveProject, 
  onDeleteProject 
}: ProjectListProps) {
  const [search, setSearch] = useState('');
  const [statusFilter, setStatusFilter] = useState<string>('all');

  // Filter projects by status & search
  let filteredProj = projects || [];
  if (statusFilter !== 'all') {
    if (statusFilter === 'Archived') {
      filteredProj = filteredProj.filter(p => p.status === 'Archived');
    } else {
      filteredProj = filteredProj.filter(p => p.status === statusFilter);
    }
  } else {
    // By default hide archived projects unless selected
    filteredProj = filteredProj.filter(p => p.status !== 'Archived');
  }

  if (search) {
    const q = search.toLowerCase();
    filteredProj = filteredProj.filter(p => (p.project_name || p.title || '').toLowerCase().includes(q) || (p.description || '').toLowerCase().includes(q));
  }

  return (
    <>
      <div className="flex flex-col sm:flex-row justify-between items-start sm:items-center gap-4 mb-6">
        <div>
          <h2 className="text-2xl font-bold dark:text-white flex items-center gap-2">
            <Briefcase className="w-6 h-6 text-primary" /> Projects
          </h2>
          <p className="text-sm text-slate-500">Manage team projects, milestones, task dependencies, and risk feedback.</p>
        </div>
      </div>

      <div className="flex flex-col sm:flex-row gap-3 items-center">
        <div className="relative flex-1 w-full">
          <Search className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-slate-400" />
          <input type="text" placeholder="Search projects..." value={search} onChange={e => setSearch(e.target.value)}
            className="w-full pl-10 pr-4 py-2 rounded-lg border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 dark:text-white focus:ring-2 focus:ring-primary outline-none text-sm transition-all" />
        </div>
        <div className="flex items-center gap-2 w-full sm:w-auto">
          <Filter className="w-4 h-4 text-slate-400" />
          <select value={statusFilter} onChange={e => setStatusFilter(e.target.value)}
            className="w-full sm:w-auto px-3 py-2 rounded-lg border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 dark:text-white text-sm outline-none">
            <option value="all">All Projects</option>
            <option value="Draft">Draft</option>
            <option value="Planning">Planning</option>
            <option value="In Progress">In Progress</option>
            <option value="On Hold">On Hold</option>
            <option value="Completed">Completed</option>
            <option value="Cancelled">Cancelled</option>
            <option value="Archived">Archived (Deleted/Hidden)</option>
          </select>
        </div>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-6 mt-6">
        {filteredProj.length === 0 ? (
          <div className="col-span-full bg-white dark:bg-panel p-12 text-center rounded-xl border border-slate-200 dark:border-slate-800">
            <Briefcase className="w-12 h-12 mx-auto text-slate-300 mb-3" />
            <p className="text-slate-500 font-medium">No projects found.</p>
            <p className="text-slate-400 text-xs mt-1">Try refining your search or add a new project.</p>
          </div>
        ) : (
          filteredProj.map(p => (
            <div key={p.id} className="bg-white dark:bg-panel p-6 rounded-2xl border border-slate-200 dark:border-slate-800 shadow-sm hover:shadow-md transition-all flex flex-col justify-between group relative overflow-hidden">
              <div className="space-y-4">
                <div className="flex justify-between items-start">
                  <span className={`px-2.5 py-1 rounded-full text-xs font-semibold border ${
                    p.status === 'In Progress' ? 'bg-blue-50 text-blue-700 border-blue-200 dark:bg-blue-900/20 dark:text-blue-400' :
                    p.status === 'Completed' ? 'bg-emerald-50 text-emerald-700 border-emerald-200 dark:bg-emerald-900/20 dark:text-emerald-400' :
                    p.status === 'Archived' ? 'bg-slate-100 text-slate-700 border-slate-300' :
                    'bg-orange-50 text-orange-700 border-orange-200 dark:bg-orange-900/20'
                  }`}>
                    {p.status}
                  </span>
                  {p.classroomId && (
                    <span className="px-2.5 py-1 rounded-full text-xs font-semibold border bg-purple-50 text-purple-700 border-purple-200 dark:bg-purple-900/20 dark:text-purple-400 flex items-center gap-1">
                      <Building2 className="w-3 h-3" /> Class
                    </span>
                  )}
                  <div className="flex items-center gap-1 md:opacity-0 md:group-hover:opacity-100 transition-opacity">
                    {(isOrg || userRole === 'faculty') && (
                      <>
                        <button onClick={() => onEditProject(p)} aria-label="Edit project" className="p-2 text-slate-500 hover:text-primary rounded-lg hover:bg-slate-100 dark:hover:bg-slate-800">
                          <Pencil className="w-4 h-4" />
                        </button>
                        <button onClick={() => onArchiveProject(p.id)} aria-label="Archive project" className="p-2 text-slate-500 hover:text-orange-500 rounded-lg hover:bg-slate-100 dark:hover:bg-slate-800" title="Archive">
                          <Archive className="w-4 h-4" />
                        </button>
                        <button onClick={() => onDeleteProject(p.id)} aria-label="Delete project" className="p-2 text-red-500 hover:text-red-700 rounded-lg hover:bg-slate-100 dark:hover:bg-slate-800" title="Delete">
                          <Trash2 className="w-4 h-4" />
                        </button>
                      </>
                    )}
                  </div>
                </div>
                <div>
                  <h3 className="text-lg font-bold text-slate-900 dark:text-slate-100 line-clamp-1 group-hover:text-primary transition-colors cursor-pointer" onClick={() => onSelectProject(p.id)}>
                    {p.project_name || p.title}
                  </h3>
                  <p className="text-sm text-slate-500 dark:text-slate-400 mt-2 line-clamp-2">{p.description}</p>
                </div>
              </div>

              <div className="mt-6 pt-4 border-t border-slate-100 dark:border-slate-800 space-y-4">
                <div className="flex justify-between items-center text-xs text-slate-500">
                  <span className="flex items-center gap-1"><Calendar className="w-3.5 h-3.5" /> {p.dueDate || p.end_date}</span>
                  <span className="font-semibold">{p.progress || 0}% Done</span>
                </div>
                <div className="w-full bg-slate-100 dark:bg-slate-800 h-2 rounded-full overflow-hidden">
                  <div className="bg-primary h-full rounded-full transition-all duration-500" style={{ width: `${p.progress || 0}%` }}></div>
                </div>
                <div className="flex justify-between items-center">
                  <div className="flex -space-x-2 overflow-hidden">
                    {(p.team_members || []).slice(0, 3).map((m, i) => (
                      <div key={i} className="inline-block h-6 w-6 rounded-full ring-2 ring-white dark:ring-panel bg-slate-200 dark:bg-slate-700 flex items-center justify-center text-[10px] font-bold text-slate-600 dark:text-slate-300">
                        {(m.full_name || m.name || '?').charAt(0)}
                      </div>
                    ))}
                    {(p.team_members || []).length > 3 && (
                      <span className="flex items-center justify-center text-[10px] font-bold h-6 w-6 rounded-full bg-slate-300 ring-2 ring-white text-slate-800">+{(p.team_members || []).length - 3}</span>
                    )}
                  </div>
                  <div className="flex items-center gap-1">
                    {p.repo_url && (
                      <a
                        href={p.repo_url}
                        target="_blank"
                        rel="noopener noreferrer"
                        aria-label="Open repository in GitLab"
                        title="Open repository in GitLab"
                        className="text-slate-500 hover:text-amber-600 text-xs font-semibold flex items-center gap-1 px-2 py-2 -mb-1 rounded-lg hover:bg-amber-50 dark:hover:bg-amber-900/20 transition-colors"
                      >
                        <GitBranch className="w-4 h-4" /> GitLab
                      </a>
                    )}
                    <button onClick={() => onSelectProject(p.id)} className="text-primary hover:text-blue-700 text-xs font-semibold flex items-center gap-1 group px-2 py-2 -mr-2 -mb-1 rounded-lg hover:bg-primary/10 transition-colors">
                      Workspace <ChevronRight className="w-4 h-4 transform group-hover:translate-x-1 transition-transform" />
                    </button>
                  </div>
                </div>
              </div>
            </div>
          ))
        )}
      </div>
    </>
  );
}
