import { useState } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { api, hasPermission } from '../lib/api';
import { ApiError } from '../api/client';
import { useAuthStore } from '../store/authStore';
import { Plus, CalendarDays, ArrowRightCircle, ExternalLink, Users, Edit3, Trash2, Save, X, FileText } from 'lucide-react';
import type { Meeting } from '../types';

function StudentNotesPanel({ meeting }: { meeting: Meeting }) {
  const queryClient = useQueryClient();
  const [editing, setEditing] = useState(false);
  const [notes, setNotes] = useState(meeting.studentNotes || '');

  const saveNotesMutation = useMutation({
    mutationFn: (content: string) => api.updateMeetingStudentNotes(meeting.id, content),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['meetings'] });
      setEditing(false);
    }
  });

  if (!editing && !meeting.studentNotes) {
    return (
      <button
        onClick={() => setEditing(true)}
        className="mt-4 w-full bg-slate-100 hover:bg-slate-200 dark:bg-slate-800 dark:hover:bg-slate-700 text-slate-700 dark:text-slate-300 border border-slate-200 dark:border-slate-700 px-3 py-2 rounded-lg text-xs font-semibold flex items-center justify-center gap-2 transition-colors"
      >
        <Edit3 className="w-3.5 h-3.5" /> Add My Notes
      </button>
    );
  }

  if (!editing) {
    return (
      <div className="mt-4 bg-blue-50/50 dark:bg-blue-900/10 border border-blue-100 dark:border-blue-900/20 rounded-xl p-4">
        <div className="flex justify-between items-center mb-2">
          <h5 className="text-xs font-bold text-blue-500 uppercase tracking-wider flex items-center gap-1">
            <Edit3 className="w-3.5 h-3.5" /> My Notes / Conclusion
          </h5>
          <button
            onClick={() => { setNotes(meeting.studentNotes || ''); setEditing(true); }}
            className="text-[10px] text-blue-500 hover:text-blue-700 font-semibold"
          >
            Edit
          </button>
        </div>
        <p className="text-sm text-blue-800 dark:text-blue-300 font-medium whitespace-pre-wrap">{meeting.studentNotes}</p>
      </div>
    );
  }

  return (
    <div className="mt-4 bg-blue-50/50 dark:bg-blue-900/10 border border-blue-100 dark:border-blue-900/20 rounded-xl p-4 space-y-2">
      <h5 className="text-xs font-bold text-blue-500 uppercase tracking-wider flex items-center gap-1">
        <Edit3 className="w-3.5 h-3.5" /> My Notes / Conclusion
      </h5>
      <textarea
        rows={3}
        value={notes}
        onChange={e => setNotes(e.target.value)}
        placeholder="Write your notes / conclusion for this meeting..."
        className="w-full px-3 py-2 text-sm rounded-lg border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 dark:text-white focus:ring-2 focus:ring-primary outline-none resize-none"
      ></textarea>
      <div className="flex gap-2">
        <button
          onClick={() => saveNotesMutation.mutate(notes)}
          disabled={saveNotesMutation.isPending}
          className="bg-primary hover:bg-blue-700 disabled:bg-blue-400 text-white px-3 py-1.5 rounded-lg text-xs font-semibold flex items-center gap-1.5 transition-colors"
        >
          <Save className="w-3.5 h-3.5" /> {saveNotesMutation.isPending ? 'Saving...' : 'Save Notes'}
        </button>
        {meeting.studentNotes && (
          <button
            onClick={() => setEditing(false)}
            className="text-xs text-slate-500 hover:text-slate-700 dark:hover:text-slate-300 font-medium"
          >
            Cancel
          </button>
        )}
      </div>
    </div>
  );
}

function MeetingActionItems({ meeting, onEdit, onDelete, canEdit, canDelete, isStudent }: {
  meeting: Meeting;
  onEdit: (m: Meeting) => void;
  onDelete: (id: string) => void;
  canEdit: boolean;
  canDelete: boolean;
  isStudent: boolean;
}) {
  return (
    <div className="flex items-center gap-2">
      {!isStudent && canEdit && (
        <button
          onClick={() => onEdit(meeting)}
          className="text-slate-400 hover:text-primary p-1.5 rounded-lg transition-colors"
          title="Edit meeting"
        >
          <Edit3 className="w-4 h-4" />
        </button>
      )}
      {!isStudent && canDelete && (
        <button
          onClick={() => onDelete(meeting.id)}
          className="text-slate-400 hover:text-red-500 p-1.5 rounded-lg transition-colors"
          title="Delete meeting"
        >
          <Trash2 className="w-4 h-4" />
        </button>
      )}
    </div>
  );
}

