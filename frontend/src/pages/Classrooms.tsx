import React, { useState, useEffect } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { api } from '../lib/api';
import { useAuthStore } from '../store/authStore';
import { useFacultyUsers } from '../hooks/useFacultyUsers';
import { Building2, Plus, Users, FolderKanban, X, Mail, Edit, Trash2, ExternalLink, AlertTriangle, GitBranch, Loader2, Lock, Unlock, Database } from 'lucide-react';
import { EnrollStudentsModal } from '../components/classrooms/EnrollStudentsModal';
import type { Classroom, UserProfile, Project, RepoAccessLevel } from '../types';

export function Classrooms() {
  const user = useAuthStore(s => s.user);
  const orgId = user?.orgId || '';
  const facultyId = user?.role === 'faculty' ? user.email : '';
  const isAdmin = user?.role === 'admin';
  const isOrg = user?.role === 'organization';
  const queryClient = useQueryClient();

  const { data: classrooms, isLoading } = useQuery({
    queryKey: ['classrooms', orgId, facultyId],
    queryFn: async () => {
      if (isAdmin) return api.getClassrooms();
      if (isOrg) return api.getClassroomsByOrg(orgId); 
      if (user?.role === 'faculty') return api.getClassroomsByFaculty(facultyId);
      if (user?.role === 'student') {
        const allClassrooms = await api.getClassrooms();
        return allClassrooms.filter(c => (c.students || []).some(s => 
          s.user_id === user.uid || 
          (s.email && s.email.toLowerCase() === user.email.toLowerCase())
        ));
      }
      return [];
    },
    enabled: !!user
  });

  const [showModal, setShowModal] = useState(false);
  const [editingClassroom, setEditingClassroom] = useState<Classroom | null>(null);
  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const [selectedClassroomId, setSelectedClassroomId] = useState<string | null>(null);
  const selectedClassroom = classrooms?.find(c => c.id === selectedClassroomId) || null;
  const [assignedFacultyId, setAssignedFacultyId] = useState('');
  const [selectedOrgId, setSelectedOrgId] = useState('');
  const [formError, setFormError] = useState('');

  const { data: orgUsers } = useQuery({
    queryKey: ['users', orgId],
    queryFn: () => isAdmin ? api.getUsers() : api.getUsersByOrg(orgId),
    enabled: isAdmin || (!!orgId && (isOrg || user?.role === 'faculty'))
  });

  const { data: orgList } = useQuery({
    queryKey: ['organizations'],
    queryFn: () => api.getOrganizationList(),
    enabled: isAdmin
  });

  // Classrooms and the org dropdown key off the Organization UUID, but
  // identities (faculty) are keyed by the org slug — resolve the slug so the
  // faculty fetch is scoped to the actual selected organization.
  const selectedOrgSlug = isAdmin
    ? orgList?.find(o => o.id === selectedOrgId)?.slug ?? ''
    : orgId;

  const facultyQuery = useFacultyUsers(selectedOrgSlug, showModal && (isAdmin || isOrg));

  useEffect(() => {
    if (!isAdmin || !showModal || editingClassroom) return;
    const orgs = orgList || [];
    if (orgs.length > 0 && !selectedOrgId) {
      setSelectedOrgId(orgs[0].id);
    }
  }, [orgList, showModal, isAdmin]);

  const createMutation = useMutation({
    mutationFn: (data: Omit<Classroom, 'id'>) => api.createClassroom(data),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['classrooms'] });
      setShowModal(false);
      resetForm();
    },
    onError: (err: any) => {
      const msg = err?.data?.detail || err?.message || 'Failed to create classroom';
      setFormError(msg);
    }
  });

  const updateMutation = useMutation({
    mutationFn: (args: { id: string, data: Partial<Classroom> }) => api.updateClassroom(args.id, args.data),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['classrooms'] });
      setShowModal(false);
      resetForm();
    },
    onError: (err: any) => {
      const msg = err?.data?.detail || err?.message || 'Failed to update classroom';
      setFormError(msg);
    }
  });

  const deleteMutation = useMutation({
    mutationFn: (id: string) => api.deleteClassroom(id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['classrooms'] });
    }
  });

  const resetForm = () => {
    setName('');
    setDescription('');
    setAssignedFacultyId('');
    setSelectedOrgId('');
    setEditingClassroom(null);
    setFormError('');
  };

  const handleEdit = (c: Classroom) => {
    setEditingClassroom(c);
    setName(c.name);
    setDescription(c.description);
    setAssignedFacultyId(c.facultyId || '');
    setSelectedOrgId(c.orgId || '');
    setShowModal(true);
  };

  const handleDelete = (id: string) => {
    if (window.confirm("Are you sure you want to delete this classroom? This action cannot be undone.")) {
      deleteMutation.mutate(id);
    }
  };

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    const effectiveOrgId = isAdmin ? selectedOrgId : orgId;
    if (editingClassroom) {
      updateMutation.mutate({
        id: editingClassroom.id,
        data: {
          name,
          description,
          facultyId: assignedFacultyId,
          orgId: effectiveOrgId
        }
      });
    } else {
      if (!effectiveOrgId) return;
      createMutation.mutate({
        orgId: effectiveOrgId,
        facultyId: (isOrg || isAdmin ? assignedFacultyId : facultyId) || '',
        name,
        description,
        students: [],
        status: 'Active',
        created_at: new Date().toISOString()
      });
    }
  };

  if (isLoading) {
    return <div className="flex justify-center items-center h-full"><div className="w-8 h-8 border-4 border-primary border-t-transparent rounded-full animate-spin"></div></div>;
  }

  return (
    <div className="h-full flex flex-col animate-fade-in space-y-6">
      <div className="flex flex-col sm:flex-row justify-between items-start sm:items-center gap-4 bg-white dark:bg-panel p-6 rounded-2xl border border-slate-200 dark:border-slate-800 shadow-sm">
        <div>
          <h2 className="text-2xl font-bold dark:text-white flex items-center gap-2">
            <Building2 className="w-6 h-6 text-primary" /> Classrooms
          </h2>
          <p className="text-sm text-slate-500 mt-1">Manage student cohorts and assigned projects.</p>
        </div>
        {(isAdmin || isOrg) && (
          <button 
            onClick={() => { resetForm(); setShowModal(true); }}
            className="bg-primary hover:bg-blue-700 text-white px-4 py-2 rounded-lg text-sm font-semibold flex items-center gap-2 transition-colors whitespace-nowrap"
          >
            <Plus className="w-4 h-4" /> Add Classroom
          </button>
        )}
      </div>

      {!selectedClassroom ? (
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-6">
          {classrooms?.length === 0 ? (
            <div className="col-span-full text-center py-12 bg-white dark:bg-panel rounded-2xl border border-slate-200 dark:border-slate-800">
              <Building2 className="w-12 h-12 text-slate-300 mx-auto mb-3" />
              <p className="text-slate-500">No classrooms found.</p>
            </div>
          ) : (
            classrooms?.map(c => (
              <div key={c.id} className="bg-white dark:bg-panel rounded-2xl border border-slate-200 dark:border-slate-800 p-6 hover:shadow-lg transition-shadow cursor-pointer group" onClick={() => setSelectedClassroomId(c.id)}>
                <div className="flex justify-between items-start mb-4">
                  <h3 className="font-bold text-lg dark:text-white group-hover:text-primary transition-colors">{c.name}</h3>
                  {(isAdmin || isOrg || c.facultyId === facultyId) && (
                    <div className="flex gap-2">
                      <button onClick={(e) => { e.stopPropagation(); handleEdit(c); }} className="text-slate-400 hover:text-blue-500 dark:hover:text-blue-400 transition-colors" title="Edit Classroom">
                        <Edit className="w-4 h-4" />
                      </button>
                      <button onClick={(e) => { e.stopPropagation(); handleDelete(c.id); }} className="text-slate-400 hover:text-red-500 dark:hover:text-red-400 transition-colors" title="Delete Classroom">
                        <Trash2 className="w-4 h-4" />
                      </button>
                    </div>
                  )}
                </div>
                <p className="text-sm text-slate-500 line-clamp-2 mb-6">{c.description}</p>
                <div className="flex gap-4 text-sm font-medium text-slate-600 dark:text-slate-400">
                  <div className="flex items-center gap-1.5 bg-slate-50 dark:bg-slate-800/50 px-3 py-1.5 rounded-lg border border-slate-100 dark:border-slate-700">
                    <Users className="w-4 h-4" /> {c.students?.length || 0}
                  </div>
                  <div className="flex items-center gap-1.5 bg-slate-50 dark:bg-slate-800/50 px-3 py-1.5 rounded-lg border border-slate-100 dark:border-slate-700">
                    <FolderKanban className="w-4 h-4" /> Projects
                  </div>
                </div>
              </div>
            ))
          )}
        </div>
      ) : (
        <ClassroomDetails 
          classroom={selectedClassroom} 
          onBack={() => setSelectedClassroomId(null)} 
          orgUsers={orgUsers || []}
          canManage={isOrg || isAdmin || user?.role === 'faculty'}
        />
      )}

      {showModal && (
        <div className="fixed inset-0 bg-black/50 z-50 flex items-center justify-center backdrop-blur-sm">
          <div className="bg-white dark:bg-panel p-6 rounded-2xl shadow-2xl w-full max-w-md border border-slate-200 dark:border-slate-700 animate-fade-in">
            <div className="flex justify-between items-center mb-6">
              <h3 className="text-lg font-bold dark:text-white">{editingClassroom ? 'Edit Classroom' : 'Create Classroom'}</h3>
              <button onClick={() => setShowModal(false)} className="text-slate-400 hover:text-slate-600 dark:hover:text-white"><X className="w-5 h-5" /></button>
            </div>
            <form onSubmit={handleSubmit} className="space-y-4">
              {formError && (
                <div className="text-sm text-red-500 bg-red-50 dark:bg-red-900/20 border border-red-200 dark:border-red-800 rounded-lg p-3 flex items-center gap-2">
                  <AlertTriangle className="w-4 h-4 flex-shrink-0" />
                  <span>{formError}</span>
                </div>
              )}
              {isAdmin && (
                <div>
                  <label className="block text-sm font-medium mb-1 dark:text-slate-200">Organization</label>
                  <select
                    value={selectedOrgId}
                    onChange={e => setSelectedOrgId(e.target.value)}
                    required
                    className="w-full px-4 py-2 rounded-lg border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 dark:text-white focus:ring-2 focus:ring-primary outline-none"
                  >
                    {(orgList || []).map(o => (
                      <option key={o.id} value={o.id}>{o.name}</option>
                    ))}
                  </select>
                </div>
              )}
              <div>
                <label className="block text-sm font-medium mb-1 dark:text-slate-200">Classroom Name</label>
                <input type="text" value={name} onChange={e => setName(e.target.value)} required
                  className="w-full px-4 py-2 rounded-lg border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 dark:text-white focus:ring-2 focus:ring-primary outline-none" />
              </div>
              <div>
                <label className="block text-sm font-medium mb-1 dark:text-slate-200">Description</label>
                <textarea rows={3} value={description} onChange={e => setDescription(e.target.value)} required
                  className="w-full px-4 py-2 rounded-lg border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 dark:text-white focus:ring-2 focus:ring-primary outline-none resize-none"></textarea>
              </div>
              {(isOrg || isAdmin) && (
                <div>
                  <label className="block text-sm font-medium mb-1 dark:text-slate-200">Assign Faculty</label>
                  {facultyQuery.isError ? (
                    <div className="text-xs text-red-500 mt-1 flex items-center gap-1">
                      <AlertTriangle className="w-3.5 h-3.5 flex-shrink-0" />
                      Could not load faculty members.
                      <button type="button" onClick={() => facultyQuery.refetch()} className="underline font-medium hover:text-red-700">
                        Retry
                      </button>
                    </div>
                  ) : (
                    <>
                      <select
                        value={assignedFacultyId}
                        onChange={e => setAssignedFacultyId(e.target.value)}
                        className="w-full px-4 py-2 rounded-lg border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 dark:text-white focus:ring-2 focus:ring-primary outline-none"
                      >
                        <option value="">Unassigned</option>
                        {facultyQuery.faculty.map(f => (
                          <option key={f.uid} value={f.uid}>{f.name} ({f.email})</option>
                        ))}
                      </select>
                      {facultyQuery.isLoading && facultyQuery.faculty.length === 0 && (
                        <p className="text-xs text-slate-400 mt-1">Loading faculty...</p>
                      )}
                      {!facultyQuery.isLoading && !!selectedOrgSlug && facultyQuery.faculty.length === 0 && (
                        <p className="text-xs text-amber-600 dark:text-amber-400 mt-1 flex items-center gap-1">
                          <AlertTriangle className="w-3.5 h-3.5 flex-shrink-0" />
                          No faculty members found for this organization. Add a faculty user first.
                        </p>
                      )}
                      {!facultyQuery.isLoading && !facultyQuery.isError && editingClassroom && assignedFacultyId && !facultyQuery.faculty.some(f => f.uid === assignedFacultyId) && (
                        <p className="text-xs text-amber-600 dark:text-amber-400 mt-1 flex items-center gap-1">
                          <AlertTriangle className="w-3.5 h-3.5 flex-shrink-0" />
                          The assigned faculty is no longer in this organization. Reassign or set to Unassigned.
                        </p>
                      )}
                    </>
                  )}
                </div>
              )}
              <button type="submit" disabled={createMutation.isPending || updateMutation.isPending || (!editingClassroom && !(isAdmin ? selectedOrgId : orgId))}
                className="w-full bg-primary hover:bg-blue-700 disabled:bg-blue-400 text-white font-medium py-2 rounded-lg transition-colors">
                {editingClassroom ? 'Save Changes' : 'Create Classroom'}
              </button>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}

function ClassroomProjects({ classroom, orgUsers, canManage }: { classroom: Classroom, orgUsers: UserProfile[], canManage: boolean }) {
  const user = useAuthStore(s => s.user);
  const queryClient = useQueryClient();
  const [showForm, setShowForm] = useState(false);
  const [editingProject, setEditingProject] = useState<Project | null>(null);
  const [projName, setProjName] = useState('');
  const [projDesc, setProjDesc] = useState('');
  const [projStart, setProjStart] = useState(() => new Date().toISOString().split('T')[0]);
  const [projEnd, setProjEnd] = useState('');
  const [dateError, setDateError] = useState('');

  const { data: projects = [], isLoading } = useQuery({
    queryKey: ['classroom-projects', classroom.id],
    queryFn: () => api.getProjectsByClassroom(classroom.id)
  });

  const createProjMutation = useMutation({
    mutationFn: (newProj: Partial<Project>) => api.createProject(newProj as any),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['classroom-projects', classroom.id] });
      closeForm();
    }
  });

  const updateProjMutation = useMutation({
    mutationFn: (payload: { id: string; data: Partial<Project> }) =>
      api.updateProject(payload.id, payload.data),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['classroom-projects', classroom.id] });
      closeForm();
    }
  });

  function openCreateForm() {
    setEditingProject(null);
    setProjName('');
    setProjDesc('');
    setProjStart(new Date().toISOString().split('T')[0]);
    setProjEnd('');
    setDateError('');
    setShowForm(true);
  }

  function openEditForm(p: Project) {
    setEditingProject(p);
    setProjName(p.title || p.project_name);
    setProjDesc(p.description);
    setProjStart(p.start_date);
    setProjEnd(p.end_date);
    setDateError('');
    setShowForm(true);
  }

  function closeForm() {
    setShowForm(false);
    setEditingProject(null);
  }

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    setDateError('');

    if (projStart && projEnd && projEnd < projStart) {
      setDateError('End date must be on or after start date.');
      return;
    }

    if (editingProject) {
      updateProjMutation.mutate({
        id: editingProject.id,
        data: {
          title: projName,
          project_name: projName,
          description: projDesc,
          start_date: projStart,
          end_date: projEnd,
        }
      });
    } else {
      createProjMutation.mutate({
        title: projName,
        project_name: projName,
        description: projDesc,
        classroomId: classroom.id,
        orgId: classroom.orgId,
        owner_manager: user?.uid || '',
        status: 'Draft',
        progress: 0,
        team_members: [],
        mentors: [],
        start_date: projStart,
        end_date: projEnd,
        dueDate: projEnd,
        created_at: new Date().toISOString(),
        updated_at: new Date().toISOString(),
      });
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex justify-between items-center bg-white dark:bg-panel p-4 rounded-xl border border-slate-200 dark:border-slate-800 shadow-sm">
        <h3 className="font-bold dark:text-white">Projects in this Classroom</h3>
        {canManage && (
          <button onClick={openCreateForm} className="bg-primary hover:bg-blue-700 text-white px-3 py-1.5 rounded-lg text-sm font-medium transition-colors flex items-center gap-2">
            <Plus className="w-4 h-4" /> Quick Launch Project
          </button>
        )}
      </div>

      {showForm && (
         <div className="bg-slate-50 dark:bg-slate-800/50 p-5 rounded-xl border border-slate-200 dark:border-slate-700 mb-6 shadow-inner animate-fade-in">
            <form onSubmit={handleSubmit} className="space-y-4">
              <h4 className="font-bold text-sm text-slate-700 dark:text-slate-300">
                {editingProject ? 'Edit Project' : 'Launch New Project'}
              </h4>
              <input type="text" placeholder="Project Name" value={projName} onChange={e => setProjName(e.target.value)} required className="w-full px-3 py-2 text-sm rounded-lg border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 dark:text-white outline-none focus:ring-2 focus:ring-primary" />
              <textarea placeholder="Description" rows={2} value={projDesc} onChange={e => setProjDesc(e.target.value)} required className="w-full px-3 py-2 text-sm rounded-lg border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 dark:text-white outline-none focus:ring-2 focus:ring-primary resize-none"></textarea>
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-xs font-semibold mb-1 text-slate-500">Start Date</label>
                  <input type="date" value={projStart} onChange={e => { setProjStart(e.target.value); setDateError(''); }} required className="w-full px-3 py-1.5 text-sm rounded-lg border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 dark:text-white outline-none focus:ring-2 focus:ring-primary" />
                </div>
                <div>
                  <label className="block text-xs font-semibold mb-1 text-slate-500">Target End Date</label>
                  <input type="date" value={projEnd} onChange={e => { setProjEnd(e.target.value); setDateError(''); }} required className="w-full px-3 py-1.5 text-sm rounded-lg border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 dark:text-white outline-none focus:ring-2 focus:ring-primary" />
                </div>
              </div>
              {dateError && <p className="text-xs text-red-500">{dateError}</p>}
              <div className="flex justify-end gap-3 pt-2">
                <button type="button" onClick={closeForm} className="px-3 py-1.5 text-sm font-medium text-slate-500 hover:text-slate-700 dark:hover:text-white">Cancel</button>
                <button type="submit" disabled={createProjMutation.isPending || updateProjMutation.isPending} className="bg-primary hover:bg-blue-700 text-white px-4 py-1.5 rounded-lg text-sm font-medium disabled:opacity-50">
                  {editingProject ? 'Save Changes' : 'Create Project'}
                </button>
              </div>
            </form>
         </div>
      )}

      <div className="space-y-4">
        {isLoading ? (
          <div className="p-8 text-center text-slate-500">Loading projects...</div>
        ) : projects.length === 0 ? (
          <div className="p-8 text-center text-slate-500 border border-dashed border-slate-300 dark:border-slate-700 rounded-xl">No projects created in this classroom yet.</div>
        ) : (
          projects.map(p => (
            <ClassroomProjectCard key={p.id} project={p} classroom={classroom} orgUsers={orgUsers} canManage={canManage} onEdit={openEditForm} />
          ))
        )}
      </div>
    </div>
  );
}

