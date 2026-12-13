import { request, requestBlob, type BlobResult } from '../api/client';
import type {
  Project,
  Task,
  WeeklyLog,
  Meeting,
  UserProfile,
  Template,
  Milestone,
  MilestoneSummary,
  Comment,
  MentorFeedback,
  TaskStatus,
  Classroom,
  Notification,
  Evaluation,
  ProjectEvaluation,
  ProjectEvaluationPayload,
  MeetingNote,
  InviteBatchPayload,
  InviteBatchResult,
  EnrollableStudent,
  ClassroomEnrollResult,
  TaskMilestoneHistoryEntry,
  RepoAccessLevel
} from '../types';

export function hasPermission(user: UserProfile | null, permission: string): boolean {
  if (!user) return false;
  return user.permissions?.includes(permission) ?? false;
}

export interface RepoTreeItem {
  id: string;
  name: string;
  type: 'tree' | 'blob';
  path: string;
  mode: string;
}

export interface RepoFile {
  file_name: string;
  file_path: string;
  size: number;
  encoding: string;
  content: string;
  content_sha256: string;
  ref: string;
  blob_id: string;
  commit_id: string;
  last_commit_id: string;
}

export interface RepoBranch {
  name: string;
  commit: {
    id: string;
    short_id: string;
    title: string;
  };
  protected: boolean;
  default: boolean;
}

function mapClassroom(c: any): Classroom {
  return {
    id: c.id,
    orgId: c.org_id,
    facultyId: c.faculty_id || '',
    name: c.name,
    description: c.description,
    students: c.students || [],
    status: c.status,
    created_at: c.created_at,
  };
}

function mapProject(p: any): Project {
  return {
    id: p.id,
    project_id: p.id,
    orgId: p.org_id,
    classroomId: p.classroom_id,
    title: p.title,
    project_name: p.title,
    description: p.description,
    owner_manager: p.owner_id,
    team_members: p.team_members || [],
    mentors: p.mentors || [],
    start_date: p.start_date,
    end_date: p.end_date,
    dueDate: p.end_date,
    status: p.status,
    progress: p.progress,
    attachments: p.attachments || [],
    repo_url: p.repo_url || '',
    gitlab_project_id: p.gitlab_project_id,
    repo_status: p.repo_status,
    repo_frozen: p.repo_frozen,
    created_at: p.created_at,
    updated_at: p.updated_at,
  };
}

function mapMilestone(m: any): Milestone {
  return {
    id: m.id,
    milestone_id: m.id,
    project_id: m.project_id,
    title: m.title,
    description: m.description,
    deadline: m.deadline,
    status: m.status,
    completion_percentage: m.completion_percentage,
    created_by: m.created_by,
    created_at: m.created_at,
    updated_at: m.updated_at,
  };
}

function mapMilestoneSummary(s: any): MilestoneSummary {
  return {
    id: s.id,
    milestone_id: s.milestone_id,
    uploader_id: s.uploader_id,
    uploader_name: s.uploader_name || 'Unknown',
    filename: s.filename || 'download',
    content_type: s.content_type || '',
    size: s.size || 0,
    created_at: s.created_at || '',
    download_url: s.download_url || '',
  };
}

function mapTask(t: any): Task {
  return {
    id: t.id,
    task_id: t.id,
    orgId: '',
    projectId: t.project_id,
    milestone_id: t.milestone_id || '',
    title: t.title,
    task_title: t.title,
    description: t.description,
    assignee: t.assignee_name || '',
    assignee_id: t.assignee_id || '',
    priority: t.priority,
    deadline: t.deadline,
    dueDate: t.deadline,
    status: t.status,
    dependencies: t.dependencies || [],
    attachments: t.attachments || [],
    created_at: t.created_at,
    updated_at: t.updated_at,
  };
}

function mapTaskMilestoneHistory(h: any): TaskMilestoneHistoryEntry {
  return {
    id: h.id,
    task_id: h.task_id,
    from_milestone_id: h.from_milestone_id || null,
    from_milestone_title: h.from_milestone_title || null,
    to_milestone_id: h.to_milestone_id || null,
    to_milestone_title: h.to_milestone_title || null,
    changed_by: h.changed_by || 'System',
    changed_by_email: h.changed_by_email || '',
    changed_at: h.changed_at || '',
  };
}

function mapComment(c: any): Comment {
  return {
    id: c.id,
    comment_id: c.id,
    project_id: c.project_id,
    task_id: c.task_id,
    milestone_id: c.milestone_id,
    author: c.author_name || '',
    message: c.message,
    attachment: c.attachment || '',
    timestamp: c.created_at,
  };
}

function mapFeedback(f: any): MentorFeedback {
  return {
    id: f.id,
    feedback_id: f.id,
    mentor_id: f.mentor_id,
    project_id: f.project_id,
    feedback_text: f.feedback_text,
    rating: f.rating,
    risk_flag: f.risk_flag,
    timestamp: f.created_at,
  };
}

