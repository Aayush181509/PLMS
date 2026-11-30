export type Role = 'student' | 'mentor' | 'admin' | 'organization' | 'faculty';

export interface UserProfile {
  uid: string;
  email: string;
  role: Role;
  name: string;
  avatar?: string;
  orgId?: string; // Empty for Super Admin, required for others
  isVerified?: boolean; // Mainly for Organizations waiting for Admin approval
  isRevoked?: boolean; // Org has been revoked (reversible); distinct from never-approved
  contactNo?: string;
  customId?: string;
  addedDate?: string;
  updatedDate?: string;
  permissions?: string[];
  gitlab_user_id?: number;
  gitlab_username?: string;
}

export interface InviteBatchResult {
  email: string;
  success: boolean;
  error?: string;
  id?: string;
  emailSent?: boolean;
}

export interface InviteBatchPayload {
  email: string;
  name: string;
  role: string;
  orgId?: string;
}

export type TaskStatus = 'To Do' | 'In Progress' | 'Completed' | 'Blocked' | 'Review';
export type TaskPriority = 'low' | 'medium' | 'high' | 'Low' | 'Medium' | 'High' | 'Critical';

export type ProjectStatus = 'Draft' | 'Planning' | 'In Progress' | 'On Hold' | 'Completed' | 'Cancelled' | 'Archived';
export type ProjectRole = 'Project Owner' | 'Lead' | 'Contributor' | 'Student' | 'Researcher' | 'Analyst' | 'Designer' | 'Developer' | 'Other';

export type RepoAccessLevel = 'none' | 'read' | 'write';
export type RepoStatus = 'none' | 'pending' | 'ready' | 'failed';

export interface ProjectMember {
  user_id: string;
  full_name: string;
  name?: string;
  email: string;
  role: ProjectRole;
  avatar?: string;
  department?: string;
  joined_date: string;
  repo_access: RepoAccessLevel;
}

export interface ProjectMentor {
  mentor_id: string;
  name: string;
  email: string;
  designation?: string;
  department?: string;
  expertise?: string;
  profile_photo?: string;
}

export interface Project {
  id: string; // Firestore document ID
  project_id: string;
  orgId: string;
  title: string; // compatibility (project_name maps here)
  project_name: string;
  description: string;
  owner_manager: string; // user_id or name
  team_members: ProjectMember[];
  mentors: ProjectMentor[];
  start_date: string;
  end_date: string;
  dueDate: string; // compatibility (maps to end_date)
  status: ProjectStatus;
  progress: number;
  created_at: string;
  updated_at: string;
  attachments?: string[];
  repo_url?: string;
  classroomId?: string; // Links to Classroom
  gitlab_project_id?: number;
  repo_status?: RepoStatus;
  repo_frozen?: boolean;
}

export interface Milestone {
  id: string; // Firestore ID
  milestone_id: string;
  project_id: string;
  title: string;
  description: string;
  deadline: string;
  status: 'Pending' | 'In Progress' | 'Completed' | 'Delayed' | 'Blocked';
  completion_percentage: number;
  created_by: string;
  created_at: string;
  updated_at: string;
}

export interface MilestoneSummary {
  id: string;
  milestone_id: string;
  uploader_id: string;
  uploader_name: string;
  filename: string;
  content_type: string;
  size: number;
  created_at: string;
  download_url: string;
}

export interface Task {
  id: string; // Firestore ID
  task_id: string;
  orgId: string;
  projectId: string;
  milestone_id: string;
  title: string; // compatibility (task_title maps here)
  task_title: string;
  description: string;
  assignee: string; // name or email
  assignee_id?: string;
  priority: TaskPriority;
  deadline: string;
  dueDate: string; // compatibility (maps to deadline)
  status: TaskStatus;
  dependencies: string[]; // array of other Task IDs
  comments?: string;
  attachments?: string[];
  created_at: string;
  updated_at: string;
}

export interface TaskMilestoneHistoryEntry {
  id: string;
  task_id: string;
  from_milestone_id: string | null;
  from_milestone_title: string | null;
  to_milestone_id: string | null;
  to_milestone_title: string | null;
  changed_by: string;
  changed_by_email: string;
  changed_at: string;
}

