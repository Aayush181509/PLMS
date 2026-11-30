import { useEffect, type ReactNode } from 'react';
import { BrowserRouter, Routes, Route, Navigate } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { ApiError } from './api/client';
import { AppLayout } from './components/layout/AppLayout';
import { Login } from './pages/Login';
import { AcceptInvite } from './pages/AcceptInvite';
import { SetPassword } from './pages/SetPassword';
import { ResetPassword } from './pages/ResetPassword';
import { Settings } from './pages/Settings';
import { Dashboard } from './pages/Dashboard';
import { Kanban } from './pages/Kanban';
import { Logs } from './pages/Logs';
import { Meetings } from './pages/Meetings';
import { Users } from './pages/Users';
import { Templates } from './pages/Templates';
import { Reports } from './pages/Reports';
import { Organizations } from './pages/Organizations';
import { AdminUsers } from './pages/AdminUsers';
import { RolePermissions } from './pages/admin/RolePermissions';
import { UserPermissions } from './pages/admin/UserPermissions';
import { Projects } from './pages/Projects';
import { MentorMilestones } from './pages/MentorMilestones';
import { Classrooms } from './pages/Classrooms';
import { useAuthStore, setQueryClient } from './store/authStore';

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      retry: (failureCount, error) => {
        if (error instanceof ApiError && (error.status === 401 || error.status === 403)) return false;
        return failureCount < 3;
      },
    },
  },
});
setQueryClient(queryClient);

function RequireRole({ roles, children }: { roles: string[]; children: ReactNode }) {
  const user = useAuthStore((state) => state.user);
  if (!user || !roles.includes(user.role)) {
    return <Navigate to="/" replace />;
  }
  return <>{children}</>;
}

function App() {
  const initAuth = useAuthStore((state) => state.initAuth);
  
  useEffect(() => {
    initAuth();
  }, [initAuth]);

  return (
    <QueryClientProvider client={queryClient}>
      <BrowserRouter>
<Routes>
          <Route path="/login" element={<Login />} />
          <Route path="/accept-invite" element={<AcceptInvite />} />
          <Route path="/set-password" element={<SetPassword />} />
          <Route path="/reset-password" element={<ResetPassword />} />
          
          <Route element={<AppLayout />}>
            <Route path="/" element={<Dashboard />} />
            <Route path="/classrooms" element={<Classrooms />} />
            <Route path="/projects" element={<Projects />} />
            <Route path="/milestones" element={<MentorMilestones />} />
            <Route path="/kanban" element={<Kanban />} />
            <Route path="/logs" element={<Logs />} />
            <Route path="/meetings" element={<Meetings />} />
            <Route path="/organizations" element={<RequireRole roles={['admin']}><Organizations /></RequireRole>} />
            <Route path="/admin/users" element={<RequireRole roles={['admin']}><AdminUsers /></RequireRole>} />
            <Route path="/admin/roles" element={<RequireRole roles={['admin']}><RolePermissions /></RequireRole>} />
            <Route path="/admin/user-permissions" element={<RequireRole roles={['admin']}><UserPermissions /></RequireRole>} />
            <Route path="/users" element={<RequireRole roles={['admin', 'organization']}><Users /></RequireRole>} />
            <Route path="/templates" element={<Templates />} />
            <Route path="/reports" element={<Reports />} />
            <Route path="/settings" element={<Settings />} />
          </Route>

          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </BrowserRouter>
    </QueryClientProvider>
  );
}

export default App;
