import { useState } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { api } from '../lib/api';
import { ApiError } from '../api/client';
import { useAuthStore } from '../store/authStore';
import { Plus, CalendarDays, ArrowRightCircle, ExternalLink, Users, Edit3, X, Save, MessageSquarePlus, ChevronDown, ChevronUp, Send } from 'lucide-react';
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

function NotesPanel({ meeting }: { meeting: Meeting }) {
  const user = useAuthStore(s => s.user);
  const queryClient = useQueryClient();
  const [open, setOpen] = useState(false);
  const [content, setContent] = useState('');
  const [submitError, setSubmitError] = useState('');

  const { data: notes = [], isLoading, isError, error } = useQuery({
    queryKey: ['meeting-notes', meeting.id],
    queryFn: () => api.getMeetingNotes(meeting.id),
    enabled: open,
  });

  const addNoteMutation = useMutation({
    mutationFn: (text: string) => api.createMeetingNote(meeting.id, text),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['meeting-notes', meeting.id] });
      setContent('');
      setSubmitError('');
    },
    onError: (err: unknown) => {
      setSubmitError(err instanceof ApiError ? err.message : 'Failed to add note.');
    }
  });

  const isParticipant = !!user && meeting.attendees.some(
    (a: string) => a === user.name || a === user.email || a === user.uid
  );

  if (!isParticipant) return null;

  const sortedNotes = [...notes].sort(
    (a, b) => new Date(b.createdAt).getTime() - new Date(a.createdAt).getTime()
  );

  return (
    <div className="mt-4 border-t border-slate-100 dark:border-slate-800/50 pt-4">
      <button
        onClick={() => setOpen(o => !o)}
        className="w-full flex items-center justify-between bg-slate-50 hover:bg-slate-100 dark:bg-slate-800/60 dark:hover:bg-slate-800 text-slate-700 dark:text-slate-300 border border-slate-200 dark:border-slate-700 px-3 py-2 rounded-lg text-xs font-semibold transition-colors"
      >
        <span className="flex items-center gap-2">
          <MessageSquarePlus className="w-3.5 h-3.5" /> Add / View Meeting Notes {notes.length > 0 && `(${notes.length})`}
        </span>
        {open ? <ChevronUp className="w-3.5 h-3.5" /> : <ChevronDown className="w-3.5 h-3.5" />}
      </button>

      {open && (
        <div className="mt-3 space-y-3">
          <div>
            <textarea
              rows={3}
              value={content}
              onChange={e => setContent(e.target.value)}
              placeholder="Add your notes / minutes for this meeting..."
              className="w-full px-3 py-2 text-sm rounded-lg border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 dark:text-white focus:ring-2 focus:ring-primary outline-none resize-none"
            />
            <div className="flex items-center justify-between mt-2">
              <button
                onClick={() => { if (content.trim()) addNoteMutation.mutate(content.trim()); }}
                disabled={addNoteMutation.isPending || !content.trim()}
                className="bg-primary hover:bg-blue-700 disabled:bg-blue-400 text-white px-3 py-1.5 rounded-lg text-xs font-semibold flex items-center gap-1.5 transition-colors"
              >
                <Send className="w-3.5 h-3.5" /> {addNoteMutation.isPending ? 'Adding...' : 'Add Note'}
              </button>
              {submitError && <p className="text-xs text-red-500">{submitError}</p>}
            </div>
          </div>

          <div className="space-y-3">
            {isLoading ? (
              <div className="flex justify-center py-3"><div className="w-5 h-5 border-2 border-primary border-t-transparent rounded-full animate-spin"></div></div>
            ) : isError ? (
              <p className="text-xs text-red-500">{error instanceof ApiError ? error.message : 'Failed to load notes.'}</p>
            ) : sortedNotes.length === 0 ? (
              <p className="text-xs text-slate-400">No notes yet. Be the first to add one.</p>
            ) : (
              sortedNotes.map(note => (
                <div key={note.id} className="bg-slate-50 dark:bg-slate-800/60 border border-slate-200 dark:border-slate-700 rounded-xl p-3">
                  <div className="flex items-center justify-between mb-1">
                    <span className="text-[11px] font-bold text-slate-600 dark:text-slate-300">{note.authorName || 'Unknown'}</span>
                    <span className="text-[10px] text-slate-400">{new Date(note.createdAt).toLocaleString()}</span>
                  </div>
                  <p className="text-sm text-slate-700 dark:text-slate-300 whitespace-pre-wrap">{note.content}</p>
                </div>
              ))
            )}
          </div>
        </div>
      )}
    </div>
  );
}

