import { useState, useEffect } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { api } from '../../lib/api';
import { useAuthStore } from '../../store/authStore';
import { X } from 'lucide-react';
import type { Project, ProjectStatus } from '../../types';

interface ProjectModalProps {
  isOpen: boolean;
  onClose: () => void;
  project: Project | null;
  orgId: string;
  classrooms: any[];
}

export function ProjectModal({ isOpen, onClose, project, orgId, classrooms }: ProjectModalProps) {
  const user = useAuthStore(s => s.user);
  const queryClient = useQueryClient();

  const [projName, setProjName] = useState('');
  const [projDesc, setProjDesc] = useState('');
  const [projStart, setProjStart] = useState('');
  const [projEnd, setProjEnd] = useState('');
  const [projStatus, setProjStatus] = useState<ProjectStatus>('Draft');
  const [projClassroomId, setProjClassroomId] = useState('');

  useEffect(() => {
    if (project) {
      setProjName(project.project_name || project.title || '');
      setProjDesc(project.description || '');
      setProjStart(project.start_date || '');
      setProjEnd(project.end_date || project.dueDate || '');
      setProjStatus(project.status || 'Draft');
      setProjClassroomId(project.classroomId || '');
    } else {
      setProjName('');
      setProjDesc('');
      setProjStart('');
      setProjEnd('');
      setProjStatus('Draft');
      setProjClassroomId('');
    }
  }, [project]);

  const createProjMutation = useMutation({
    mutationFn: (newProj: Omit<Project, 'id'>) => api.createProject(newProj),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['projects', orgId] });
      onClose();
    }
  });

  const updateProjMutation = useMutation({
    mutationFn: (args: { id: string, data: Partial<Project> }) => api.updateProject(args.id, args.data),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['projects', orgId] });
      onClose();
    }
  });

  if (!isOpen) return null;

  return (
    <div className="fixed inset-0 bg-black/50 z-50 flex items-center justify-center backdrop-blur-sm">
      <div className="bg-white dark:bg-panel p-6 rounded-2xl shadow-2xl w-full max-w-md border border-slate-200 dark:border-slate-700 animate-fade-in">
        <div className="flex justify-between items-center mb-6">
          <h3 className="text-lg font-bold dark:text-white">{project ? 'Edit Project Details' : 'Launch New Project'}</h3>
          <button onClick={onClose} className="text-slate-400 hover:text-slate-600 dark:hover:text-white"><X className="w-5 h-5" /></button>
        </div>
        <form onSubmit={e => {
          e.preventDefault();
          const payload = {
            orgId,
            title: projName,
            project_id: project ? project.project_id : '',
            project_name: projName,
            description: projDesc,
            owner_manager: user?.uid || '',
            start_date: projStart,
            end_date: projEnd,
            dueDate: projEnd,
            status: projStatus,
            progress: project ? project.progress : 0,
            team_members: project ? project.team_members : [],
            mentors: project ? project.mentors : [],
            classroomId: projClassroomId || undefined,
            created_at: project ? project.created_at : new Date().toISOString(),
            updated_at: new Date().toISOString()
          };
          if (project) {
            updateProjMutation.mutate({ id: project.id, data: payload });
          } else {
            createProjMutation.mutate(payload);
          }
        }} className="space-y-4">
          <div>
            <label className="block text-sm font-medium mb-1 dark:text-slate-200">Project Name</label>
            <input type="text" value={projName} onChange={e => setProjName(e.target.value)} required
              className="w-full px-4 py-2 rounded-lg border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 dark:text-white focus:ring-2 focus:ring-primary outline-none" />
          </div>
          <div>
            <label className="block text-sm font-medium mb-1 dark:text-slate-200">Assign to Classroom (Optional)</label>
            <select value={projClassroomId} onChange={e => setProjClassroomId(e.target.value)}
              className="w-full px-4 py-2 rounded-lg border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 dark:text-white focus:ring-2 focus:ring-primary outline-none">
              <option value="">Standalone Project (No Classroom)</option>
              {(classrooms || []).map(c => (
                <option key={c.id} value={c.id}>{c.name}</option>
              ))}
            </select>
          </div>
          <div>
            <label className="block text-sm font-medium mb-1 dark:text-slate-200">Description</label>
            <textarea rows={3} value={projDesc} onChange={e => setProjDesc(e.target.value)} required
              className="w-full px-4 py-2 rounded-lg border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 dark:text-white focus:ring-2 focus:ring-primary outline-none resize-none"></textarea>
          </div>
          <div className="grid grid-cols-2 gap-4">
            <div>
              <label className="block text-xs font-semibold mb-1 text-slate-500">Start Date</label>
              <input type="date" value={projStart} onChange={e => setProjStart(e.target.value)} required
                className="w-full px-3 py-1.5 text-sm rounded border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 dark:text-white outline-none" />
            </div>
            <div>
              <label className="block text-xs font-semibold mb-1 text-slate-500">End Date</label>
              <input type="date" value={projEnd} onChange={e => setProjEnd(e.target.value)} required
                className="w-full px-3 py-1.5 text-sm rounded border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 dark:text-white outline-none" />
            </div>
          </div>
          <div>
            <label className="block text-sm font-medium mb-1 dark:text-slate-200">Status</label>
            <select value={projStatus} onChange={e => setProjStatus(e.target.value as ProjectStatus)}
              className="w-full px-4 py-2 rounded-lg border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 dark:text-white focus:ring-2 focus:ring-primary outline-none">
              <option value="Draft">Draft</option>
              <option value="Planning">Planning</option>
              <option value="In Progress">In Progress</option>
              <option value="On Hold">On Hold</option>
              <option value="Completed">Completed</option>
              <option value="Cancelled">Cancelled</option>
              <option value="Archived">Archived</option>
            </select>
          </div>
          <button type="submit" disabled={createProjMutation.isPending || updateProjMutation.isPending}
            className="w-full bg-primary hover:bg-blue-700 disabled:bg-blue-400 text-white font-medium py-2 rounded-lg transition-colors">
            {project ? 'Save Changes' : 'Create Project'}
          </button>
        </form>
      </div>
    </div>
  );
}