function MoMFormModal({
  meeting,
  onClose,
  onSave,
  title,
  initialMinutes = '',
  initialNextSteps = '',
  initialStudentNotes = '',
}: {
  meeting: Meeting;
  onClose: () => void;
  onSave: (minutes: string, nextSteps: string, studentNotes: string) => void;
  title: string;
  initialMinutes?: string;
  initialNextSteps?: string;
  initialStudentNotes?: string;
}) {
  const [minutes, setMinutes] = useState(initialMinutes);
  const [nextSteps, setNextSteps] = useState(initialNextSteps);
  const [studentNotes, setStudentNotes] = useState(initialStudentNotes);
  const [saveError, setSaveError] = useState('');
  const [isSaving, setIsSaving] = useState(false);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaveError('');
    setIsSaving(true);
    try {
      await onSave(minutes, nextSteps, studentNotes);
      onClose();
    } catch (err: unknown) {
      setSaveError(err instanceof ApiError ? err.message : 'Failed to save MoM.');
    } finally {
      setIsSaving(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 bg-black/50 backdrop-blur-sm overflow-y-auto">
      <div className="flex min-h-full items-center justify-center p-4">
        <div className="bg-white dark:bg-panel rounded-2xl shadow-2xl w-full max-w-2xl max-h-[90vh] flex flex-col overflow-hidden border border-slate-200 dark:border-slate-700">
          <div className="flex justify-between items-center px-6 py-5 border-b border-slate-200 dark:border-slate-700 shrink-0">
            <h3 className="text-xl font-bold dark:text-white">{title}</h3>
            <button onClick={onClose} className="text-slate-400 hover:text-slate-600 dark:hover:text-white"><X className="w-5 h-5" /></button>
          </div>

          <form onSubmit={handleSubmit} className="flex flex-col flex-1 min-h-0 overflow-hidden">
            <div className="space-y-5 px-6 py-5 flex-1 min-h-0 overflow-y-auto">
              {saveError && (
                <div className="p-3 rounded-lg bg-red-50 dark:bg-red-900/20 border border-red-200 dark:border-red-800 text-sm text-red-700 dark:text-red-400">
                  {saveError}
                </div>
              )}

              <div>
                <label className="block text-sm font-medium mb-1 dark:text-slate-200">Discussion Points / Minutes</label>
                <textarea
                  rows={5}
                  value={minutes}
                  onChange={e => setMinutes(e.target.value)}
                  placeholder="Summary of discussions, key points raised, decisions made..."
                  className="w-full px-4 py-3 rounded-lg border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 dark:text-white focus:ring-2 focus:ring-primary outline-none resize-none"
                ></textarea>
              </div>

              <div>
                <label className="block text-sm font-medium mb-1 dark:text-slate-200">Decisions Made</label>
                <textarea
                  rows={3}
                  value={nextSteps}
                  onChange={e => setNextSteps(e.target.value)}
                  placeholder="- Decision 1: Approved budget increase\n- Decision 2: Extended timeline by 2 weeks..."
                  className="w-full px-4 py-3 rounded-lg border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 dark:text-white focus:ring-2 focus:ring-primary outline-none resize-none"
                ></textarea>
              </div>

              <div>
                <label className="block text-sm font-medium mb-1 dark:text-slate-200">Action Items</label>
                <textarea
                  rows={3}
                  value={studentNotes}
                  onChange={e => setStudentNotes(e.target.value)}
                  placeholder="- John to review PR by Friday\n- Emily to design new UI mockups\n- Team to prepare demo for next meeting..."
                  className="w-full px-4 py-3 rounded-lg border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 dark:text-white focus:ring-2 focus:ring-primary outline-none resize-none"
                ></textarea>
              </div>

              <div>
                <label className="block text-sm font-medium mb-1 dark:text-slate-200">Attendance</label>
                <textarea
                  rows={2}
                  value={meeting.attendees?.join(', ') || ''}
                  onChange={() => {}}
                  readOnly
                  className="w-full px-4 py-3 rounded-lg border border-slate-300 dark:border-slate-600 bg-slate-50 dark:bg-slate-800/50 dark:text-white focus:ring-2 focus:ring-primary outline-none resize-none"
                ></textarea>
                <p className="text-xs text-slate-400 mt-1">Attendees are set when the meeting is scheduled.</p>
              </div>
            </div>

            <div className="px-6 py-4 border-t border-slate-200 dark:border-slate-700 shrink-0 flex items-center justify-end gap-3">
              <button type="button" onClick={onClose} className="text-sm font-medium text-slate-500 hover:text-slate-700 dark:hover:text-slate-300">Cancel</button>
              <button type="submit" disabled={isSaving} className="bg-primary hover:bg-blue-700 disabled:bg-blue-400 text-white px-4 py-2 rounded-lg text-sm font-semibold flex items-center gap-1.5 transition-colors">
                <Save className="w-4 h-4" /> {isSaving ? 'Saving...' : 'Save MoM'}
              </button>
            </div>
          </form>
        </div>
      </div>
    </div>
  );
}

function MeetingCard({
  meeting,
  isStudent,
  onEdit,
  onDelete,
  onAddMoM,
  canEdit,
  canDelete,
  canCreateMoM,
}: {
  meeting: Meeting;
  isStudent: boolean;
  onEdit: (m: Meeting) => void;
  onDelete: (id: string) => void;
  onAddMoM: (m: Meeting) => void;
  canEdit: boolean;
  canDelete: boolean;
  canCreateMoM: boolean;
}) {
  const hasMinutes = meeting.minutes || meeting.nextSteps || meeting.studentNotes;
  const isCompleted = meeting.status === 'Completed';

  return (
    <div className="bg-white dark:bg-panel p-6 rounded-2xl border border-slate-200 dark:border-slate-800 shadow-sm">
      <div className="flex justify-between items-start mb-4 pb-4 border-b border-slate-100 dark:border-slate-800/50">
        <div>
          <h4 className="font-bold text-lg text-slate-900 dark:text-slate-100">{meeting.title}</h4>
          <p className="text-sm text-slate-500">{new Date(meeting.date).toLocaleDateString()} at {new Date(meeting.date).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}</p>
        </div>
        <div className="flex items-center gap-3">
          <span className={`px-2.5 py-1 rounded-full text-xs font-bold uppercase tracking-wider ${
            meeting.status === 'Completed' ? 'bg-green-100 text-green-700 dark:bg-green-900/30 dark:text-green-400' :
            meeting.status === 'Cancelled' ? 'bg-red-100 text-red-700 dark:bg-red-900/30 dark:text-red-400' :
            'bg-blue-100 text-blue-700 dark:bg-blue-900/30 dark:text-blue-400'
          }`}>
            {meeting.status}
          </span>
          <MeetingActionItems
            meeting={meeting}
            onEdit={onEdit}
            onDelete={onDelete}
            canEdit={canEdit}
            canDelete={canDelete}
            isStudent={isStudent}
          />
        </div>
      </div>

      <div className="space-y-4">
        <div>
          <h5 className="text-xs font-bold text-slate-400 uppercase tracking-wider mb-2 flex items-center gap-1">
            <FileText className="w-3.5 h-3.5" /> Discussion Minutes
          </h5>
          <p className="text-sm text-slate-700 dark:text-slate-300 leading-relaxed whitespace-pre-wrap">{meeting.minutes || (isCompleted ? 'No minutes recorded yet.' : 'Minutes will be available after the meeting is completed.')}</p>
        </div>

        {(meeting.nextSteps || meeting.studentNotes) && (
          <div className="bg-blue-50/50 dark:bg-blue-900/10 p-4 rounded-xl border border-blue-100 dark:border-blue-900/20">
            <h5 className="text-xs font-bold text-blue-500 uppercase tracking-wider mb-2 flex items-center gap-1">
              <ArrowRightCircle className="w-3.5 h-3.5" /> Action Items / Next Steps
            </h5>
            <p className="text-sm text-blue-800 dark:text-blue-300 font-medium whitespace-pre-wrap">{meeting.nextSteps || meeting.studentNotes}</p>
          </div>
        )}

        {isCompleted && canCreateMoM && !hasMinutes && (
          <button
            onClick={() => onAddMoM(meeting)}
            className="mt-4 w-full bg-slate-100 hover:bg-slate-200 dark:bg-slate-800 dark:hover:bg-slate-700 text-slate-700 dark:text-slate-300 border border-slate-200 dark:border-slate-700 px-3 py-2 rounded-lg text-xs font-semibold flex items-center justify-center gap-2 transition-colors"
          >
            <FileText className="w-3.5 h-3.5" /> Add Minutes of Meeting
          </button>
        )}

        {isCompleted && hasMinutes && canCreateMoM && (
          <button
            onClick={() => onAddMoM(meeting)}
            className="mt-4 w-full bg-slate-100 hover:bg-slate-200 dark:bg-slate-800 dark:hover:bg-slate-700 text-slate-700 dark:text-slate-300 border border-slate-200 dark:border-slate-700 px-3 py-2 rounded-lg text-xs font-semibold flex items-center justify-center gap-2 transition-colors"
          >
            <FileText className="w-3.5 h-3.5" /> Edit Minutes of Meeting
          </button>
        )}

        {isStudent && <StudentNotesPanel meeting={meeting} />}
      </div>
    </div>
  );
}

export function Meetings() {
  const user = useAuthStore(s => s.user);
  const orgId = user?.orgId || '';
  const isAdmin = user?.role === 'admin';
  const isOrg = user?.role === 'organization';
  const isFaculty = user?.role === 'faculty';
  const isMentor = user?.role === 'mentor';
  const isStudent = user?.role === 'student';
  const queryClient = useQueryClient();

  const [selectedProjectId, setSelectedProjectId] = useState<string>('');
  const [selectedClassroomId, setSelectedClassroomId] = useState<string>('');
  const [viewMode, setViewMode] = useState<'project' | 'classroom' | 'org'>('project');
  const [showModal, setShowModal] = useState(false);
  const [editingMeeting, setEditingMeeting] = useState<Meeting | null>(null);
  const [momMeeting, setMomMeeting] = useState<Meeting | null>(null);
  const [formError, setFormError] = useState('');

  // Form State
  const [mTitle, setMTitle] = useState('');
  const [mDate, setMDate] = useState('');
  const [mLink, setMLink] = useState('');
  const [mStatus, setMStatus] = useState<'Scheduled' | 'Completed' | 'Cancelled'>('Scheduled');
  const [mMinutes, setMMinutes] = useState('');
  const [mNextSteps, setMNextSteps] = useState('');
  const [mStudentNotes, setMStudentNotes] = useState('');
  const [mClassroomId, setMClassroomId] = useState('');
  const [mAgenda, setMAgenda] = useState('');
  const [mAttendees, setMAttendees] = useState<string[]>([]);

  // Permission checks
  const canCreateMeeting = hasPermission(user, 'meetings.create');
  const canEditMeeting = hasPermission(user, 'meetings.edit');
  const canDeleteMeeting = hasPermission(user, 'meetings.delete');
  const canCreateMoM = hasPermission(user, 'mom.create');
  const canUpdateMoM = hasPermission(user, 'mom.update');

  // 1. Fetch assigned projects (backend handles scoping)
  const { data: rawProjects, isLoading: projectsLoading } = useQuery({
    queryKey: ['projects', orgId],
    queryFn: () => orgId ? api.getProjectsByOrg(orgId) : api.getProjects(),
    enabled: !!orgId || isAdmin
  });

  const projects = rawProjects || [];

  if (projects.length > 0 && !selectedProjectId && viewMode === 'project') {
    setSelectedProjectId(projects[0].id);
  }

  // 2. Fetch classrooms based on role (backend handles scoping via _filter_classrooms)
  const { data: classrooms = [] } = useQuery({
    queryKey: ['classrooms-for-meetings', orgId, user?.role],
    queryFn: () => api.getClassrooms(),
    enabled: !!(orgId && (isAdmin || isOrg || isFaculty || isMentor))
  });

  // 3. Fetch meetings based on view mode
  const getMeetingsQueryFn = async () => {
    if (viewMode === 'project' && selectedProjectId) {
      return api.getMeetingsByProject(selectedProjectId);
    }
    if (viewMode === 'classroom' && selectedClassroomId) {
      return api.getMeetingsByClassroom(selectedClassroomId);
    }
    if (viewMode === 'org' && orgId) {
      return api.getMeetingsByOrg(orgId);
    }
    return [];
  };

  const { data: meetings, isLoading: meetingsLoading } = useQuery({
    queryKey: ['meetings', viewMode, selectedProjectId, selectedClassroomId, orgId],
    queryFn: getMeetingsQueryFn,
    enabled: (viewMode === 'project' && !!selectedProjectId) || 
             (viewMode === 'classroom' && !!selectedClassroomId) || 
             (viewMode === 'org' && !!orgId)
  });

  // 4. Mutations
  const createMeetingMutation = useMutation({
    mutationFn: (meetingData: Omit<Meeting, 'id'>) => api.createMeeting(meetingData),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['meetings'] });
      setShowModal(false);
      setFormError('');
    },
    onError: (err: unknown) => {
      setFormError(err instanceof ApiError ? err.message : 'Failed to schedule meeting.');
    }
  });

  const updateMeetingMutation = useMutation({
    mutationFn: (args: { id: string, data: Partial<Meeting> }) => api.updateMeeting(args.id, args.data),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['meetings'] });
      setShowModal(false);
      setFormError('');
    },
    onError: (err: unknown) => {
      setFormError(err instanceof ApiError ? err.message : 'Failed to update meeting.');
    }
  });

  const deleteMeetingMutation = useMutation({
    mutationFn: (meetingId: string) => api.deleteMeeting(meetingId),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['meetings'] });
    },
    onError: (err: unknown) => {
      setFormError(err instanceof ApiError ? err.message : 'Failed to delete meeting.');
    }
  });

  const createMoMMutation = useMutation({
    mutationFn: (args: { meetingId: string; mom: { minutes: string; nextSteps: string; studentNotes: string } }) =>
      api.createMoM(args.meetingId, args.mom),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['meetings'] });
      setMomMeeting(null);
    },
    onError: (err: unknown) => {
      setFormError(err instanceof ApiError ? err.message : 'Failed to create MoM.');
    }
  });

  const updateMoMMutation = useMutation({
    mutationFn: (args: { meetingId: string; mom: { minutes: string; nextSteps: string; studentNotes: string } }) =>
      api.updateMoM(args.meetingId, args.mom),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['meetings'] });
      setMomMeeting(null);
    },
    onError: (err: unknown) => {
      setFormError(err instanceof ApiError ? err.message : 'Failed to update MoM.');
    }
  });

  const handleOpenModal = (m?: Meeting) => {
    if (m) {
      setEditingMeeting(m);
      setMTitle(m.title);
      setMDate(m.date);
      setMLink(m.link || '');
      setMStatus(m.status);
      setMMinutes(m.minutes);
      setMNextSteps(m.nextSteps);
      setMStudentNotes(m.studentNotes || '');
      setMClassroomId('');
      setMAgenda('');
      setMAttendees(m.attendees || []);
    } else {
      setEditingMeeting(null);
      setMTitle('');
      setMDate('');
      setMLink('');
      setMStatus('Scheduled');
      setMMinutes('');
      setMNextSteps('');
      setMStudentNotes('');
      setMClassroomId('');
      setMAgenda('');
      setMAttendees(user?.uid ? [user.uid] : []);
    }
    setShowModal(true);
    setFormError('');
  };

  const handleOpenMoM = (m: Meeting) => {
    setMomMeeting(m);
  };

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    // Editing works from any view (project, classroom, org): keep the meeting's own project.
    const projectId = editingMeeting?.projectId || selectedProjectId;
    if (!projectId) return;

    const meetingData = {
      orgId: orgId,
      projectId,
      title: mTitle,
      date: mDate,
      link: mLink,
      status: mStatus,
      minutes: mMinutes,
      nextSteps: mNextSteps,
      studentNotes: mStudentNotes,
      attendees: mAttendees,
    };

    if (editingMeeting) {
      updateMeetingMutation.mutate({
        id: editingMeeting.id,
        data: meetingData
      });
    } else {
      createMeetingMutation.mutate(meetingData);
    }
  };

  const handleDelete = (meetingId: string) => {
    if (window.confirm('Are you sure you want to delete this meeting? This action cannot be undone.')) {
      deleteMeetingMutation.mutate(meetingId);
    }
  };

  const handleMoMSave = async (minutes: string, nextSteps: string, studentNotes: string) => {
    if (!momMeeting) return;
    const hasExistingMoM = momMeeting.minutes || momMeeting.nextSteps || momMeeting.studentNotes;
    if (hasExistingMoM) {
      await updateMoMMutation.mutateAsync({
        meetingId: momMeeting.id,
        mom: { minutes, nextSteps, studentNotes }
      });
    } else {
      await createMoMMutation.mutateAsync({
        meetingId: momMeeting.id,
        mom: { minutes, nextSteps, studentNotes }
      });
    }
  };

  if (projectsLoading) {
    return <div className="flex justify-center items-center h-full"><div className="w-8 h-8 border-4 border-primary border-t-transparent rounded-full animate-spin"></div></div>;
  }

  const upcomingMeetings = meetings?.filter(m => m.status === 'Scheduled').sort((a, b) => new Date(a.date).getTime() - new Date(b.date).getTime()) || [];
  const pastMeetings = meetings?.filter(m => m.status !== 'Scheduled').sort((a, b) => new Date(b.date).getTime() - new Date(a.date).getTime()) || [];

  const showClassroomView = isAdmin || isOrg || isFaculty || isMentor;
  const showOrgView = isAdmin || isOrg;

  return (
    <div className="h-full flex flex-col animate-fade-in max-w-5xl mx-auto space-y-6">
      <div className="flex flex-col sm:flex-row justify-between items-start sm:items-center gap-4 bg-white dark:bg-panel p-6 rounded-2xl border border-slate-200 dark:border-slate-800 shadow-sm">
        <div>
          <h2 className="text-2xl font-bold dark:text-white">Meetings & Minutes</h2>
          <p className="text-sm text-slate-500 mt-1">Schedule syncs and log Minutes of Meeting (MoM).</p>
        </div>
        <div className="flex items-center gap-4 w-full sm:w-auto flex-wrap">
          {/* View Mode Selector */}
          <div className="flex items-center gap-2">
            <label className="text-sm font-medium text-slate-700 dark:text-slate-300">View:</label>
            <select
              value={viewMode}
              onChange={(e) => {
                setViewMode(e.target.value as 'project' | 'classroom' | 'org');
                setSelectedProjectId('');
                setSelectedClassroomId('');
              }}
              className="px-3 py-2 bg-slate-50 dark:bg-slate-900 border border-slate-200 dark:border-slate-700 rounded-lg text-sm font-medium focus:ring-2 focus:ring-primary outline-none dark:text-white"
            >
              <option value="project">By Project</option>
              {showClassroomView && <option value="classroom">By Classroom</option>}
              {showOrgView && <option value="org">By Organization</option>}
            </select>
          </div>

          {/* Project Dropdown */}
          {viewMode === 'project' && (
            <select
              value={selectedProjectId}
              onChange={(e) => setSelectedProjectId(e.target.value)}
              className="px-4 py-2 bg-slate-50 dark:bg-slate-900 border border-slate-200 dark:border-slate-700 rounded-lg text-sm font-medium focus:ring-2 focus:ring-primary outline-none flex-1 sm:flex-none dark:text-white min-w-[200px]"
            >
              {projects.length === 0 && <option value="">No projects assigned</option>}
              {projects.map(p => (
                <option key={p.id} value={p.id}>{p.project_name}</option>
              ))}
            </select>
          )}

          {/* Classroom Dropdown */}
          {viewMode === 'classroom' && (
            <select
              value={selectedClassroomId}
              onChange={(e) => setSelectedClassroomId(e.target.value)}
              className="px-4 py-2 bg-slate-50 dark:bg-slate-900 border border-slate-200 dark:border-slate-700 rounded-lg text-sm font-medium focus:ring-2 focus:ring-primary outline-none flex-1 sm:flex-none dark:text-white min-w-[200px]"
            >
              {classrooms.length === 0 && <option value="">No classrooms in scope</option>}
              {classrooms.map(c => (
                <option key={c.id} value={c.id}>{c.name}</option>
              ))}
            </select>
          )}

          {/* Org View - no dropdown needed, uses user's org */}
          {viewMode === 'org' && (
            <span className="px-4 py-2 bg-slate-50 dark:bg-slate-900 border border-slate-200 dark:border-slate-700 rounded-lg text-sm font-medium text-slate-700 dark:text-slate-300">
              Organization: {user?.orgId || 'N/A'}
            </span>
          )}

          {canCreateMeeting && viewMode === 'project' && (
            <button
              onClick={() => handleOpenModal()}
              disabled={!selectedProjectId}
              className="bg-primary hover:bg-blue-700 disabled:bg-slate-300 text-white px-4 py-2 rounded-lg text-sm font-semibold flex items-center gap-2 transition-colors whitespace-nowrap"
            >
              <Plus className="w-4 h-4" /> Schedule Meeting
            </button>
          )}
        </div>
      </div>

      {meetingsLoading ? (
        <div className="flex-1 flex justify-center items-center"><div className="w-8 h-8 border-4 border-primary border-t-transparent rounded-full animate-spin"></div></div>
      ) : (
        <div className="grid grid-cols-1 lg:grid-cols-3 gap-6 pb-10">

          {/* Upcoming Meetings Sidebar */}
          <div className="lg:col-span-1 space-y-4">
            <h3 className="font-bold text-slate-700 dark:text-slate-300 flex items-center gap-2">
              <CalendarDays className="w-5 h-5 text-primary" /> Upcoming
            </h3>
            {upcomingMeetings.length === 0 ? (
              <div className="bg-slate-50 dark:bg-slate-900/50 p-6 rounded-2xl border border-slate-200 dark:border-slate-800 text-center">
                <p className="text-sm text-slate-500">No upcoming meetings scheduled.</p>
                {canCreateMeeting && viewMode === 'project' && selectedProjectId && (
                  <button
                    onClick={() => handleOpenModal()}
                    className="mt-4 bg-primary hover:bg-blue-700 text-white px-4 py-2 rounded-lg text-sm font-semibold flex items-center justify-center gap-2 mx-auto transition-colors"
                  >
                    <Plus className="w-4 h-4" /> Schedule First Meeting
                  </button>
                )}
              </div>
            ) : (
              upcomingMeetings.map(m => (
                <div key={m.id} className="bg-white dark:bg-panel p-5 rounded-2xl border border-blue-200 dark:border-blue-900/50 shadow-sm shadow-blue-900/5 relative overflow-hidden group">
                  <div className="absolute top-0 left-0 w-1.5 h-full bg-blue-500"></div>
                  <div className="flex justify-between items-start mb-2">
                    <h4 className="font-bold text-slate-900 dark:text-white">{m.title}</h4>
                    {canEditMeeting && !isStudent && (
                      <button onClick={() => handleOpenModal(m)} className="text-slate-400 hover:text-primary p-1.5 rounded-lg transition-colors" title="Edit">
                        <Edit3 className="w-4 h-4" />
                      </button>
                    )}
                  </div>
                  <p className="text-xs font-medium text-slate-500 mb-4">{new Date(m.date).toLocaleString()}</p>

                  {m.link && (
                    <a href={m.link} target="_blank" rel="noreferrer" className="w-full bg-blue-50 hover:bg-blue-100 dark:bg-blue-900/20 dark:hover:bg-blue-900/40 text-blue-700 dark:text-blue-400 py-2 rounded-lg text-xs font-bold flex items-center justify-center gap-2 transition-colors">
                      <ExternalLink className="w-3.5 h-3.5" /> Join Meeting
                    </a>
                  )}
                  {isStudent && <StudentNotesPanel meeting={m} />}
                </div>
              ))
            )}
          </div>

          {/* Past Meetings & MoM */}
          <div className="lg:col-span-2 space-y-4">
            <h3 className="font-bold text-slate-700 dark:text-slate-300 flex items-center gap-2">
              <Users className="w-5 h-5 text-slate-500" /> Past Minutes of Meeting
            </h3>
            {pastMeetings.length === 0 ? (
              <div className="bg-slate-50 dark:bg-slate-900/50 p-10 rounded-2xl border border-slate-200 dark:border-slate-800 text-center">
                <p className="text-sm text-slate-500">No past meeting records.</p>
              </div>
            ) : (
              pastMeetings.map(m => {
                const canEdit = canEditMeeting && !isStudent;
                const canDelete = canDeleteMeeting && !isStudent;
                const canMoM = (canCreateMoM || canUpdateMoM) && m.status === 'Completed';
                return (
                  <MeetingCard
                    key={m.id}
                    meeting={m}
                    isStudent={isStudent}
                    onEdit={handleOpenModal}
                    onDelete={handleDelete}
                    onAddMoM={handleOpenMoM}
                    canEdit={canEdit}
                    canDelete={canDelete}
                    canCreateMoM={canMoM}
                  />
                );
              })
            )}
          </div>

        </div>
      )}

      {/* Schedule/Edit Meeting Modal */}
      {showModal && (
        <div className="fixed inset-0 z-50 bg-black/50 backdrop-blur-sm overflow-y-auto">
          <div className="flex min-h-full items-center justify-center p-4">
            <div className="bg-white dark:bg-panel rounded-2xl shadow-2xl w-full max-w-2xl max-h-[90vh] flex flex-col overflow-hidden border border-slate-200 dark:border-slate-700">
              <div className="flex justify-between items-center px-6 py-5 border-b border-slate-200 dark:border-slate-700 shrink-0">
                <h3 className="text-xl font-bold dark:text-white">{editingMeeting ? 'Edit Meeting' : 'Schedule Meeting'}</h3>
                <button onClick={() => setShowModal(false)} className="text-slate-400 hover:text-slate-600 dark:hover:text-white"><X className="w-5 h-5" /></button>
              </div>

              <form onSubmit={handleSubmit} className="flex flex-col flex-1 min-h-0 overflow-hidden">
                <div className="space-y-5 px-6 py-5 flex-1 min-h-0 overflow-y-auto">
                  {formError && (
                    <div className="p-3 rounded-lg bg-red-50 dark:bg-red-900/20 border border-red-200 dark:border-red-800 text-sm text-red-700 dark:text-red-400">
                      {formError}
                    </div>
                  )}

                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                    <div>
                      <label className="block text-sm font-medium mb-1 dark:text-slate-200">Title *</label>
                      <input type="text" value={mTitle} onChange={e => setMTitle(e.target.value)} required className="w-full px-4 py-2 rounded-lg border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 dark:text-white focus:ring-2 focus:ring-primary outline-none" />
                    </div>
                    <div>
                      <label className="block text-sm font-medium mb-1 dark:text-slate-200">Date & Time *</label>
                      <input type="datetime-local" value={mDate} onChange={e => setMDate(e.target.value)} required className="w-full px-4 py-2 rounded-lg border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 dark:text-white focus:ring-2 focus:ring-primary outline-none" />
                    </div>
                  </div>

                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                    <div>
                      <label className="block text-sm font-medium mb-1 dark:text-slate-200">Meeting Link (Zoom/Meet)</label>
                      <input type="url" value={mLink} onChange={e => setMLink(e.target.value)} className="w-full px-4 py-2 rounded-lg border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 dark:text-white focus:ring-2 focus:ring-primary outline-none" placeholder="https://zoom.us/j/..." />
                    </div>
                    <div>
                      <label className="block text-sm font-medium mb-1 dark:text-slate-200">Status</label>
                      <select value={mStatus} onChange={e => setMStatus(e.target.value as any)} className="w-full px-4 py-2 rounded-lg border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 dark:text-white focus:ring-2 focus:ring-primary outline-none">
                        <option value="Scheduled">Scheduled</option>
                        <option value="Completed">Completed</option>
                        <option value="Cancelled">Cancelled</option>
                      </select>
                    </div>
                  </div>

                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                    <div>
                      <label className="block text-sm font-medium mb-1 dark:text-slate-200">Classroom</label>
                      <select value={mClassroomId} onChange={e => setMClassroomId(e.target.value)} className="w-full px-4 py-2 rounded-lg border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 dark:text-white focus:ring-2 focus:ring-primary outline-none">
                        <option value="">Select classroom (optional)</option>
                        {classrooms.map(c => (
                          <option key={c.id} value={c.id}>{c.name}</option>
                        ))}
                      </select>
                    </div>
                    <div>
                      <label className="block text-sm font-medium mb-1 dark:text-slate-200">Location</label>
                      <input type="text" value={mAgenda} onChange={e => setMAgenda(e.target.value)} className="w-full px-4 py-2 rounded-lg border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 dark:text-white focus:ring-2 focus:ring-primary outline-none" placeholder="Room number or physical address" />
                    </div>
                  </div>

                  <div>
                    <label className="block text-sm font-medium mb-1 dark:text-slate-200">Agenda / Description</label>
                    <textarea rows={3} value={mAgenda} onChange={e => setMAgenda(e.target.value)} placeholder="Meeting agenda, topics to discuss..." className="w-full px-4 py-3 rounded-lg border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 dark:text-white focus:ring-2 focus:ring-primary outline-none resize-none"></textarea>
                  </div>

                  <div>
                    <label className="block text-sm font-medium mb-1 dark:text-slate-200">Attendees</label>
                    <div className="flex flex-wrap gap-2">
                      {mAttendees.map((attendee, index) => (
                        <span key={index} className="bg-primary/10 text-primary px-3 py-1 rounded-full text-sm flex items-center gap-1">
                          {attendee}
                          <button type="button" onClick={() => setMAttendees(mAttendees.filter((_, i) => i !== index))} className="text-primary hover:text-blue-700">×</button>
                        </span>
                      ))}
                      {mAttendees.length === 0 && <span className="text-sm text-slate-400">No attendees added</span>}
                    </div>
                    <input
                      type="text"
                      placeholder="Add attendee (name or email) and press Enter"
                      onKeyDown={(ev) => {
                        if (ev.key === 'Enter' && ev.currentTarget.value.trim()) {
                          ev.preventDefault();
                          setMAttendees([...mAttendees, ev.currentTarget.value.trim()]);
                          ev.currentTarget.value = '';
                        }
                      }}
                      className="mt-2 w-full px-4 py-2 rounded-lg border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 dark:text-white focus:ring-2 focus:ring-primary outline-none"
                    />
                  </div>

                  <div className="space-y-4 pt-4 border-t border-slate-200 dark:border-slate-700">
                    <div className="flex items-center justify-between">
                      <h4 className="text-xs font-bold text-slate-400 uppercase tracking-wider">Meeting Notes (MoM)</h4>
                      {mStatus !== 'Completed' && (
                        <span className="text-[10px] font-semibold text-amber-600 dark:text-amber-400">Available once meeting is marked Completed.</span>
                      )}
                    </div>
                    <div>
                      <label className="block text-sm font-medium mb-1 dark:text-slate-200">Minutes of Meeting</label>
                      <textarea rows={4} value={mMinutes} onChange={e => setMMinutes(e.target.value)} disabled={mStatus !== 'Completed'} placeholder="Summary of discussions..." className="w-full px-4 py-3 rounded-lg border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 dark:text-white focus:ring-2 focus:ring-primary outline-none resize-none disabled:bg-slate-100 dark:disabled:bg-slate-800/50 disabled:text-slate-400 dark:disabled:text-slate-500 disabled:cursor-not-allowed"></textarea>
                    </div>
                    <div>
                      <label className="block text-sm font-medium mb-1 dark:text-slate-200">Action Items / Next Steps</label>
                      <textarea rows={3} value={mNextSteps} onChange={e => setMNextSteps(e.target.value)} disabled={mStatus !== 'Completed'} placeholder="- John to review PR\n- Emily to design..." className="w-full px-4 py-3 rounded-lg border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 dark:text-white focus:ring-2 focus:ring-primary outline-none resize-none disabled:bg-slate-100 dark:disabled:bg-slate-800/50 disabled:text-slate-400 dark:disabled:text-slate-500 disabled:cursor-not-allowed"></textarea>
                    </div>
                    <div>
                      <label className="block text-sm font-medium mb-1 dark:text-slate-200">Student Notes / Conclusion</label>
                      <textarea rows={3} value={mStudentNotes} onChange={e => setMStudentNotes(e.target.value)} disabled={mStatus !== 'Completed'} placeholder="Students' notes / conclusion for this meeting..." className="w-full px-4 py-3 rounded-lg border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 dark:text-white focus:ring-2 focus:ring-primary outline-none resize-none disabled:bg-slate-100 dark:disabled:bg-slate-800/50 disabled:text-slate-400 dark:disabled:text-slate-500 disabled:cursor-not-allowed"></textarea>
                    </div>
                  </div>
                </div>

                <div className="px-6 py-4 border-t border-slate-200 dark:border-slate-700 shrink-0">
                  <button type="submit" disabled={createMeetingMutation.isPending || updateMeetingMutation.isPending} className="w-full bg-primary hover:bg-blue-700 disabled:bg-blue-400 text-white font-medium py-2.5 rounded-lg transition-colors">
                    {editingMeeting ? 'Save Changes' : 'Schedule Meeting'}
                  </button>
                </div>
              </form>
            </div>
          </div>
        </div>
      )}

      {/* MoM Modal */}
      {momMeeting && (
        <MoMFormModal
          meeting={momMeeting}
          onClose={() => setMomMeeting(null)}
          onSave={handleMoMSave}
          title={momMeeting.minutes || momMeeting.nextSteps || momMeeting.studentNotes ? 'Edit Minutes of Meeting' : 'Add Minutes of Meeting'}
          initialMinutes={momMeeting.minutes}
          initialNextSteps={momMeeting.nextSteps}
          initialStudentNotes={momMeeting.studentNotes}
        />
      )}
    </div>
  );
}