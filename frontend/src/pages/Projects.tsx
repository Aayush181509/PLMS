import { useState } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { api } from '../lib/api';
import { useAuthStore } from '../store/authStore';
import { ProjectWorkspace } from '../components/projects/ProjectWorkspace';
import { ProjectList } from '../components/projects/ProjectList';
import { ProjectModal } from '../components/projects/ProjectModal';
import type { Project } from '../types';

export function Projects() {
  const user = useAuthStore(s => s.user);
  const orgId = user?.orgId || '';
  const isOrg = user?.role === 'organization';
  const isAdmin = user?.role === 'admin';
  const isStudent = user?.role === 'student';
  const queryClient = useQueryClient();

  const [selectedProjectId, setSelectedProjectId] = useState<string | null>(null);
  const [showProjectModal, setShowProjectModal] = useState(false);
  const [editingProject, setEditingProject] = useState<Project | null>(null);

  const { data: rawProjects, isLoading } = useQuery({
    queryKey: ['projects', orgId || 'all'],
    queryFn: async () => {
      return isAdmin || isStudent ? await api.getProjects() : await api.getProjectsByOrg(orgId);
    },
    enabled: !!orgId || isAdmin || isStudent
  });

  const { data: classrooms } = useQuery({
    queryKey: ['classrooms', orgId || 'all'],
    queryFn: async () => {
      return isAdmin ? await api.getClassrooms() : await api.getClassroomsByOrg(orgId);
    },
    enabled: !!orgId || isAdmin
  });

  const projects = rawProjects || [];

  const updateProjMutation = useMutation({
    mutationFn: (args: { id: string, data: Partial<Project> }) => api.updateProject(args.id, args.data),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['projects', orgId] });
    }
  });

  const deleteProjMutation = useMutation({
    mutationFn: (id: string) => api.deleteProject(id),
    onSuccess: (_data, id) => {
      queryClient.invalidateQueries({ queryKey: ['projects', orgId] });
      if (selectedProjectId === id) setSelectedProjectId(null);
    }
  });

  if (isLoading) {
    return (
      <div className="flex items-center justify-center h-64">
        <div className="animate-spin w-8 h-8 border-4 border-primary border-t-transparent rounded-full"></div>
      </div>
    );
  }

  const currentProject = projects.find(p => p.id === selectedProjectId);

  return (
    <div className="space-y-6 max-w-7xl mx-auto animate-fade-in px-4 sm:px-6 lg:px-8">
      {!selectedProjectId ? (
        <ProjectList 
          projects={projects}
          isOrg={isOrg}
          userRole={user?.role}
          onSelectProject={setSelectedProjectId}
          onEditProject={(p) => { setEditingProject(p); setShowProjectModal(true); }}
          onArchiveProject={(id) => { if (confirm("Archive project?")) updateProjMutation.mutate({ id, data: { status: 'Archived' } }); }}
          onDeleteProject={(id) => { if (confirm("Delete permanently?")) deleteProjMutation.mutate(id); }}
        />
      ) : currentProject ? (
        <ProjectWorkspace
          project={currentProject}
          orgId={orgId}
          isOrg={isOrg}
          isAdmin={isAdmin}
          onBack={() => setSelectedProjectId(null)}
        />
      ) : null}

      <ProjectModal
        isOpen={showProjectModal}
        onClose={() => setShowProjectModal(false)}
        project={editingProject}
        orgId={orgId}
        classrooms={classrooms || []}
      />
    </div>
  );
}
