import { useState } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { api } from '../lib/api';
import { useAuthStore } from '../store/authStore';
import { Copy, Plus, ListTodo, X, Trash2, Edit3 } from 'lucide-react';
import type { Template, TemplateMilestone } from '../types';

export function Templates() {
  const user = useAuthStore(s => s.user);
  const isAdmin = user?.role === 'admin';
  const queryClient = useQueryClient();

  const [showModal, setShowModal] = useState(false);
  const [editingTemplate, setEditingTemplate] = useState<Template | null>(null);

  // Form State
  const [tTitle, setTTitle] = useState('');
  const [tDesc, setTDesc] = useState('');
  const [tMilestones, setTMilestones] = useState<TemplateMilestone[]>([]);

  const { data: templates, isLoading } = useQuery({
    queryKey: ['templates'],
    queryFn: () => api.getTemplates()
  });

  const createTemplateMutation = useMutation({
    mutationFn: (t: Omit<Template, 'id'>) => api.createTemplate(t),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['templates'] });
      setShowModal(false);
    }
  });

  const updateTemplateMutation = useMutation({
    mutationFn: (args: { id: string, data: Partial<Template> }) => api.updateTemplate(args.id, args.data),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['templates'] });
      setShowModal(false);
    }
  });

  const deleteTemplateMutation = useMutation({
    mutationFn: (id: string) => api.deleteTemplate(id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['templates'] });
    }
  });

  const handleOpenModal = (t?: Template) => {
    if (t) {
      setEditingTemplate(t);
      setTTitle(t.title);
      setTDesc(t.description);
      setTMilestones(t.milestones || t.phases.map(p => ({ title: p, description: '', durationDays: 14 })));
    } else {
      setEditingTemplate(null);
      setTTitle('');
      setTDesc('');
      setTMilestones([{ title: 'Phase 1: Planning', description: 'Initial planning phase', durationDays: 7 }]);
    }
    setShowModal(true);
  };

  const addMilestone = () => {
    setTMilestones([...tMilestones, { title: '', description: '', durationDays: 7 }]);
  };

  const updateMilestone = (index: number, field: keyof TemplateMilestone, value: any) => {
    const updated = [...tMilestones];
    updated[index] = { ...updated[index], [field]: value };
    setTMilestones(updated);
  };

  const removeMilestone = (index: number) => {
    setTMilestones(tMilestones.filter((_, i) => i !== index));
  };

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (editingTemplate) {
      updateTemplateMutation.mutate({
        id: editingTemplate.id,
        data: {
          title: tTitle,
          description: tDesc,
          phases: tMilestones.map(m => m.title),
          milestones: tMilestones
        }
      });
    } else {
      createTemplateMutation.mutate({
        title: tTitle,
        description: tDesc,
        phases: tMilestones.map(m => m.title),
        milestones: tMilestones
      });
    }
  };

  if (isLoading) {
    return <div className="animate-spin w-8 h-8 border-4 border-primary border-t-transparent rounded-full mx-auto mt-20"></div>;
  }

  return (
    <div className="space-y-6 animate-fade-in max-w-6xl mx-auto">
      <div className="flex justify-between items-center mb-6">
        <div>
          <h2 className="text-2xl font-bold dark:text-white">Project Templates</h2>
          <p className="text-sm text-slate-500">Standardized workflows and milestones for new projects.</p>
        </div>
        {isAdmin && (
          <button onClick={() => handleOpenModal()} className="bg-primary hover:bg-blue-700 text-white px-4 py-2 rounded-lg text-sm font-medium transition-colors flex items-center gap-2 shadow-sm">
            <Plus className="w-4 h-4" /> Create Template
          </button>
        )}
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-6">
        {!templates || templates.length === 0 ? (
          <div className="col-span-full text-center text-slate-500 py-12 bg-white dark:bg-panel rounded-xl border border-slate-200 dark:border-slate-800">
            No templates found. Admins can create new templates here.
          </div>
        ) : (
          templates.map(template => (
            <div key={template.id} className="bg-white dark:bg-panel p-6 rounded-2xl border border-slate-200 dark:border-slate-800 shadow-sm flex flex-col group transition-all hover:shadow-md hover:border-slate-300 dark:hover:border-slate-700">
              <div className="flex justify-between items-start mb-4">
                <div className="p-3 bg-indigo-50 dark:bg-indigo-900/20 text-indigo-600 dark:text-indigo-400 rounded-xl">
                  <Copy className="w-6 h-6" />
                </div>
                {isAdmin && (
                  <div className="flex gap-1 md:opacity-0 md:group-hover:opacity-100 transition-opacity">
                    <button onClick={() => handleOpenModal(template)} aria-label="Edit template" className="p-2 text-slate-400 hover:text-primary rounded-lg hover:bg-slate-100 dark:hover:bg-slate-800"><Edit3 className="w-4 h-4" /></button>
                    <button onClick={() => { if(confirm("Delete Template?")) deleteTemplateMutation.mutate(template.id); }} aria-label="Delete template" className="p-2 text-slate-400 hover:text-red-500 rounded-lg hover:bg-red-50 dark:hover:bg-red-900/20"><Trash2 className="w-4 h-4" /></button>
                  </div>
                )}
              </div>
              <h3 className="text-xl font-bold text-slate-900 dark:text-white mb-2">{template.title}</h3>
              <p className="text-sm text-slate-600 dark:text-slate-400 mb-6 flex-1 line-clamp-3">{template.description}</p>
              
              <div>
                <h4 className="text-xs font-bold text-slate-400 uppercase tracking-wider mb-3 flex items-center gap-1.5">
                  <ListTodo className="w-3 h-3" /> Standard Milestones ({template.milestones?.length || template.phases.length})
                </h4>
                <div className="space-y-2">
                  {(template.milestones || template.phases.map(p => ({ title: p, durationDays: 0 }))).map((m, i) => (
                    <div key={i} className="flex justify-between items-center px-3 py-2 bg-slate-50 dark:bg-slate-800/50 rounded-lg text-sm">
                      <span className="font-medium text-slate-700 dark:text-slate-300 truncate pr-2">{m.title}</span>
                      {m.durationDays > 0 && <span className="text-xs text-slate-400 whitespace-nowrap">{m.durationDays} Days</span>}
                    </div>
                  ))}
                </div>
              </div>
            </div>
          ))
        )}
      </div>

      {/* Template Modal */}
      {showModal && isAdmin && (
        <div className="fixed inset-0 bg-black/50 z-50 flex items-center justify-center backdrop-blur-sm p-4 overflow-y-auto">
          <div className="bg-white dark:bg-panel p-6 rounded-2xl shadow-2xl w-full max-w-2xl border border-slate-200 dark:border-slate-700 my-8">
            <div className="flex justify-between items-center mb-6">
              <h3 className="text-xl font-bold dark:text-white">{editingTemplate ? 'Edit Template' : 'Create Template'}</h3>
              <button onClick={() => setShowModal(false)} className="text-slate-400 hover:text-slate-600 dark:hover:text-white"><X className="w-5 h-5" /></button>
            </div>
            
            <form onSubmit={handleSubmit} className="space-y-6">
              <div className="space-y-4">
                <div>
                  <label className="block text-sm font-medium mb-1 dark:text-slate-200">Template Title</label>
                  <input type="text" value={tTitle} onChange={e => setTTitle(e.target.value)} required className="w-full px-4 py-2 rounded-lg border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 dark:text-white focus:ring-2 focus:ring-primary outline-none" />
                </div>
                <div>
                  <label className="block text-sm font-medium mb-1 dark:text-slate-200">Description</label>
                  <textarea rows={2} value={tDesc} onChange={e => setTDesc(e.target.value)} required className="w-full px-4 py-3 rounded-lg border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 dark:text-white focus:ring-2 focus:ring-primary outline-none resize-none"></textarea>
                </div>
              </div>

              <div>
                <div className="flex justify-between items-center mb-2">
                  <label className="block text-sm font-medium dark:text-slate-200">Default Milestones / Phases</label>
                  <button type="button" onClick={addMilestone} className="text-xs text-primary font-bold hover:underline flex items-center gap-1"><Plus className="w-3 h-3"/> Add Milestone</button>
                </div>
                
                <div className="space-y-3">
                  {tMilestones.map((m, index) => (
                    <div key={index} className="flex items-start gap-3 p-4 bg-slate-50 dark:bg-slate-900/50 rounded-xl border border-slate-200 dark:border-slate-800">
                      <div className="flex-1 space-y-3">
                        <div className="flex gap-3">
                          <input 
                            type="text" 
                            placeholder="Milestone Title" 
                            value={m.title} 
                            onChange={e => updateMilestone(index, 'title', e.target.value)} 
                            required 
                            className="flex-1 px-3 py-2 rounded-lg border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 dark:text-white text-sm focus:ring-2 focus:ring-primary outline-none" 
                          />
                          <input 
                            type="number" 
                            placeholder="Duration (Days)" 
                            value={m.durationDays} 
                            onChange={e => updateMilestone(index, 'durationDays', parseInt(e.target.value) || 0)} 
                            required 
                            min="1"
                            title="Duration in days"
                            className="w-24 px-3 py-2 rounded-lg border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 dark:text-white text-sm focus:ring-2 focus:ring-primary outline-none" 
                          />
                        </div>
                        <input 
                          type="text" 
                          placeholder="Brief Description / Objectives" 
                          value={m.description} 
                          onChange={e => updateMilestone(index, 'description', e.target.value)} 
                          className="w-full px-3 py-2 rounded-lg border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 dark:text-white text-sm focus:ring-2 focus:ring-primary outline-none" 
                        />
                      </div>
                      <button type="button" onClick={() => removeMilestone(index)} className="mt-2 text-slate-400 hover:text-red-500"><Trash2 className="w-5 h-5" /></button>
                    </div>
                  ))}
                  {tMilestones.length === 0 && <p className="text-xs text-slate-500 italic">No milestones defined.</p>}
                </div>
              </div>
              
              <div className="pt-4 border-t border-slate-200 dark:border-slate-700">
                <button type="submit" disabled={createTemplateMutation.isPending || updateTemplateMutation.isPending} className="w-full bg-primary hover:bg-blue-700 disabled:bg-blue-400 text-white font-medium py-2.5 rounded-lg transition-colors">
                  {editingTemplate ? 'Save Template Changes' : 'Create Project Template'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}