function mapLog(l: any): WeeklyLog {
  return {
    id: l.id,
    orgId: '',
    projectId: l.project_id,
    weekNumber: l.week_number,
    author: l.author_name || '',
    date: l.date,
    content: l.content,
    status: l.status,
    feedback: l.feedback || '',
  };
}

function mapMeeting(m: any): Meeting {
  return {
    id: m.id,
    orgId: '',
    projectId: m.project_id,
    title: m.title,
    date: m.date,
    link: m.link || '',
    attendees: (m.attendees || []).map((a: any) => a.name || a.email || a.id),
    status: m.status,
    minutes: m.minutes || '',
    nextSteps: m.next_steps || '',
    studentNotes: m.student_notes || '',
  };
}

function mapMeetingNote(n: any): MeetingNote {
  return {
    id: n.id,
    meetingId: n.meeting_id,
    authorId: n.author_id,
    authorName: n.author_name || '',
    content: n.content || '',
    createdAt: n.created_at,
  };
}

function mapNotification(n: any): Notification {
  return {
    id: n.id,
    userId: n.user_id,
    title: n.title,
    message: n.message,
    type: n.type,
    read: n.read,
    link: n.link || '',
    timestamp: n.created_at,
  };
}

function mapEvaluation(e: any): Evaluation {
  return {
    id: e.id,
    projectId: e.project_id,
    studentId: e.student_id,
    mentorId: e.mentor_id,
    communicationScore: e.communication_score,
    executionScore: e.execution_score,
    qualityScore: e.quality_score,
    finalGrade: e.final_grade,
    comments: e.comments || '',
    timestamp: e.created_at,
  };
}

function mapProjectEvaluation(e: ProjectEvaluation): ProjectEvaluation {
  return {
    project_id: e.project_id,
    project_score: e.project_score ?? 0,
    project_remarks: e.project_remarks || '',
    attendance_score: e.attendance_score ?? 0,
    attendance_remarks: e.attendance_remarks || '',
    weekly_log_score: e.weekly_log_score ?? 0,
    weekly_log_remarks: e.weekly_log_remarks || '',
    git_commits_score: e.git_commits_score ?? 0,
    git_commits_remarks: e.git_commits_remarks || '',
    contribution_score: e.contribution_score ?? 0,
    contribution_remarks: e.contribution_remarks || '',
    milestones_score: e.milestones_score ?? 0,
    milestones_remarks: e.milestones_remarks || '',
    objectives_score: e.objectives_score ?? 0,
    objectives_remarks: e.objectives_remarks || '',
    total_score: e.total_score ?? 0,
    total_max: e.total_max ?? 100,
    evaluated_by_id: e.evaluated_by_id || null,
    evaluated_by_name: e.evaluated_by_name || '',
    updated_at: e.updated_at || '',
  };
}

function mapTemplate(t: any): Template {
  return {
    id: t.id,
    orgId: t.org_id,
    title: t.title,
    description: t.description,
    phases: t.phases || [],
    milestones: t.milestones || [],
  };
}