function MeetingNotesButton({ meeting, onOpen }: { meeting: Meeting; onOpen: (m: Meeting) => void }) {
  const user = useAuthStore(s => s.user);
  const isParticipant = !!user && meeting.attendees.some(
    (a: string) => a === user.name || a === user.email || a === user.uid
  );
  if (meeting.status !== 'Completed' || !isParticipant) return null;
  const hasNotes = !!(meeting.minutes || meeting.nextSteps || meeting.studentNotes);
  return (
    <button
      onClick={() => onOpen(meeting)}
      className="mt-4 w-full bg-slate-100 hover:bg-slate-200 dark:bg-slate-800 dark:hover:bg-slate-700 text-slate-700 dark:text-slate-300 border border-slate-200 dark:border-slate-700 px-3 py-2 rounded-lg text-xs font-semibold flex items-center justify-center gap-2 transition-colors"
    >
      <Edit3 className="w-3.5 h-3.5" /> {hasNotes ? 'Edit Notes' : 'Add Notes'}
    </button>
  );
}

function MeetingNotesModal({ meeting, onClose }: { meeting: Meeting; onClose: () => void }) {
  const user = useAuthStore(s => s.user);
  const queryClient = useQueryClient();
  const [minutes, setMinutes] = useState(meeting.minutes || '');
  const [nextSteps, setNextSteps] = useState(meeting.nextSteps || '');
  const [studentNotes, setStudentNotes] = useState(meeting.studentNotes || '');
  const [saveError, setSaveError] = useState('');

  const saveNotesMutation = useMutation({
    mutationFn: () => api.updateMeetingNotes(meeting.id, { minutes, nextSteps, studentNotes }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['meetings'] });
      onClose();
    },
    onError: (err: unknown) => {
      setSaveError(err instanceof ApiError ? err.message : 'Failed to save notes.');
    }
  });

  const isParticipant = !!user && meeting.attendees.some(
    (a: string) => a === user.name || a === user.email || a === user.uid
  );
  if (!isParticipant) return null;

  const isEditing = !!(meeting.minutes || meeting.nextSteps || meeting.studentNotes);

  return (
    <div className="fixed inset-0 z-50 bg-black/50 backdrop-blur-sm overflow-y-auto">
      <div className="flex min-h-full items-center justify-center p-4">
        <div className="bg-white dark:bg-panel rounded-2xl shadow-2xl w-full max-w-xl max-h-[90vh] flex flex-col overflow-hidden border border-slate-200 dark:border-slate-700">
          <div className="flex justify-between items-center px-6 py-5 border-b border-slate-200 dark:border-slate-700 shrink-0">
            <h3 className="text-xl font-bold dark:text-white">{isEditing ? 'Edit Meeting Notes' : 'Add Meeting Notes'}</h3>
            <button onClick={onClose} className="text-slate-400 hover:text-slate-600 dark:hover:text-white"><X className="w-5 h-5" /></button>
          </div>

          <form
            onSubmit={(e) => { e.preventDefault(); saveNotesMutation.mutate(); }}
            className="flex flex-col flex-1 min-h-0 overflow-hidden"
          >
            <div className="space-y-4 px-6 py-5 flex-1 min-h-0 overflow-y-auto">
              {saveError && (
                <div className="p-3 rounded-lg bg-red-50 dark:bg-red-900/20 border border-red-200 dark:border-red-800 text-sm text-red-700 dark:text-red-400">
                  {saveError}
                </div>
              )}
              <div>
                <label className="block text-sm font-medium mb-1 dark:text-slate-200">Minutes of Meeting</label>
                <textarea rows={5} value={minutes} onChange={e => setMinutes(e.target.value)} placeholder="Summary of discussions..." className="w-full px-4 py-3 rounded-lg border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 dark:text-white focus:ring-2 focus:ring-primary outline-none resize-none"></textarea>
              </div>
              <div>
                <label className="block text-sm font-medium mb-1 dark:text-slate-200">Action Items / Next Steps</label>
                <textarea rows={3} value={nextSteps} onChange={e => setNextSteps(e.target.value)} placeholder="- John to review PR\n- Emily to design..." className="w-full px-4 py-3 rounded-lg border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 dark:text-white focus:ring-2 focus:ring-primary outline-none resize-none"></textarea>
              </div>
              <div>
                <label className="block text-sm font-medium mb-1 dark:text-slate-200">Student Notes / Conclusion</label>
                <textarea rows={3} value={studentNotes} onChange={e => setStudentNotes(e.target.value)} placeholder="Students' notes / conclusion for this meeting..." className="w-full px-4 py-3 rounded-lg border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 dark:text-white focus:ring-2 focus:ring-primary outline-none resize-none"></textarea>
              </div>
            </div>

            <div className="px-6 py-4 border-t border-slate-200 dark:border-slate-700 shrink-0 flex items-center justify-end gap-3">
              <button type="button" onClick={onClose} className="text-sm font-medium text-slate-500 hover:text-slate-700 dark:hover:text-slate-300">Cancel</button>
              <button type="submit" disabled={saveNotesMutation.isPending} className="bg-primary hover:bg-blue-700 disabled:bg-blue-400 text-white px-4 py-2 rounded-lg text-sm font-semibold flex items-center gap-1.5 transition-colors">
                <Save className="w-4 h-4" /> {saveNotesMutation.isPending ? 'Saving...' : 'Save Notes'}
              </button>
            </div>
          </form>
        </div>
      </div>
    </div>
  );
}

