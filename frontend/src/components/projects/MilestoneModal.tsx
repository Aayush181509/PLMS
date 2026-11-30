import { useState, useEffect } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { api } from '../../lib/api';
import { X } from 'lucide-react';
import type { Milestone } from '../../types';

interface MilestoneModalProps {
  isOpen: boolean;
  onClose: () => void;
  milestone: Milestone | null;
  projectId: string;
  projectEndDate: string;
  userEmail: string;
}

export function MilestoneModal({ isOpen, onClose, milestone, projectId, projectEndDate, userEmail }: MilestoneModalProps) {
  const queryClient = useQueryClient();

  const [msTitle, setMsTitle] = useState('');
  const [msDesc, setMsDesc] = useState('');
  const [msDeadline, setMsDeadline] = useState('');
  const [msStatus, setMsStatus] = useState<'Pending' | 'In Progress' | 'Completed' | 'Delayed' | 'Blocked'>('Pending');

  useEffect(() => {
    if (milestone) {
      setMsTitle(milestone.title);
      setMsDesc(milestone.description);
      setMsDeadline(milestone.deadline);
      setMsStatus(milestone.status);
    } else {
      setMsTitle('');
      setMsDesc('');
      setMsDeadline('');
      setMsStatus('Pending');
    }
  }, [milestone]);

  const createMsMutation = useMutation({
    mutationFn: (ms: Omit<Milestone, 'id' | 'milestone_id'>) => api.createMilestone(ms),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['milestones', projectId] });
      onClose();
    }
  });

  const updateMsMutation = useMutation({
    mutationFn: (args: { id: string, data: Partial<Milestone> }) => api.updateMilestone(args.id, args.data),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['milestones', projectId] });
      onClose();
    }
  });

  if (!isOpen) return null;

  return (
    <div className="fixed inset-0 bg-black/50 z-50 flex items-center justify-center backdrop-blur-sm">
      <div className="bg-white dark:bg-panel p-6 rounded-2xl shadow-2xl w-full max-w-md border border-slate-200 dark:border-slate-700 animate-fade-in">
        <div className="flex justify-between items-center mb-6">
          <h3 className="text-lg font-bold dark:text-white">{milestone ? 'Edit Milestone' : 'Add Milestone'}</h3>
          <button onClick={onClose} className="text-slate-400 hover:text-slate-600 dark:hover:text-white"><X className="w-5 h-5" /></button>
        </div>
        <form onSubmit={e => {
          e.preventDefault();
          if (msDeadline && new Date(msDeadline) > new Date(projectEndDate)) {
            alert(`Error: Milestone deadline cannot exceed Project end date (${projectEndDate}).`);
            return;
          }

          const payload = {
            project_id: projectId,
            title: msTitle,
            description: msDesc,
            deadline: msDeadline,
            status: msStatus,
            completion_percentage: milestone ? milestone.completion_percentage : 0,
            created_by: userEmail,
            created_at: milestone ? milestone.created_at : new Date().toISOString(),
            updated_at: new Date().toISOString()
          };

          if (milestone) {
            updateMsMutation.mutate({ id: milestone.id, data: payload });
          } else {
            createMsMutation.mutate(payload);
          }
        }} className="space-y-4">
          <div>
            <label className="block text-sm font-medium mb-1 dark:text-slate-200">Milestone Title</label>
            <input type="text" value={msTitle} onChange={e => setMsTitle(e.target.value)} required
              className="w-full px-4 py-2 rounded-lg border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 dark:text-white focus:ring-2 focus:ring-primary outline-none" />
          </div>
          <div>
            <label className="block text-sm font-medium mb-1 dark:text-slate-200">Description</label>
            <textarea rows={3} value={msDesc} onChange={e => setMsDesc(e.target.value)} required
              className="w-full px-4 py-2 rounded-lg border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 dark:text-white focus:ring-2 focus:ring-primary outline-none resize-none"></textarea>
          </div>
          <div>
            <label className="block text-xs font-semibold mb-1 text-slate-500">Deadline</label>
            <input type="date" value={msDeadline} onChange={e => setMsDeadline(e.target.value)} required
              className="w-full px-3 py-1.5 text-sm rounded border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 dark:text-white outline-none" />
          </div>
          {milestone && (
            <div>
              <label className="block text-sm font-medium mb-1 dark:text-slate-200">Status</label>
              <select value={msStatus} onChange={e => setMsStatus(e.target.value as any)}
                className="w-full px-4 py-2 rounded-lg border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 dark:text-white focus:ring-2 focus:ring-primary outline-none">
                <option value="Pending">Pending</option>
                <option value="In Progress">In Progress</option>
                <option value="Completed">Completed</option>
                <option value="Delayed">Delayed</option>
                <option value="Blocked">Blocked</option>
              </select>
            </div>
          )}
          <button type="submit" className="w-full bg-primary hover:bg-blue-700 text-white font-medium py-2 rounded-lg transition-colors">
            {milestone ? 'Save Changes' : 'Add Milestone'}
          </button>
        </form>
      </div>
    </div>
  );
}