function ClassroomProjectCard({ project, classroom, orgUsers, canManage, onEdit }: { project: Project, classroom: Classroom, orgUsers: UserProfile[], canManage: boolean; onEdit?: (p: Project) => void }) {
  const queryClient = useQueryClient();
  const user = useAuthStore(s => s.user);
  const isFaculty = user?.role === 'faculty' || user?.role === 'admin';
  const updateMutation = useMutation({
    mutationFn: (payload: Partial<Project>) => api.updateProject(project.id, payload),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['classroom-projects', classroom.id] })
  });

  const [assignStudent, setAssignStudent] = useState('');
  const [assignMentor, setAssignMentor] = useState('');
  const [mentorError, setMentorError] = useState('');
  const [activeTab, setActiveTab] = useState<'overview' | 'repository'>('overview');
  const [repoCommits, setRepoCommits] = useState<any[]>([]);
  const [repoCommitsLoading, setRepoCommitsLoading] = useState(false);
  const [repoAccessLoading, setRepoAccessLoading] = useState<string | null>(null);
  const [repoFreezeLoading, setRepoFreezeLoading] = useState(false);
  const [repoRetryLoading, setRepoRetryLoading] = useState(false);

  const enrolledStudents = classroom.students || [];
  const orgMentors = orgUsers.filter(u => u.role === 'mentor' || u.role === 'faculty');

  const handleAddStudent = () => {
    if (!assignStudent) return;
    const student = enrolledStudents.find(s => s.email === assignStudent);
    if (!student) return;
    const currentMembers = project.team_members || [];
    if (currentMembers.some(m => m.email === student.email)) return;
    
    updateMutation.mutate({
      team_members: [...currentMembers, {
        user_id: student.user_id || 'u_' + Date.now(),
        full_name: student.name,
        email: student.email,
        role: 'Developer',
        department: '',
        joined_date: new Date().toISOString().split('T')[0],
        repo_access: 'write'
      }]
    });
    setAssignStudent('');
  };

  const handleAddMentor = () => {
    setMentorError('');
    if (!assignMentor) {
      setMentorError('Please select a mentor from the dropdown.');
      return;
    }
    const mentor = orgMentors.find(m => m.email === assignMentor);
    if (!mentor) {
      setMentorError('Selected mentor not found in organization users.');
      return;
    }
    const currentMentors = project.mentors || [];
    if (currentMentors.some(m => m.email === mentor.email)) {
      setMentorError('This mentor is already assigned.');
      return;
    }

    updateMutation.mutate({
      mentors: [...currentMentors, {
        mentor_id: mentor.uid,
        name: mentor.name,
        email: mentor.email,
        expertise: 'General'
      }]
    });
    setAssignMentor('');
  };

  const handleRemoveStudent = (email: string) => {
    updateMutation.mutate({ team_members: (project.team_members || []).filter(m => m.email !== email) });
  };
  const handleRemoveMentor = (email: string) => {
    updateMutation.mutate({ mentors: (project.mentors || []).filter(m => m.email !== email) });
  };

  const fetchCommits = async () => {
    setRepoCommitsLoading(true);
    try {
      const commits = await api.getRepoCommits(project.id);
      setRepoCommits(commits);
    } catch (e) {
      console.error('Failed to fetch commits:', e);
    } finally {
      setRepoCommitsLoading(false);
    }
  };

  const handleSetRepoAccess = async (memberId: string, access: RepoAccessLevel) => {
    setRepoAccessLoading(memberId);
    try {
      await api.setRepoAccess(project.id, memberId, access);
      queryClient.invalidateQueries({ queryKey: ['classroom-projects', classroom.id] });
    } catch (e) {
      console.error('Failed to set repo access:', e);
    } finally {
      setRepoAccessLoading(null);
    }
  };

  const handleFreezeRepo = async () => {
    setRepoFreezeLoading(true);
    try {
      await api.freezeRepo(project.id);
      queryClient.invalidateQueries({ queryKey: ['classroom-projects', classroom.id] });
    } catch (e) {
      console.error('Failed to freeze repo:', e);
    } finally {
      setRepoFreezeLoading(false);
    }
  };

  const handleRetryRepo = async () => {
    setRepoRetryLoading(true);
    try {
      await api.retryRepo(project.id);
      queryClient.invalidateQueries({ queryKey: ['classroom-projects', classroom.id] });
    } catch (e) {
      console.error('Failed to retry repo:', e);
    } finally {
      setRepoRetryLoading(false);
    }
  };

  useEffect(() => {
    if (activeTab === 'repository') {
      fetchCommits();
    }
  }, [activeTab, project.id]);

  const getRepoStatusBadge = () => {
    const status = project.repo_status || 'none';
    switch (status) {
      case 'pending':
        return (
          <span className="px-2 py-1 text-xs font-semibold rounded-lg bg-amber-50 text-amber-600 dark:bg-amber-900/30 dark:text-amber-400 border border-amber-100 dark:border-amber-800 flex items-center gap-1">
            <Loader2 className="w-3 h-3 animate-spin" /> Creating
          </span>
        );
      case 'ready':
        return (
          <span className="px-2 py-1 text-xs font-semibold rounded-lg bg-emerald-50 text-emerald-600 dark:bg-emerald-900/30 dark:text-emerald-400 border border-emerald-100 dark:border-emerald-800 flex items-center gap-1">
            <Database className="w-3 h-3" /> Ready
          </span>
        );
      case 'failed':
        return (
          <span className="px-2 py-1 text-xs font-semibold rounded-lg bg-red-50 text-red-600 dark:bg-red-900/30 dark:text-red-400 border border-red-100 dark:border-red-800 flex items-center gap-1">
            <AlertTriangle className="w-3 h-3" /> Failed
            {isFaculty && canManage && (
              <button onClick={handleRetryRepo} disabled={repoRetryLoading} className="ml-2 px-2 py-0.5 text-xs bg-red-100 hover:bg-red-200 dark:bg-red-900/30 dark:hover:bg-red-800 rounded transition-colors">
                {repoRetryLoading ? <Loader2 className="w-3 h-3 animate-spin" /> : 'Retry'}
              </button>
            )}
          </span>
        );
      default:
        return (
          <span className="px-2 py-1 text-xs font-semibold rounded-lg bg-slate-100 text-slate-500 dark:bg-slate-700 dark:text-slate-400 border border-slate-200 dark:border-slate-600">None</span>
        );
    }
  };

  const getRepoAccessLabel = (access: RepoAccessLevel) => {
    switch (access) {
      case 'write': return 'Write';
      case 'read': return 'Read';
      case 'none': return 'None';
      default: return access;
    }
  };

  return (
    <div className="bg-white dark:bg-panel border border-slate-200 dark:border-slate-800 rounded-xl p-5 shadow-sm hover:shadow-md transition-shadow">
      <div className="flex justify-between items-start mb-4">
        <div className="flex-1 min-w-0">
          <div className="flex items-center gap-2">
            <h4 className="font-bold text-lg dark:text-white truncate">{project.project_name || project.title}</h4>
            {canManage && onEdit && (
              <button onClick={() => onEdit(project)} className="text-slate-400 hover:text-primary transition-colors flex-shrink-0" title="Edit project">
                <Edit className="w-4 h-4" />
              </button>
            )}
          </div>
          <p className="text-sm text-slate-500 mt-1">{project.description}</p>
          <div className="flex items-center gap-2 mt-2">
            {project.repo_url && (
              <a href={project.repo_url} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-1 text-xs text-blue-500 hover:text-blue-700">
                <ExternalLink className="w-3 h-3" /> {project.repo_url.replace(/^https?:\/\//, '')}
              </a>
            )}
            {getRepoStatusBadge()}
          </div>
        </div>
        <span className={`px-2 py-1 text-xs font-semibold rounded-lg capitalize flex-shrink-0 ${
          project.status === 'Completed' ? 'bg-emerald-50 text-emerald-600 dark:bg-emerald-900/30 dark:text-emerald-400 border border-emerald-100 dark:border-emerald-800' :
          project.status === 'In Progress' ? 'bg-blue-50 text-blue-600 dark:bg-blue-900/30 dark:text-blue-400 border border-blue-100 dark:border-blue-800' :
          project.status === 'On Hold' ? 'bg-amber-50 text-amber-600 dark:bg-amber-900/30 dark:text-amber-400 border border-amber-100 dark:border-amber-800' :
          project.status === 'Cancelled' ? 'bg-red-50 text-red-600 dark:bg-red-900/30 dark:text-red-400 border border-red-100 dark:border-red-800' :
          project.status === 'Archived' ? 'bg-slate-100 text-slate-500 dark:bg-slate-700 dark:text-slate-400 border border-slate-200 dark:border-slate-600' :
          'bg-blue-50 text-blue-600 dark:bg-blue-900/30 dark:text-blue-400 border border-blue-100 dark:border-blue-800'
        }`}>{project.status}</span>
      </div>

      <div className="mt-4 border-b border-slate-200 dark:border-slate-700">
        <nav className="flex gap-4" aria-label="Project tabs">
          <button
            onClick={() => setActiveTab('overview')}
            className={`pb-2 text-sm font-medium border-b-2 transition-all ${activeTab === 'overview' ? 'border-primary text-primary' : 'border-transparent text-slate-500 hover:text-slate-800 dark:hover:text-slate-200'}`}
          >
            <Users className="w-4 h-4 inline mr-1" /> Overview
          </button>
          <button
            onClick={() => setActiveTab('repository')}
            className={`pb-2 text-sm font-medium border-b-2 transition-all ${activeTab === 'repository' ? 'border-primary text-primary' : 'border-transparent text-slate-500 hover:text-slate-800 dark:hover:text-slate-200'}`}
          >
            <GitBranch className="w-4 h-4 inline mr-1" /> Repository
          </button>
        </nav>
      </div>

      {activeTab === 'overview' && (
        <div className="mt-4 grid grid-cols-1 md:grid-cols-2 gap-6 pt-4 border-t border-slate-100 dark:border-slate-800">
          <div>
            <h5 className="text-xs font-bold text-slate-500 uppercase tracking-wider mb-3 flex items-center gap-1"><Users className="w-3 h-3"/> Assigned Students</h5>
            <div className="space-y-2 mb-3">
              {(project.team_members || []).map(m => (
                <div key={m.email} className="flex justify-between items-center text-sm bg-slate-50 dark:bg-slate-800/40 px-3 py-2 rounded-lg border border-slate-100 dark:border-slate-700">
                  <span className="dark:text-slate-300 font-medium">{m.full_name || m.name}</span>
                  {canManage && <button onClick={() => handleRemoveStudent(m.email)} className="text-red-500 hover:text-red-700 text-xs font-medium">Remove</button>}
                </div>
              ))}
              {(!project.team_members || project.team_members.length === 0) && <p className="text-xs text-slate-400">No students assigned.</p>}
            </div>
            {canManage && (
              <div className="flex gap-2">
                <select value={assignStudent} onChange={e => setAssignStudent(e.target.value)} className="flex-1 px-2 py-1.5 text-xs rounded border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 dark:text-white outline-none focus:ring-1 focus:ring-primary">
                  <option value="">Add enrolled student...</option>
                  {enrolledStudents.filter(s => !(project.team_members || []).some(m => m.email === s.email)).map(s => (
                    <option key={s.email} value={s.email}>{s.name}</option>
                  ))}
                </select>
                <button onClick={handleAddStudent} disabled={!assignStudent || updateMutation.isPending} className="bg-slate-800 hover:bg-slate-700 dark:bg-slate-600 dark:hover:bg-slate-500 text-white px-3 rounded text-xs disabled:opacity-50 transition-colors">Add</button>
              </div>
            )}
          </div>

          <div>
            <h5 className="text-xs font-bold text-slate-500 uppercase tracking-wider mb-3 flex items-center gap-1"><FolderKanban className="w-3 h-3"/> Supervisors / Mentors</h5>
            <div className="space-y-2 mb-3">
              {(project.mentors || []).map(m => (
                <div key={m.email} className="flex justify-between items-center text-sm bg-slate-50 dark:bg-slate-800/40 px-3 py-2 rounded-lg border border-slate-100 dark:border-slate-700">
                  <span className="dark:text-slate-300 font-medium">{m.name}</span>
                  {canManage && <button onClick={() => handleRemoveMentor(m.email)} className="text-red-500 hover:text-red-700 text-xs font-medium">Remove</button>}
                </div>
              ))}
              {(!project.mentors || project.mentors.length === 0) && <p className="text-xs text-slate-400">No mentors assigned.</p>}
            </div>
            {canManage && (
              <div className="flex gap-2">
                <select value={assignMentor} onChange={e => { setAssignMentor(e.target.value); setMentorError(''); }} className="flex-1 px-2 py-1.5 text-xs rounded border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 dark:text-white outline-none focus:ring-1 focus:ring-primary">
                  <option value="">Assign supervisor...</option>
                  {orgMentors.filter(m => !(project.mentors || []).some(pm => pm.email === m.email)).map(m => (
                    <option key={m.email} value={m.email}>{m.name}</option>
                  ))}
                </select>
                <button onClick={handleAddMentor} disabled={!assignMentor || updateMutation.isPending} className="bg-slate-800 hover:bg-slate-700 dark:bg-slate-600 dark:hover:bg-slate-500 text-white px-3 rounded text-xs disabled:opacity-50 transition-colors">Add</button>
              </div>
            )}
            {mentorError && <p className="text-xs text-red-500 mt-1">{mentorError}</p>}
          </div>
        </div>
      )}

      {activeTab === 'repository' && (
        <div className="mt-4 space-y-6">
          {/* Commits Section */}
          <div>
            <h5 className="text-xs font-bold text-slate-500 uppercase tracking-wider mb-3 flex items-center gap-1"><GitBranch className="w-3 h-3"/> Recent Commits</h5>
            {repoCommitsLoading ? (
              <div className="flex justify-center py-4"><Loader2 className="w-6 h-6 animate-spin text-primary" /></div>
            ) : repoCommits.length === 0 ? (
              <div className="p-4 text-center text-slate-500 border border-dashed border-slate-300 dark:border-slate-700 rounded-lg">No commits found.</div>
            ) : (
              <div className="space-y-2 max-h-96 overflow-y-auto">
                {repoCommits.map((commit: any) => (
                  <div key={commit.sha} className="p-3 bg-slate-50 dark:bg-slate-800/40 rounded-lg border border-slate-100 dark:border-slate-700">
                    <div className="flex justify-between items-start">
                      <div className="flex-1 min-w-0">
                        <p className="text-sm font-mono text-slate-700 dark:text-slate-300 truncate">{commit.title}</p>
                        <p className="text-xs text-slate-500 mt-1 flex items-center gap-2">
                          <span className="font-mono">{commit.short_sha}</span>
                          <span>{commit.author_name}</span>
                          <span>{new Date(commit.date).toLocaleDateString()}</span>
                        </p>
                      </div>
                      <a href={commit.web_url} target="_blank" rel="noopener noreferrer" className="text-xs text-blue-500 hover:text-blue-700 flex-shrink-0 ml-2">
                        <ExternalLink className="w-3 h-3" />
                      </a>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>

          {/* Access Control Section (Faculty only) */}
          {isFaculty && canManage && (
            <div className="pt-4 border-t border-slate-200 dark:border-slate-700">
              <div className="flex justify-between items-center mb-4">
                <h5 className="text-xs font-bold text-slate-500 uppercase tracking-wider flex items-center gap-1"><Lock className="w-3 h-3"/> Repository Access Control</h5>
                <button
                  onClick={handleFreezeRepo}
                  disabled={repoFreezeLoading}
                  className={`px-3 py-1.5 text-xs font-medium rounded-lg transition-colors flex items-center gap-1 ${
                    project.repo_frozen
                      ? 'bg-amber-100 text-amber-700 dark:bg-amber-900/30 dark:text-amber-400 hover:bg-amber-200'
                      : 'bg-slate-100 text-slate-700 dark:bg-slate-700 dark:text-slate-300 hover:bg-slate-200'
                  }`}
                >
                  {project.repo_frozen ? (
                    <>
                      <Unlock className="w-3.5 h-3.5" /> Unfreeze
                    </>
                  ) : (
                    <>
                      <Lock className="w-3.5 h-3.5" /> Freeze
                    </>
                  )}
                </button>
              </div>
              <div className="overflow-x-auto">
                <table className="w-full text-sm">
                  <thead>
                    <tr className="text-left text-xs text-slate-500 uppercase tracking-wider border-b border-slate-200 dark:border-slate-700">
                      <th className="pb-2 pr-4 font-medium">Member</th>
                      <th className="pb-2 pr-4 font-medium">Role</th>
                      <th className="pb-2 pr-4 font-medium">Current Access</th>
                      <th className="pb-2 font-medium">Change Access</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                    {(project.team_members || []).map((m: any) => (
                      <tr key={m.email}>
                        <td className="py-2 pr-4">
                          <div className="flex items-center gap-2">
                            <div className="w-6 h-6 rounded-full bg-blue-100 dark:bg-blue-900/30 flex items-center justify-center text-primary text-xs font-bold">
                              {(m.full_name || m.name).charAt(0)}
                            </div>
                            <span className="font-medium dark:text-slate-300">{m.full_name || m.name}</span>
                          </div>
                        </td>
                        <td className="py-2 pr-4 text-slate-500">{m.role}</td>
                        <td className="py-2 pr-4">
                          <span className={`px-2 py-0.5 text-xs font-medium rounded ${m.repo_access === 'write' ? 'bg-emerald-100 text-emerald-700 dark:bg-emerald-900/30 dark:text-emerald-400' : m.repo_access === 'read' ? 'bg-blue-100 text-blue-700 dark:bg-blue-900/30 dark:text-blue-400' : 'bg-slate-100 text-slate-700 dark:bg-slate-700 dark:text-slate-300'}`}>
                            {getRepoAccessLabel(m.repo_access || 'write')}
                          </span>
                        </td>
                        <td className="py-2">
                          <select
                            value={m.repo_access || 'write'}
                            onChange={(e) => handleSetRepoAccess(m.user_id, e.target.value as RepoAccessLevel)}
                            disabled={repoAccessLoading === m.user_id}
                            className="px-2 py-1 text-xs rounded border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 dark:text-white outline-none focus:ring-1 focus:ring-primary"
                          >
                            <option value="write">Write</option>
                            <option value="read">Read</option>
                            <option value="none">None</option>
                          </select>
                        </td>
                      </tr>
                    ))}
                    {(project.mentors || []).map((m: any) => (
                      <tr key={m.email}>
                        <td className="py-2 pr-4">
                          <div className="flex items-center gap-2">
                            <div className="w-6 h-6 rounded-full bg-purple-100 dark:bg-purple-900/30 flex items-center justify-center text-purple-600 dark:text-purple-400 text-xs font-bold">
                              {m.name.charAt(0)}
                            </div>
                            <span className="font-medium dark:text-slate-300">{m.name}</span>
                          </div>
                        </td>
                        <td className="py-2 pr-4 text-slate-500">Mentor</td>
                        <td className="py-2 pr-4">
                          <span className="px-2 py-0.5 text-xs font-medium rounded bg-blue-100 text-blue-700 dark:bg-blue-900/30 dark:text-blue-400">Read</span>
                        </td>
                        <td className="py-2 text-slate-400 text-xs">Managed by role</td>
                      </tr>
                    ))}
                    {project.classroomId && orgUsers.find(u => u.uid === project.classroomId) && (
                      <tr>
                        <td className="py-2 pr-4">
                          <div className="flex items-center gap-2">
                            <div className="w-6 h-6 rounded-full bg-amber-100 dark:bg-amber-900/30 flex items-center justify-center text-amber-600 dark:text-amber-400 text-xs font-bold">
                              {orgUsers.find(u => u.uid === project.classroomId)?.name.charAt(0) || 'F'}
                            </div>
                            <span className="font-medium dark:text-slate-300">{orgUsers.find(u => u.uid === project.classroomId)?.name || 'Faculty'} (Faculty)</span>
                          </div>
                        </td>
                        <td className="py-2 pr-4 text-slate-500">Faculty</td>
                        <td className="py-2 pr-4">
                          <span className="px-2 py-0.5 text-xs font-medium rounded bg-amber-100 text-amber-700 dark:bg-amber-900/30 dark:text-amber-400">Maintainer</span>
                        </td>
                        <td className="py-2 text-slate-400 text-xs">Managed by role</td>
                      </tr>
                    )}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}

function ClassroomDetails({ classroom, onBack, orgUsers, canManage }: { classroom: Classroom, onBack: () => void, orgUsers: UserProfile[], canManage: boolean }) {
  const [activeTab, setActiveTab] = useState<'students' | 'projects'>('students');
  const [showEnrollModal, setShowEnrollModal] = useState(false);
  const queryClient = useQueryClient();

  const removeStudentMutation = useMutation({
    mutationFn: async (studentId: string) => {
      return api.unenrollStudent(classroom.id, studentId);
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['classrooms'] });
    },
  });

  return (
    <div className="space-y-6 animate-fade-in">      <div className="flex items-center gap-4">
        <button onClick={onBack} className="text-sm font-medium text-slate-500 hover:text-slate-800 dark:hover:text-white transition-colors">
          ← Back to Classrooms
        </button>
      </div>

      <div className="bg-white dark:bg-panel p-6 rounded-2xl border border-slate-200 dark:border-slate-800 shadow-sm">
        <h2 className="text-2xl font-bold dark:text-white">{classroom.name}</h2>
        <p className="text-slate-500 mt-2">{classroom.description}</p>
        
        <div className="flex gap-6 mt-6 border-b border-slate-200 dark:border-slate-700">
          <button onClick={() => setActiveTab('students')} className={`pb-3 text-sm font-semibold border-b-2 transition-all ${activeTab === 'students' ? 'border-primary text-primary' : 'border-transparent text-slate-500 hover:text-slate-800'}`}>
            Enrolled Students ({classroom.students?.length || 0})
          </button>
          <button onClick={() => setActiveTab('projects')} className={`pb-3 text-sm font-semibold border-b-2 transition-all ${activeTab === 'projects' ? 'border-primary text-primary' : 'border-transparent text-slate-500 hover:text-slate-800'}`}>
            Classroom Projects
          </button>
        </div>
      </div>

      {activeTab === 'students' && (
        <div className="bg-white dark:bg-panel rounded-2xl border border-slate-200 dark:border-slate-800 overflow-hidden shadow-sm">
          <div className="p-4 border-b border-slate-200 dark:border-slate-700 flex justify-between items-center bg-slate-50/50 dark:bg-slate-900/20">
            <h3 className="font-bold dark:text-white">Student Roster</h3>
            {canManage && (
              <button onClick={() => setShowEnrollModal(true)} className="text-primary hover:text-blue-700 text-sm font-medium flex items-center gap-1">
                <Plus className="w-4 h-4" /> Enroll Student
              </button>
            )}
          </div>
          <div className="divide-y divide-slate-100 dark:divide-slate-800/50">
            {(!classroom.students || classroom.students.length === 0) ? (
              <div className="p-8 text-center text-slate-500">No students enrolled yet.</div>
            ) : (
              classroom.students.map((s, i) => (
                <div key={i} className="p-4 flex items-center justify-between hover:bg-slate-50 dark:hover:bg-slate-800/20 transition-colors">
                  <div className="flex items-center gap-3">
                    <div className="w-10 h-10 rounded-full bg-blue-100 dark:bg-blue-900/30 flex items-center justify-center text-primary font-bold">
                      {s.name.charAt(0)}
                    </div>
                    <div>
                      <p className="font-semibold text-sm dark:text-white">{s.name}</p>
                      <p className="text-xs text-slate-500 flex items-center gap-1 mt-0.5"><Mail className="w-3 h-3" /> {s.email}</p>
                    </div>
                  </div>
                  {canManage && (
                    <button
                      onClick={() => {
                        const match = orgUsers.find(u => u.email === s.email);
                        if (match) removeStudentMutation.mutate(match.uid);
                      }}
                      className="text-slate-400 hover:text-red-500 text-xs font-semibold px-2 py-1 rounded transition-colors"
                    >
                      Remove
                    </button>
                  )}
                </div>
              ))
            )}
          </div>
        </div>
      )}

      {activeTab === 'projects' && (
        <ClassroomProjects classroom={classroom} orgUsers={orgUsers} canManage={canManage} />
      )}

      {showEnrollModal && (
        <EnrollStudentsModal
          classroom={classroom}
          onClose={() => setShowEnrollModal(false)}
        />
      )}
    </div>
  );
}