export const api = {
  // ===================== USERS =====================
  getUsers: async (): Promise<UserProfile[]> => {
    const data = await request<any[]>('/auth/users');
    return data.map(u => ({
      uid: u.id,
      email: u.email,
      role: u.role,
      name: u.name || '',
      orgId: u.orgId || '',
      isVerified: u.isActive,
      isRevoked: u.isRevoked || false,
      permissions: [],
    }));
  },

  getUsersByOrg: async (orgId: string): Promise<UserProfile[]> => {
    const all = await request<any[]>('/auth/users');
    const slug = orgId.toLowerCase();
    return all
      .filter(u => (u.orgId || '').toLowerCase() === slug)
      .map(u => ({
        uid: u.id,
        email: u.email,
        role: u.role,
        name: u.name || '',
        orgId: u.orgId || '',
        isVerified: u.isActive,
        isRevoked: u.isRevoked || false,
        permissions: [],
      }));
  },

  getOrganizations: async (): Promise<UserProfile[]> => {
    const all = await request<any[]>('/auth/users');
    return all
      .filter(u => u.role === 'organization')
      .map(u => ({
        uid: u.id,
        email: u.email,
        role: u.role,
        name: u.name || '',
        orgId: u.orgId || '',
        isVerified: u.isActive,
        isRevoked: u.isRevoked || false,
        permissions: [],
      }));
  },

  getUserProfile: async (uid: string): Promise<UserProfile | null> => {
    try {
      const all = await request<any[]>('/auth/users');
      const u = all.find(u => u.id === uid);
      if (!u) return null;
      return {
        uid: u.id,
        email: u.email,
        role: u.role,
        name: u.name || '',
        orgId: u.orgId || '',
        isVerified: u.isActive,
        isRevoked: u.isRevoked || false,
        permissions: [],
      };
    } catch {
      return null;
    }
  },

  verifyOrganization: async (uid: string, verified: boolean) => {
    const all = await request<any[]>('/auth/users');
    const u = all.find(u => u.id === uid);
    if (u && u.orgId) {
      await request(`/core/organizations/${u.orgId}/verify`, {
        method: 'PUT',
        body: JSON.stringify({ verified }),
      });
    }
  },

  deleteOrganizationPermanently: async (orgSlug: string) => {
    await request(`/core/organizations/${encodeURIComponent(orgSlug)}`, {
      method: 'DELETE',
    });
  },

  getOrganizationList: async (): Promise<{ id: string; name: string; slug: string }[]> => {
    return request<any[]>('/core/organizations');
  },

  createOrganization: async (org: { name: string; slug: string; email: string; isVerified: boolean }): Promise<any> => {
    return request('/core/organizations', {
      method: 'POST',
      body: JSON.stringify({
        name: org.name,
        slug: org.slug,
        email: org.email,
        is_verified: org.isVerified,
      }),
    });
  },

  createOrgMember: async (user: Omit<UserProfile, 'uid'>, _uid: string) => {
    await request('/auth/invite', {
      method: 'POST',
      body: JSON.stringify({
        email: user.email,
        name: user.name,
        role: user.role,
        orgId: user.orgId,
      }),
    });
  },

  inviteUsersBatch: async (invites: InviteBatchPayload[]): Promise<InviteBatchResult[]> => {
    return request<InviteBatchResult[]>('/auth/invite/batch', {
      method: 'POST',
      body: JSON.stringify({ invites }),
    });
  },

  // ===================== CLASSROOMS =====================
  getClassrooms: async (): Promise<Classroom[]> => {
    const data = await request<any[]>('/core/classrooms');
    return data.map(mapClassroom);
  },

  getClassroomsByOrg: async (_orgId: string): Promise<Classroom[]> => {
    const data = await request<any[]>('/core/classrooms');
    return data.map(mapClassroom);
  },

  getClassroomsByFaculty: async (_facultyId: string): Promise<Classroom[]> => {
    const data = await request<any[]>('/core/classrooms');
    return data.map(mapClassroom);
  },

  createClassroom: async (classroom: Omit<Classroom, 'id'>): Promise<string> => {
    const data = await request<any>('/core/classrooms', {
      method: 'POST',
      body: JSON.stringify({
        org_id: classroom.orgId,
        faculty_id: classroom.facultyId || null,
        name: classroom.name,
        description: classroom.description,
        status: classroom.status || 'Active',
      }),
    });
    return data.id;
  },

  updateClassroom: async (id: string, data: Partial<Classroom>) => {
    const { students: _students, ...rest } = data as any;
    const payload: any = {};
    if (rest.name !== undefined) payload.name = rest.name;
    if (rest.description !== undefined) payload.description = rest.description;
    if (rest.facultyId !== undefined) {
      payload.faculty_id = rest.facultyId === '' ? null : rest.facultyId;
    }
    if (rest.status !== undefined) payload.status = rest.status;
    if (rest.orgId !== undefined) payload.org_id = rest.orgId;
    if (Object.keys(payload).length > 0) {
      await request(`/core/classrooms/${id}`, {
        method: 'PUT',
        body: JSON.stringify(payload),
      });
    }
  },

  deleteClassroom: async (id: string) => {
    await request(`/core/classrooms/${id}`, { method: 'DELETE' });
  },

  enrollStudent: async (classroomId: string, studentId: string) => {
    await request(`/core/classrooms/${classroomId}/enroll`, {
      method: 'POST',
      body: JSON.stringify({ student_id: studentId }),
    });
  },

  getEnrollableStudents: async (classroomId: string): Promise<EnrollableStudent[]> => {
    return request(`/core/classrooms/${classroomId}/students/available`);
  },

  enrollStudentsBatch: async (classroomId: string, students: { studentId?: string; email?: string }[]): Promise<ClassroomEnrollResult[]> => {
    return request(`/core/classrooms/${classroomId}/enroll/batch`, {
      method: 'POST',
      body: JSON.stringify({
        students: students.map(s => ({ student_id: s.studentId, email: s.email })),
      }),
    });
  },

  unenrollStudent: async (classroomId: string, studentId: string) => {
    await request(`/core/classrooms/${classroomId}/students/${studentId}`, { method: 'DELETE' });
  },

  deleteOrgMember: async (uid: string) => {
    await request(`/auth/users/${uid}`, { method: 'DELETE' });
  },

  updateOrgMember: async (uid: string, data: Partial<UserProfile>) => {
    const payload: any = {};
    if (data.name !== undefined) payload.name = data.name;
    if (data.role !== undefined) payload.role = data.role;
    if (data.contactNo !== undefined) payload.contactNo = data.contactNo;
    if (data.orgId !== undefined) payload.orgId = data.orgId;
    if (data.isVerified !== undefined) payload.isActive = data.isVerified;
    await request(`/auth/users/${uid}`, {
      method: 'PUT',
      body: JSON.stringify(payload),
    });
  },

  // ===================== TEMPLATES =====================
  getTemplates: async (): Promise<Template[]> => {
    const data = await request<any[]>('/core/templates');
    return data.map(mapTemplate);
  },

  createTemplate: async (template: Omit<Template, 'id'>) => {
    const data = await request<any>('/core/templates', {
      method: 'POST',
      body: JSON.stringify({
        org_id: template.orgId || undefined,
        title: template.title,
        description: template.description,
        phases: template.phases || [],
        milestones: template.milestones || [],
      }),
    });
    return data.id;
  },

  updateTemplate: async (templateId: string, template: Partial<Template>) => {
    const payload: any = {};
    if (template.title !== undefined) payload.title = template.title;
    if (template.description !== undefined) payload.description = template.description;
    if (template.phases !== undefined) payload.phases = template.phases;
    if (template.milestones !== undefined) payload.milestones = template.milestones;
    await request(`/core/templates/${templateId}`, {
      method: 'PUT',
      body: JSON.stringify(payload),
    });
  },

  deleteTemplate: async (templateId: string) => {
    await request(`/core/templates/${templateId}`, { method: 'DELETE' });
  },

  // ===================== PROJECTS =====================
  getProjects: async (): Promise<Project[]> => {
    const data = await request<any[]>('/core/projects');
    return data.map(mapProject);
  },

  getProject: async (projectId: string): Promise<Project> => {
    const data = await request<any>(`/core/projects/${projectId}`);
    return mapProject(data);
  },

  getProjectsByOrg: async (orgId: string): Promise<Project[]> => {
    const data = await request<any[]>(`/core/projects/by-org/${orgId}`);
    return data.map(mapProject);
  },

  getProjectsByClassroom: async (classroomId: string): Promise<Project[]> => {
    const data = await request<any[]>(`/core/projects/by-classroom/${classroomId}`);
    return data.map(mapProject);
  },

  createProject: async (project: Omit<Project, 'id'>, _id?: string) => {
    const data = await request<any>('/core/projects', {
      method: 'POST',
      body: JSON.stringify({
        org_id: project.orgId,
        classroom_id: project.classroomId || null,
        title: project.title || project.project_name,
        description: project.description,
        owner_id: project.owner_manager,
        start_date: project.start_date,
        end_date: project.end_date || project.dueDate,
        status: project.status || 'Draft',
        progress: project.progress || 0,
        attachments: project.attachments || [],
        repo_url: project.repo_url || '',
        team_members: (project.team_members || []).map((m: any) => ({
          member_id: m.user_id,
          role: m.role || 'Contributor',
          department: m.department || '',
          joined_date: m.joined_date || '',
        })),
        mentors: (project.mentors || []).map((m: any) => ({
          mentor_id: m.mentor_id,
          designation: m.designation || '',
          department: m.department || '',
          expertise: m.expertise || '',
        })),
      }),
    });
    return data.id;
  },

  updateProject: async (projectId: string, project: Partial<Project>) => {
    const { team_members, mentors, ...rest } = project as any;

    const payload: any = {};
    if (rest.title !== undefined) payload.title = rest.title;
    if (rest.description !== undefined) payload.description = rest.description;
    if (rest.status !== undefined) payload.status = rest.status;
    if (rest.progress !== undefined) payload.progress = rest.progress;
    if (rest.attachments !== undefined) payload.attachments = rest.attachments;
    if (rest.repo_url !== undefined) payload.repo_url = rest.repo_url;
    if (rest.start_date !== undefined) payload.start_date = rest.start_date;
    if (rest.end_date !== undefined) payload.end_date = rest.end_date;
    if (rest.classroomId !== undefined) payload.classroom_id = rest.classroomId || null;
    if (Object.keys(payload).length > 0) {
      await request(`/core/projects/${projectId}`, {
        method: 'PATCH',
        body: JSON.stringify(payload),
      });
    }

    if (team_members !== undefined) {
      const current = await request<any>(`/core/projects/${projectId}`);
      const currentIds = new Set((current.team_members || []).map((m: any) => m.user_id));
      const newIds = new Set((team_members || []).map((m: any) => m.user_id));
      for (const m of team_members) {
        if (!currentIds.has(m.user_id)) {
          await request(`/core/projects/${projectId}/members`, {
            method: 'POST',
            body: JSON.stringify({
              member_id: m.user_id,
              role: m.role || 'Contributor',
              department: m.department || '',
              joined_date: m.joined_date || '',
            }),
          });
        }
      }
      for (const id of currentIds) {
        if (!newIds.has(id)) {
          await request(`/core/projects/${projectId}/members/${id}`, { method: 'DELETE' });
        }
      }
    }

    if (mentors !== undefined) {
      const current = await request<any>(`/core/projects/${projectId}`);
      const currentIds = new Set((current.mentors || []).map((m: any) => m.mentor_id));
      const newIds = new Set((mentors || []).map((m: any) => m.mentor_id));
      for (const m of mentors) {
        if (!currentIds.has(m.mentor_id)) {
          await request(`/core/projects/${projectId}/mentors`, {
            method: 'POST',
            body: JSON.stringify({
              mentor_id: m.mentor_id,
              designation: m.designation || '',
              department: m.department || '',
              expertise: m.expertise || '',
            }),
          });
        }
      }
      for (const id of currentIds) {
        if (!newIds.has(id)) {
          await request(`/core/projects/${projectId}/mentors/${id}`, { method: 'DELETE' });
        }
      }
    }
  },

  deleteProject: async (projectId: string) => {
    await request(`/core/projects/${projectId}`, { method: 'DELETE' });
  },

  // ===================== MILESTONES =====================
  getMilestonesByProject: async (projectId: string): Promise<Milestone[]> => {
    const data = await request<any[]>(`/core/milestones/by-project/${projectId}`);
    return data.map(mapMilestone);
  },

  createMilestone: async (milestone: Omit<Milestone, 'id' | 'milestone_id'>) => {
    const data = await request<any>('/core/milestones', {
      method: 'POST',
      body: JSON.stringify({
        project_id: milestone.project_id,
        title: milestone.title,
        description: milestone.description,
        deadline: milestone.deadline,
        status: milestone.status || 'Pending',
        completion_percentage: milestone.completion_percentage || 0,
      }),
    });
    return data.id;
  },

  updateMilestone: async (milestoneId: string, milestone: Partial<Milestone>) => {
    const payload: any = {};
    if (milestone.title !== undefined) payload.title = milestone.title;
    if (milestone.description !== undefined) payload.description = milestone.description;
    if (milestone.deadline !== undefined) payload.deadline = milestone.deadline;
    if (milestone.status !== undefined) payload.status = milestone.status;
    if (milestone.completion_percentage !== undefined) payload.completion_percentage = milestone.completion_percentage;
    await request(`/core/milestones/${milestoneId}`, {
      method: 'PUT',
      body: JSON.stringify(payload),
    });
  },

  deleteMilestone: async (milestoneId: string) => {
    await request(`/core/milestones/${milestoneId}`, { method: 'DELETE' });
  },

  // ===================== MILESTONE SUMMARIES =====================
  getMilestoneSummaries: async (milestoneId: string): Promise<MilestoneSummary[]> => {
    const data = await request<any[]>(`/core/milestones/${milestoneId}/summary`);
    return data.map(mapMilestoneSummary);
  },

  uploadMilestoneSummary: async (milestoneId: string, file: File): Promise<MilestoneSummary> => {
    const form = new FormData();
    form.append('file', file, file.name);
    const data = await request<any>(`/core/milestones/${milestoneId}/summary`, {
      method: 'POST',
      body: form,
    });
    return mapMilestoneSummary(data);
  },

  fetchSummaryFile: (summaryId: string, milestoneId: string, disposition: 'inline' | 'attachment' = 'attachment'): Promise<BlobResult> =>
    requestBlob(`/core/milestones/${milestoneId}/summary/${summaryId}/download`, {}, disposition),

  // ===================== TASKS =====================
  getTasksByProject: async (projectId: string): Promise<Task[]> => {
    const data = await request<any[]>(`/core/tasks/by-project/${projectId}`);
    return data.map(mapTask);
  },

  getTasksByProjects: async (projectIds: string[]): Promise<Task[]> => {
    if (!projectIds || projectIds.length === 0) return [];
    const tasks: Task[] = [];
    for (const pid of projectIds) {
      const data = await request<any[]>(`/core/tasks/by-project/${pid}`);
      tasks.push(...data.map(mapTask));
    }
    return tasks;
  },

  getTasksByMilestone: async (milestoneId: string): Promise<Task[]> => {
    const data = await request<any[]>(`/core/tasks/by-milestone/${milestoneId}`);
    return data.map(mapTask);
  },

  getTaskMilestoneHistory: async (taskId: string): Promise<TaskMilestoneHistoryEntry[]> => {
    const data = await request<any[]>(`/core/tasks/${taskId}/milestone-history`);
    return data.map(mapTaskMilestoneHistory);
  },

  createTask: async (task: Omit<Task, 'id' | 'task_id'>) => {
    const data = await request<any>('/core/tasks', {
      method: 'POST',
      body: JSON.stringify({
        project_id: task.projectId,
        milestone_id: task.milestone_id || undefined,
        title: task.title || task.task_title,
        description: task.description,
        assignee_id: task.assignee && task.assignee.includes('@') ? task.assignee : undefined,
        priority: task.priority || 'Medium',
        deadline: task.deadline || task.dueDate,
        status: task.status || 'To Do',
        dependencies: task.dependencies || [],
      }),
    });
    return data.id;
  },

  updateTask: async (taskId: string, task: Omit<Partial<Task>, 'milestone_id' | 'assignee_id'> & { milestone_id?: string | null; assignee_id?: string | null }) => {
    const payload: any = {};
    if (task.title !== undefined) payload.title = task.title;
    if (task.description !== undefined) payload.description = task.description;
    if (task.priority !== undefined) payload.priority = task.priority;
    if (task.deadline !== undefined) payload.deadline = task.deadline;
    if (task.status !== undefined) payload.status = task.status;
    if (task.milestone_id !== undefined) payload.milestone_id = task.milestone_id || null;
    if (task.assignee_id !== undefined) {
      payload.assignee_id = task.assignee_id || null;
    } else if (task.assignee !== undefined) {
      payload.assignee_id = task.assignee || null;
    }
    if (task.dependencies !== undefined) payload.dependencies = task.dependencies;
    await request(`/core/tasks/${taskId}`, {
      method: 'PATCH',
      body: JSON.stringify(payload),
    });
  },

  deleteTask: async (taskId: string) => {
    await request(`/core/tasks/${taskId}`, { method: 'DELETE' });
  },

  updateTaskStatus: async (taskId: string, status: TaskStatus) => {
    await request(`/core/tasks/${taskId}`, {
      method: 'PUT',
      body: JSON.stringify({ status }),
    });
  },

  // ===================== COMMENTS =====================
  getCommentsByProject: async (projectId: string): Promise<Comment[]> => {
    const data = await request<any[]>(`/core/comments/by-project/${projectId}`);
    return data.map(mapComment);
  },

  createComment: async (comment: Omit<Comment, 'id' | 'comment_id'>) => {
    const data = await request<any>('/core/comments', {
      method: 'POST',
      body: JSON.stringify({
        project_id: comment.project_id,
        task_id: comment.task_id || undefined,
        milestone_id: comment.milestone_id || undefined,
        message: comment.message,
        attachment: comment.attachment || '',
      }),
    });
    return data.id;
  },

  deleteComment: async (commentId: string) => {
    await request(`/core/comments/${commentId}`, { method: 'DELETE' });
  },

  // ===================== FEEDBACK =====================
  getFeedbackByProject: async (projectId: string): Promise<MentorFeedback[]> => {
    const data = await request<any[]>(`/core/feedback/by-project/${projectId}`);
    return data.map(mapFeedback);
  },

  createFeedback: async (feedback: Omit<MentorFeedback, 'id' | 'feedback_id'>) => {
    const data = await request<any>('/core/feedback', {
      method: 'POST',
      body: JSON.stringify({
        project_id: feedback.project_id,
        feedback_text: feedback.feedback_text,
        rating: feedback.rating,
        risk_flag: feedback.risk_flag,
      }),
    });
    return data.id;
  },

  // ===================== WEEKLY LOGS =====================
  getLogsByProject: async (projectId: string): Promise<WeeklyLog[]> => {
    const data = await request<any[]>(`/core/logs/by-project/${projectId}`);
    return data.map(mapLog);
  },

  createLog: async (log: Omit<WeeklyLog, 'id'>) => {
    const data = await request<any>('/core/logs', {
      method: 'POST',
      body: JSON.stringify({
        project_id: log.projectId,
        week_number: log.weekNumber,
        date: log.date,
        content: log.content,
        status: log.status,
        feedback: log.feedback || '',
      }),
    });
    return data.id;
  },

  updateLog: async (logId: string, log: Partial<WeeklyLog>) => {
    const payload: any = {};
    if (log.content !== undefined) payload.content = log.content;
    if (log.status !== undefined) payload.status = log.status;
    if (log.feedback !== undefined) payload.feedback = log.feedback;
    await request(`/core/logs/${logId}`, {
      method: 'PUT',
      body: JSON.stringify(payload),
    });
  },

  deleteLog: async (logId: string) => {
    await request(`/core/logs/${logId}`, { method: 'DELETE' });
  },

  // ===================== MEETINGS =====================
  getMeetingsByProject: async (projectId: string): Promise<Meeting[]> => {
    const data = await request<any[]>(`/core/meetings/by-project/${projectId}`);
    return data.map(mapMeeting);
  },

  getMeetingsByClassroom: async (classroomId: string): Promise<Meeting[]> => {
    const data = await request<any[]>(`/core/meetings/by-classroom/${classroomId}`);
    return data.map(mapMeeting);
  },

  getMeetingsByOrg: async (orgSlug: string): Promise<Meeting[]> => {
    const data = await request<any[]>(`/core/meetings/by-org/${orgSlug}`);
    return data.map(mapMeeting);
  },

  createMeeting: async (meeting: Omit<Meeting, 'id'>) => {
    const data = await request<any>('/core/meetings', {
      method: 'POST',
      body: JSON.stringify({
        project_id: meeting.projectId,
        title: meeting.title,
        date: meeting.date,
        link: meeting.link || '',
        status: meeting.status || 'Scheduled',
        minutes: meeting.minutes || '',
        next_steps: meeting.nextSteps || '',
        attendees: meeting.attendees || [],
      }),
    });
    return data.id;
  },

  updateMeeting: async (meetingId: string, meeting: Partial<Meeting>) => {
    const payload: any = {};
    if (meeting.title !== undefined) payload.title = meeting.title;
    if (meeting.date !== undefined) payload.date = meeting.date;
    if (meeting.link !== undefined) payload.link = meeting.link;
    if (meeting.status !== undefined) payload.status = meeting.status;
    if (meeting.minutes !== undefined) payload.minutes = meeting.minutes;
    if (meeting.nextSteps !== undefined) payload.next_steps = meeting.nextSteps;
    if (meeting.studentNotes !== undefined) payload.student_notes = meeting.studentNotes;
    await request(`/core/meetings/${meetingId}`, {
      method: 'PUT',
      body: JSON.stringify(payload),
    });
  },

  updateMeetingStudentNotes: async (meetingId: string, studentNotes: string) => {
    await request(`/core/meetings/${meetingId}/student-notes`, {
      method: 'PUT',
      body: JSON.stringify({ student_notes: studentNotes }),
    });
  },

  getMeetingNotes: async (meetingId: string): Promise<MeetingNote[]> => {
    const data = await request<any[]>(`/core/meetings/${meetingId}/notes`);
    return data.map(mapMeetingNote);
  },

  updateMeetingNotes: async (
    meetingId: string,
    notes: { minutes: string; nextSteps: string; studentNotes: string },
  ): Promise<Meeting> => {
    const data = await request<any>(`/core/meetings/${meetingId}/notes`, {
      method: 'PUT',
      body: JSON.stringify({
        minutes: notes.minutes || '',
        next_steps: notes.nextSteps || '',
        student_notes: notes.studentNotes || '',
      }),
    });
    return mapMeeting(data);
  },

  createMeetingNote: async (meetingId: string, content: string): Promise<string> => {
    const data = await request<any>('/core/meetings/' + meetingId + '/notes', {
      method: 'POST',
      body: JSON.stringify({ content }),
    });
    return data.id;
  },

  deleteMeeting: async (meetingId: string) => {
    await request(`/core/meetings/${meetingId}`, { method: 'DELETE' });
  },

  createMoM: async (
    meetingId: string,
    mom: { minutes: string; nextSteps: string; studentNotes: string }
  ): Promise<Meeting> => {
    const data = await request<any>(`/core/meetings/${meetingId}/mom`, {
      method: 'POST',
      body: JSON.stringify({
        minutes: mom.minutes || '',
        next_steps: mom.nextSteps || '',
        student_notes: mom.studentNotes || '',
      }),
    });
    return mapMeeting(data);
  },

  updateMoM: async (
    meetingId: string,
    mom: { minutes: string; nextSteps: string; studentNotes: string }
  ): Promise<Meeting> => {
    const data = await request<any>(`/core/meetings/${meetingId}/mom`, {
      method: 'PUT',
      body: JSON.stringify({
        minutes: mom.minutes || '',
        next_steps: mom.nextSteps || '',
        student_notes: mom.studentNotes || '',
      }),
    });
    return mapMeeting(data);
  },

  // ===================== NOTIFICATIONS =====================
  getNotifications: async (_userId: string): Promise<Notification[]> => {
    const data = await request<any[]>('/core/notifications');
    return data.map(mapNotification);
  },

  createNotification: async (_notification: Omit<Notification, 'id'>) => {
    console.warn('createNotification: not yet implemented in Django backend');
    return '';
  },

  markNotificationRead: async (notificationId: string) => {
    await request(`/core/notifications/${notificationId}/read`, { method: 'PUT' });
  },

  // ===================== EVALUATIONS =====================
  getEvaluationsByProject: async (projectId: string): Promise<Evaluation[]> => {
    const data = await request<any[]>(`/core/evaluations/by-project/${projectId}`);
    return data.map(mapEvaluation);
  },

  createEvaluation: async (evalData: Omit<Evaluation, 'id'>) => {
    const data = await request<any>('/core/evaluations', {
      method: 'POST',
      body: JSON.stringify({
        project_id: evalData.projectId,
        student_id: evalData.studentId,
        mentor_id: evalData.mentorId,
        communication_score: evalData.communicationScore,
        execution_score: evalData.executionScore,
        quality_score: evalData.qualityScore,
        final_grade: evalData.finalGrade,
        comments: evalData.comments || '',
      }),
    });
    return data.id;
  },

  // ============ PROJECT EVALUATION (100-point faculty rubric) ============

  /** Any logged-in user may read. Resolves to null when nothing has been graded yet. */
  getProjectEvaluation: async (projectId: string): Promise<ProjectEvaluation | null> => {
    const data = await request<ProjectEvaluation | null>(`/core/projects/${projectId}/evaluation`);
    return data ? mapProjectEvaluation(data) : null;
  },

  /** Faculty only — the backend returns 403 for every other role. */
  saveProjectEvaluation: async (
    projectId: string,
    payload: ProjectEvaluationPayload
  ): Promise<ProjectEvaluation> => {
    const data = await request<ProjectEvaluation>(`/core/projects/${projectId}/evaluation`, {
      method: 'PUT',
      body: JSON.stringify(payload),
    });
    return mapProjectEvaluation(data);
  },

  // ===================== REPOSITORY =====================

  /** Get commits for a project's GitLab repository. */
  getRepoCommits: async (projectId: string, ref?: string): Promise<{
    sha: string;
    short_sha: string;
    title: string;
    author_name: string;
    author_email: string;
    date: string;
    web_url: string;
  }[]> => {
    const params = ref ? `?ref=${encodeURIComponent(ref)}` : '';
    const data = await request<{ commits: any[] }>(`/core/projects/${projectId}/repo/commits${params}`);
    return data.commits;
  },

  /** Get repository tree (files and directories). */
  getRepoTree: async (projectId: string, path?: string, ref?: string, recursive?: boolean): Promise<RepoTreeItem[]> => {
    const params = new URLSearchParams();
    if (path) params.set('path', path);
    if (ref) params.set('ref', ref);
    if (recursive) params.set('recursive', 'true');
    const query = params.toString() ? `?${params.toString()}` : '';
    const data = await request<{ items: RepoTreeItem[] }>(`/core/projects/${projectId}/repo/tree${query}`);
    return data.items;
  },

  /** Get file contents from repository. */
  getRepoFile: async (projectId: string, path: string, ref?: string): Promise<RepoFile> => {
    const params = ref ? `?ref=${encodeURIComponent(ref)}` : '';
    return request<RepoFile>(`/core/projects/${projectId}/repo/file${params}&path=${encodeURIComponent(path)}`);
  },

  /** Get raw file contents (binary). */
  getRepoFileRaw: async (projectId: string, path: string, ref?: string): Promise<BlobResult> => {
    const params = new URLSearchParams();
    params.set('path', path);
    if (ref) params.set('ref', ref);
    return requestBlob(`/core/projects/${projectId}/repo/file/raw?${params.toString()}`);
  },

  /** List repository branches. */
  getRepoBranches: async (projectId: string): Promise<RepoBranch[]> => {
    const data = await request<{ branches: RepoBranch[] }>(`/core/projects/${projectId}/repo/branches`);
    return data.branches;
  },

  /** Set repository access level for a project member (manager only). */
  setRepoAccess: async (projectId: string, memberId: string, access: RepoAccessLevel): Promise<Project> => {
    const data = await request<any>(`/core/projects/${projectId}/repo/access/${memberId}`, {
      method: 'PUT',
      body: JSON.stringify({ access }),
    });
    return mapProject(data);
  },

  /** Toggle repository frozen state (manager only). */
  freezeRepo: async (projectId: string): Promise<Project> => {
    const data = await request<any>(`/core/projects/${projectId}/repo/freeze`, {
      method: 'POST',
    });
    return mapProject(data);
  },

  /** Retry repository provisioning (manager only, only if failed). */
  retryRepo: async (projectId: string): Promise<Project> => {
    const data = await request<any>(`/core/projects/${projectId}/repo/retry`, {
      method: 'POST',
    });
    return mapProject(data);
  },

  /** Get GitLab account status for the current user. */
  getGitlabStatus: async (): Promise<{ linked: boolean; username: string; public_url: string }> => {
    return request(`/core/auth/gitlab/status`);
  },

  /** Create a Git push token for the current user. Returns token ONCE. */
  createGitlabToken: async (): Promise<{ token: string; warning: string }> => {
    return request(`/core/auth/gitlab/token`, { method: 'POST' });
  },

  /** Reset GitLab web password for the current user. Returns password ONCE. */
  resetGitlabPassword: async (): Promise<{ password: string; warning: string }> => {
    return request(`/core/auth/gitlab/password`, { method: 'POST' });
  },

};
