import { useQuery } from '@tanstack/react-query';
import { api } from '../lib/api';
import { useAuthStore } from '../store/authStore';
import { useOrganizations } from '../hooks/useOrganizations';
import { Folder, Clock, CheckCircle, Building2 } from 'lucide-react';

export function Dashboard() {
  const user = useAuthStore(s => s.user);
  const isAdmin = user?.role === 'admin';
  const orgId = user?.orgId;

  // Admins see all projects; org/mentor/student see only their tenant's projects
  const { data: rawProjects, isLoading, error } = useQuery({
    queryKey: ['projects', orgId ?? 'all'],
    queryFn: () => orgId ? api.getProjectsByOrg(orgId) : api.getProjects()
  });

  // Admin: fetch all orgs for stats (shared source of truth)
  const { organizations } = useOrganizations(isAdmin);

  // Org/Faculty: fetch classrooms for stats
  const { data: classrooms } = useQuery({
    queryKey: ['classrooms', orgId],
    queryFn: () => api.getClassroomsByOrg(orgId!),
    enabled: !!orgId && (user?.role === 'organization' || user?.role === 'faculty')
  });

  const totalClassrooms = classrooms?.length || 0;
  const totalStudents = classrooms?.reduce((acc, c) => acc + (c.students?.length || 0), 0) || 0;

  // Backend already scopes projects by role
  const projects = rawProjects || [];

  if (isLoading) {
    return (
      <div className="flex h-full items-center justify-center">
        <div className="w-8 h-8 border-4 border-primary border-t-transparent rounded-full animate-spin"></div>
      </div>
    );
  }

  if (error) {
    return (
      <div className="flex h-full items-center justify-center">
        <div className="text-center">
          <p className="text-red-500 font-medium">Error loading projects</p>
          <p className="text-sm text-slate-500 mt-1">{(error as Error).message}</p>
        </div>
      </div>
    );
  }

  const activeProjects = projects?.length || 0;
  const pendingOrgs = organizations?.filter(o => !o.isVerified).length || 0;
  const verifiedOrgs = organizations?.filter(o => o.isVerified).length || 0;

  return (
    <div className="space-y-6 animate-fade-in">
      <div className="flex justify-between items-center mb-6">
        <div>
          <h2 className="text-2xl font-bold dark:text-white">Dashboard Overview</h2>
          <p className="text-sm text-slate-500">
            {isAdmin ? 'Super Admin · All tenants' : `${user?.name} · ${user?.role}`}
          </p>
        </div>

      </div>

      {/* Stats Row */}
      <div className="grid grid-cols-1 md:grid-cols-3 gap-6">
        <div className="bg-white dark:bg-panel p-6 rounded-xl border border-slate-200 dark:border-slate-800 shadow-sm">
          <div className="flex justify-between items-start">
            <div>
              <p className="text-sm text-slate-500 font-medium">Active Projects</p>
              <h3 className="text-3xl font-bold mt-2 dark:text-white">{activeProjects}</h3>
            </div>
            <div className="p-3 bg-blue-50 dark:bg-blue-900/20 rounded-lg text-primary">
              <Folder className="w-6 h-6" />
            </div>
          </div>
        </div>

        {isAdmin ? (
          <>
            <div className="bg-white dark:bg-panel p-6 rounded-xl border border-slate-200 dark:border-slate-800 shadow-sm">
              <div className="flex justify-between items-start">
                <div>
                  <p className="text-sm text-slate-500 font-medium">Verified Orgs</p>
                  <h3 className="text-3xl font-bold mt-2 dark:text-white">{verifiedOrgs}</h3>
                </div>
                <div className="p-3 bg-emerald-50 dark:bg-emerald-900/20 rounded-lg text-emerald-500">
                  <Building2 className="w-6 h-6" />
                </div>
              </div>
            </div>
            <div className="bg-white dark:bg-panel p-6 rounded-xl border border-slate-200 dark:border-slate-800 shadow-sm">
              <div className="flex justify-between items-start">
                <div>
                  <p className="text-sm text-slate-500 font-medium">Pending Approval</p>
                  <h3 className="text-3xl font-bold mt-2 dark:text-white">{pendingOrgs}</h3>
                  {pendingOrgs > 0 && (
                    <p className="text-xs text-orange-500 mt-1 font-medium">Action required</p>
                  )}
                </div>
                <div className="p-3 bg-orange-50 dark:bg-orange-900/20 rounded-lg text-orange-500">
                  <Clock className="w-6 h-6" />
                </div>
              </div>
            </div>
          </>
        ) : (
          <>
            {user?.role === 'organization' ? (
              <>
                <div className="bg-white dark:bg-panel p-6 rounded-xl border border-slate-200 dark:border-slate-800 shadow-sm">
                  <div className="flex justify-between items-start">
                    <div>
                      <p className="text-sm text-slate-500 font-medium">Active Classrooms</p>
                      <h3 className="text-3xl font-bold mt-2 dark:text-white">{totalClassrooms}</h3>
                    </div>
                    <div className="p-3 bg-indigo-50 dark:bg-indigo-900/20 rounded-lg text-indigo-500">
                      <Building2 className="w-6 h-6" />
                    </div>
                  </div>
                </div>
                <div className="bg-white dark:bg-panel p-6 rounded-xl border border-slate-200 dark:border-slate-800 shadow-sm">
                  <div className="flex justify-between items-start">
                    <div>
                      <p className="text-sm text-slate-500 font-medium">Enrolled Students</p>
                      <h3 className="text-3xl font-bold mt-2 dark:text-white">{totalStudents}</h3>
                    </div>
                    <div className="p-3 bg-purple-50 dark:bg-purple-900/20 rounded-lg text-purple-500">
                      <CheckCircle className="w-6 h-6" />
                    </div>
                  </div>
                </div>
              </>
            ) : (
              <>
                <div className="bg-white dark:bg-panel p-6 rounded-xl border border-slate-200 dark:border-slate-800 shadow-sm">
                  <div className="flex justify-between items-start">
                    <div>
                      <p className="text-sm text-slate-500 font-medium">Pending Tasks</p>
                      <h3 className="text-3xl font-bold mt-2 dark:text-white">--</h3>
                    </div>
                    <div className="p-3 bg-orange-50 dark:bg-orange-900/20 rounded-lg text-orange-500">
                      <Clock className="w-6 h-6" />
                    </div>
                  </div>
                </div>
                <div className="bg-white dark:bg-panel p-6 rounded-xl border border-slate-200 dark:border-slate-800 shadow-sm">
                  <div className="flex justify-between items-start">
                    <div>
                      <p className="text-sm text-slate-500 font-medium">Reviews Due</p>
                      <h3 className="text-3xl font-bold mt-2 dark:text-white">--</h3>
                    </div>
                    <div className="p-3 bg-purple-50 dark:bg-purple-900/20 rounded-lg text-purple-500">
                      <CheckCircle className="w-6 h-6" />
                    </div>
                  </div>
                </div>
              </>
            )}
          </>
        )}
      </div>

      {/* Projects Table */}
      <div className="bg-white dark:bg-panel rounded-xl border border-slate-200 dark:border-slate-800 shadow-sm overflow-hidden">
        <div className="px-6 py-4 border-b border-slate-200 dark:border-slate-800">
          <h3 className="font-semibold text-lg dark:text-white">
            {isAdmin ? 'All Projects (Platform-wide)' : 'My Projects'}
          </h3>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead className="bg-slate-50 dark:bg-slate-800/50 text-slate-500 border-b border-slate-200 dark:border-slate-800">
              <tr>
                <th className="px-6 py-3 font-medium">Project Title</th>
                {isAdmin && <th className="px-6 py-3 font-medium">Org ID</th>}
                <th className="px-6 py-3 font-medium">Phase</th>
                <th className="px-6 py-3 font-medium">Progress</th>
                <th className="px-6 py-3 font-medium">Due Date</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-200 dark:divide-slate-800">
              {!projects || projects.length === 0 ? (
                <tr>
                  <td colSpan={isAdmin ? 5 : 4} className="px-6 py-8 text-center text-slate-500">
                    No projects found.
                  </td>
                </tr>
              ) : (
                projects.map(p => (
                  <tr key={p.id} className="hover:bg-slate-50 dark:hover:bg-slate-800/30 transition-colors">
                    <td className="px-6 py-4 font-medium text-slate-900 dark:text-slate-100">{p.title}</td>
                    {isAdmin && (
                      <td className="px-6 py-4">
                        <code className="text-xs bg-slate-100 dark:bg-slate-800 px-2 py-1 rounded">{p.orgId}</code>
                      </td>
                    )}
                    <td className="px-6 py-4">
                      <span className={`px-2.5 py-1 rounded-full text-xs font-medium capitalize border ${
                        p.status === 'Completed' ? 'bg-emerald-50 text-emerald-600 dark:bg-emerald-900/30 dark:text-emerald-400 border-emerald-200 dark:border-emerald-800' :
                        p.status === 'In Progress' ? 'bg-blue-50 text-blue-600 dark:bg-blue-900/30 dark:text-blue-400 border-blue-200 dark:border-blue-800' :
                        p.status === 'On Hold' ? 'bg-amber-50 text-amber-600 dark:bg-amber-900/30 dark:text-amber-400 border-amber-200 dark:border-amber-800' :
                        p.status === 'Cancelled' ? 'bg-red-50 text-red-600 dark:bg-red-900/30 dark:text-red-400 border-red-200 dark:border-red-800' :
                        p.status === 'Archived' ? 'bg-slate-100 text-slate-500 dark:bg-slate-700 dark:text-slate-400 border-slate-200 dark:border-slate-600' :
                        'bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300 border-slate-200 dark:border-slate-700'
                      }`}>
                        {p.status}
                      </span>
                    </td>
                    <td className="px-6 py-4">
                      <div className="flex items-center gap-2">
                        <div className="w-full bg-slate-200 dark:bg-slate-700 rounded-full h-2 max-w-[100px]">
                          <div className="bg-primary h-2 rounded-full" style={{ width: `${p.progress}%` }}></div>
                        </div>
                        <span className="text-xs text-slate-500">{p.progress}%</span>
                      </div>
                    </td>
                    <td className="px-6 py-4 text-slate-500">{p.dueDate}</td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