export interface WeeklyLog {
  id: string;
  orgId: string;
  projectId: string;
  weekNumber: number;
  author: string;
  date: string;
  content: string;
  status: 'approved' | 'pending' | 'rejected';
  feedback?: string;
}

export interface Meeting {
  id: string;
  orgId: string;
  projectId: string;
  title: string;
  date: string;
  link?: string;
  attendees: string[];
  status: 'Scheduled' | 'Completed' | 'Cancelled';
  minutes: string;
  nextSteps: string;
  studentNotes?: string;
}

export interface MeetingNote {
  id: string;
  meetingId: string;
  authorId: string;
  authorName: string;
  content: string;
  createdAt: string;
}

export interface TemplateMilestone {
  title: string;
  description: string;
  durationDays: number;
}

export interface Template {
  id: string;
  orgId?: string; // If specific to an org, otherwise global if empty
  title: string;
  description: string;
  phases: string[];
  milestones?: TemplateMilestone[];
}

export interface Comment {
  id: string;
  comment_id: string;
  project_id: string;
  task_id?: string;
  milestone_id?: string;
  author: string;
  message: string;
  timestamp: string;
  attachment?: string;
}

export interface MentorFeedback {
  id: string;
  feedback_id: string;
  mentor_id: string;
  project_id: string;
  feedback_text: string;
  rating: number; // 1-5
  risk_flag: 'Low Risk' | 'Medium Risk' | 'High Risk';
  timestamp: string;
}

export interface Notification {
  id: string;
  userId: string;
  title: string;
  message: string;
  type: 'info' | 'warning' | 'success' | 'alert';
  read: boolean;
  timestamp: string;
  link?: string;
}

export interface Classroom {
  id: string;
  orgId: string;
  facultyId: string;
  name: string;
  description: string;
  students: {
    user_id: string;
    email: string;
    name: string;
  }[];
  status: 'Active' | 'Archived';
  created_at: string;
}

export interface EnrollableStudent {
  id: string;
  email: string;
  name: string;
  role: string;
  orgId?: string;
}

export interface ClassroomEnrollResult {
  email: string;
  success: boolean;
  error?: string;
  alreadyEnrolled?: boolean;
}

export interface Evaluation {
  id: string;
  projectId: string;
  studentId: string;
  mentorId: string;
  communicationScore: number; // 1-10
  executionScore: number; // 1-10
  qualityScore: number; // 1-10
  finalGrade: string; // e.g. "A", "B", "Pass"
  comments: string;
  timestamp: string;
}

// ---------------------------------------------------------------------------
// Project Evaluation (faculty-entered 100-point rubric)
// ---------------------------------------------------------------------------

/** Stable key for each scored section. Order matches backend EVALUATION_SECTIONS. */
export type EvaluationSectionKey =
  | 'project'
  | 'attendance'
  | 'weekly_log'
  | 'git_commits'
  | 'contribution'
  | 'milestones'
  | 'objectives';

export interface EvaluationSectionMeta {
  key: EvaluationSectionKey;
  label: string;
  max: number;
  description: string;
}

export interface ProjectEvaluationScores {
  project_score: number;
  attendance_score: number;
  weekly_log_score: number;
  git_commits_score: number;
  contribution_score: number;
  milestones_score: number;
  objectives_score: number;
}

export interface ProjectEvaluationRemarks {
  project_remarks: string;
  attendance_remarks: string;
  weekly_log_remarks: string;
  git_commits_remarks: string;
  contribution_remarks: string;
  milestones_remarks: string;
  objectives_remarks: string;
}

export interface ProjectEvaluation extends ProjectEvaluationScores, ProjectEvaluationRemarks {
  project_id: string;
  total_score: number;
  total_max: number;
  evaluated_by_id: string | null;
  evaluated_by_name: string;
  updated_at: string;
}

/** Body accepted by PUT /projects/:id/evaluation — every field optional (partial save). */
export type ProjectEvaluationPayload = Partial<ProjectEvaluationScores & ProjectEvaluationRemarks>;