export function Meetings() {
  const user = useAuthStore(s => s.user);
  const orgId = user?.orgId || '';
  const isAdmin = user?.role === 'admin';
  const isStudent = user?.role === 'student';
  const queryClient = useQueryClient();

  const [selectedProjectId, setSelectedProjectId] = useState<string>('');
  const [showModal, setShowModal] = useState(false);
  const [editingMeeting, setEditingMeeting] = useState<Meeting | null>(null);
  const [notesMeeting, setNotesMeeting] = useState<Meeting | null>(null);
  const [formError, setFormError] = useState('');

  // Form State
  const [mTitle, setMTitle] = useState('');
  const [mDate, setMDate] = useState('');
  const [mLink, setMLink] = useState('');
  const [mStatus, setMStatus] = useState<'Scheduled' | 'Completed' | 'Cancelled'>('Scheduled');
  const [mMinutes, setMMinutes] = useState('');
  const [mNextSteps, setMNextSteps] = useState('');
  const [mStudentNotes, setMStudentNotes] = useState('');

  // 1. Fetch assigned projects (backend handles scoping)
  const { data: rawProjects, isLoading: projectsLoading } = useQuery({
    queryKey: ['projects', orgId],
    queryFn: () => orgId ? api.getProjectsByOrg(orgId) : api.getProjects(),
    enabled: !!orgId || isAdmin
  });

  const projects = rawProjects || [];

  if (projects.length > 0 && !selectedProjectId) {
    setSelectedProjectId(projects[0].id);
  }

  // 2. Fetch meetings
  const { data: meetings, isLoading: meetingsLoading } = useQuery({
    queryKey: ['meetings', selectedProjectId],
    queryFn: () => api.getMeetingsByProject(selectedProjectId),
    enabled: !!selectedProjectId
  });

  // 3. Mutations
  const createMeetingMutation = useMutation({
    mutationFn: (m: Omit<Meeting, 'id'>) => api.createMeeting(m),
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
    } else {
      setEditingMeeting(null);
      setMTitle('');
      setMDate('');
      setMLink('');
      setMStatus('Scheduled');
      setMMinutes('');
      setMNextSteps('');
      setMStudentNotes('');
    }
    setShowModal(true);
    setFormError('');
  };

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedProjectId) return;

    if (editingMeeting) {
      updateMeetingMutation.mutate({
        id: editingMeeting.id,
        data: {
          title: mTitle,
          date: mDate,
          link: mLink,
          status: mStatus,
          minutes: mMinutes,
          nextSteps: mNextSteps,
          studentNotes: mStudentNotes,
        }
      });
    } else {
      createMeetingMutation.mutate({
        orgId,
        projectId: selectedProjectId,
        title: mTitle,
        date: mDate,
        link: mLink,
        status: mStatus,
        attendees: user?.uid ? [user.uid] : [],
        minutes: mMinutes,
        nextSteps: mNextSteps
      });
    }
  };

  if (projectsLoading) {
    return <div className="flex justify-center items-center h-full"><div className="w-8 h-8 border-4 border-primary border-t-transparent rounded-full animate-spin"></div></div>;
  }

  const upcomingMeetings = meetings?.filter(m => m.status === 'Scheduled').sort((a, b) => new Date(a.date).getTime() - new Date(b.date).getTime()) || [];
  const pastMeetings = meetings?.filter(m => m.status !== 'Scheduled').sort((a, b) => new Date(b.date).getTime() - new Date(a.date).getTime()) || [];

  return (
    <div className="h-full flex flex-col animate-fade-in max-w-5xl mx-auto space-y-6">
      <div className="flex flex-col sm:flex-row justify-between items-start sm:items-center gap-4 bg-white dark:bg-panel p-6 rounded-2xl border border-slate-200 dark:border-slate-800 shadow-sm">
        <div>
          <h2 className="text-2xl font-bold dark:text-white">Meetings & Minutes</h2>
          <p className="text-sm text-slate-500 mt-1">Schedule syncs and log Minutes of Meeting (MoM).</p>
        </div>
        <div className="flex items-center gap-4 w-full sm:w-auto">
          <select 
            value={selectedProjectId} 
            onChange={(e) => setSelectedProjectId(e.target.value)}
            className="px-4 py-2 bg-slate-50 dark:bg-slate-900 border border-slate-200 dark:border-slate-700 rounded-lg text-sm font-medium focus:ring-2 focus:ring-primary outline-none flex-1 sm:flex-none dark:text-white"
          >
            {projects.length === 0 && <option value="">No projects assigned</option>}
            {projects.map(p => (
              <option key={p.id} value={p.id}>{p.project_name}</option>
            ))}
          </select>
          {!isStudent && (
            <button 
              onClick={() => handleOpenModal()}
              disabled={!selectedProjectId}
              className="bg-primary hover:bg-blue-700 disabled:bg-slate-300 text-white px-4 py-2 rounded-lg text-sm font-semibold flex items-center gap-2 transition-colors whitespace-nowrap"
            >
              <Plus className="w-4 h-4" /> New Meeting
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
              </div>
            ) : (
              upcomingMeetings.map(m => (
                <div key={m.id} className="bg-white dark:bg-panel p-5 rounded-2xl border border-blue-200 dark:border-blue-900/50 shadow-sm shadow-blue-900/5 relative overflow-hidden group">
                  <div className="absolute top-0 left-0 w-1.5 h-full bg-blue-500"></div>
                  <div className="flex justify-between items-start mb-2">
                    <h4 className="font-bold text-slate-900 dark:text-white">{m.title}</h4>
                    {!isStudent && <button onClick={() => handleOpenModal(m)} className="text-slate-400 hover:text-primary"><Edit3 className="w-4 h-4" /></button>}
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
              pastMeetings.map(m => (
                <div key={m.id} className="bg-white dark:bg-panel p-6 rounded-2xl border border-slate-200 dark:border-slate-800 shadow-sm">
                  <div className="flex justify-between items-start mb-4 pb-4 border-b border-slate-100 dark:border-slate-800/50">
                    <div>
                      <h4 className="font-bold text-lg text-slate-900 dark:text-slate-100">{m.title}</h4>
                      <p className="text-sm text-slate-500">{new Date(m.date).toLocaleDateString()}</p>
                    </div>
                    <div className="flex items-center gap-3">
                      <span className={`px-2.5 py-1 rounded-full text-xs font-bold uppercase tracking-wider ${
                        m.status === 'Completed' ? 'bg-green-100 text-green-700 dark:bg-green-900/30 dark:text-green-400' : 'bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-400'
                      }`}>
                        {m.status}
                      </span>
                      {!isStudent && <button onClick={() => handleOpenModal(m)} className="text-slate-400 hover:text-primary"><Edit3 className="w-4 h-4" /></button>}
                    </div>
                  </div>
                  
                  <div className="space-y-4">
                    <div>
                      <h5 className="text-xs font-bold text-slate-400 uppercase tracking-wider mb-2">Discussion Minutes</h5>
                      <p className="text-sm text-slate-700 dark:text-slate-300 leading-relaxed whitespace-pre-wrap">{m.minutes || 'No minutes recorded.'}</p>
                    </div>
                    
                    {m.nextSteps && (
                      <div className="bg-blue-50/50 dark:bg-blue-900/10 p-4 rounded-xl border border-blue-100 dark:border-blue-900/20">
                        <h5 className="text-xs font-bold text-blue-500 uppercase tracking-wider mb-2 flex items-center gap-1">
                          <ArrowRightCircle className="w-3.5 h-3.5" /> Action Items / Next Steps
                        </h5>
                        <p className="text-sm text-blue-800 dark:text-blue-300 font-medium whitespace-pre-wrap">{m.nextSteps}</p>
                      </div>
                    )}
                  </div>

                  <MeetingNotesButton meeting={m} onOpen={setNotesMeeting} />
                  {m.status === 'Completed' && <NotesPanel meeting={m} />}
                  {isStudent && <StudentNotesPanel meeting={m} />}
                </div>
              ))
            )}
          </div>

        </div>
      )}

      {/* Modal */}
      {showModal && (
        <div className="fixed inset-0 z-50 bg-black/50 backdrop-blur-sm overflow-y-auto">
          <div className="flex min-h-full items-center justify-center p-4">
            <div className="bg-white dark:bg-panel rounded-2xl shadow-2xl w-full max-w-xl max-h-[90vh] flex flex-col overflow-hidden border border-slate-200 dark:border-slate-700">
              <div className="flex justify-between items-center px-6 py-5 border-b border-slate-200 dark:border-slate-700 shrink-0">
                <h3 className="text-xl font-bold dark:text-white">{editingMeeting ? 'Edit Meeting & MoM' : 'Schedule Meeting'}</h3>
                <button onClick={() => setShowModal(false)} className="text-slate-400 hover:text-slate-600 dark:hover:text-white"><X className="w-5 h-5" /></button>
              </div>

              <form onSubmit={handleSubmit} className="flex flex-col flex-1 min-h-0 overflow-hidden">
                <div className="space-y-4 px-6 py-5 flex-1 min-h-0 overflow-y-auto">
                  {formError && (
                    <div className="p-3 rounded-lg bg-red-50 dark:bg-red-900/20 border border-red-200 dark:border-red-800 text-sm text-red-700 dark:text-red-400">
                      {formError}
                    </div>
                  )}
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                    <div>
                      <label className="block text-sm font-medium mb-1 dark:text-slate-200">Title</label>
                      <input type="text" value={mTitle} onChange={e => setMTitle(e.target.value)} required className="w-full px-4 py-2 rounded-lg border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 dark:text-white focus:ring-2 focus:ring-primary outline-none" />
                    </div>
                    <div>
                      <label className="block text-sm font-medium mb-1 dark:text-slate-200">Date & Time</label>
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

                  <div className="space-y-4 pt-4 border-t border-slate-200 dark:border-slate-700">
                    <div className="flex items-center justify-between">
                      <h4 className="text-xs font-bold text-slate-400 uppercase tracking-wider">Meeting Notes</h4>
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

      {notesMeeting && <MeetingNotesModal meeting={notesMeeting} onClose={() => setNotesMeeting(null)} />}
    </div>
  );
}
