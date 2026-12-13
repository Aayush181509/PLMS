import React, { useState } from 'react';
import { Navigate, Outlet, NavLink, useLocation } from 'react-router-dom';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { useAuthStore } from '../../store/authStore';
import { api } from '../../lib/api';
import { gitlabPublicUrl } from '../../lib/gitlab';
import { LayoutDashboard, FolderKanban, KanbanSquare, Users, Copy, BarChart3, LogOut, Layers, Moon, Sun, Bell, Building2, CheckCircle2, AlertCircle, Target, Shield, Key, Menu, X, Settings as SettingsIcon, GitBranch, ExternalLink } from 'lucide-react';
import { clsx } from 'clsx';
import { twMerge } from 'tailwind-merge';

export function cn(...inputs: (string | undefined | null | false)[]) {
  return twMerge(clsx(inputs));
}

function NotificationBell({ userId }: { userId: string }) {
  const [isOpen, setIsOpen] = useState(false);
  const queryClient = useQueryClient();
  
  const { data: notifications } = useQuery({
    queryKey: ['notifications', userId],
    queryFn: () => api.getNotifications(userId),
    refetchInterval: 10000 // poll every 10s
  });

  const markRead = useMutation({
    mutationFn: (id: string) => api.markNotificationRead(id),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['notifications'] })
  });

  const sorted = notifications?.sort((a, b) => new Date(b.timestamp).getTime() - new Date(a.timestamp).getTime()) || [];
  const unreadCount = sorted.filter(n => !n.read).length;

  return (
    <div className="relative">
      <button onClick={() => setIsOpen(!isOpen)} className="p-2 rounded-full hover:bg-slate-100 dark:hover:bg-slate-800 transition-colors relative">
        <Bell className="w-5 h-5" />
        {unreadCount > 0 && <span className="absolute top-1 right-1 w-2 h-2 bg-red-500 rounded-full animate-pulse"></span>}
      </button>
      
      {isOpen && (
        <>
          <div className="fixed inset-0 z-40" onClick={() => setIsOpen(false)}></div>
          <div className="absolute right-0 mt-2 w-80 bg-white dark:bg-slate-800 rounded-xl shadow-xl border border-slate-200 dark:border-slate-700 z-50 overflow-hidden">
            <div className="p-3 border-b border-slate-100 dark:border-slate-700 flex justify-between items-center bg-slate-50 dark:bg-slate-900/50">
              <h3 className="font-bold text-sm dark:text-white">Notifications</h3>
              <span className="text-xs bg-slate-200 dark:bg-slate-700 px-2 py-0.5 rounded-full dark:text-slate-300">{unreadCount} New</span>
            </div>
            <div className="max-h-96 overflow-y-auto">
              {sorted.length === 0 ? (
                <div className="p-8 text-center text-slate-500 text-sm">You're all caught up!</div>
              ) : (
                sorted.map(n => (
                  <div key={n.id} onClick={() => !n.read && markRead.mutate(n.id)} className={`p-4 border-b border-slate-50 dark:border-slate-700/50 hover:bg-slate-50 dark:hover:bg-slate-700/50 cursor-pointer transition-colors flex gap-3 ${!n.read ? 'bg-blue-50/30 dark:bg-blue-900/10' : ''}`}>
                    <div className={`mt-0.5 ${n.type === 'alert' ? 'text-red-500' : n.type === 'success' ? 'text-green-500' : 'text-blue-500'}`}>
                      {n.type === 'alert' || n.type === 'warning' ? <AlertCircle className="w-5 h-5" /> : <CheckCircle2 className="w-5 h-5" />}
                    </div>
                    <div>
                      <h4 className={`text-sm font-semibold dark:text-white ${!n.read ? 'text-slate-900' : 'text-slate-600'}`}>{n.title}</h4>
                      <p className="text-xs text-slate-500 mt-1">{n.message}</p>
                      <p className="text-[10px] text-slate-400 mt-2 font-medium">{new Date(n.timestamp).toLocaleString()}</p>
                    </div>
                  </div>
                ))
              )}
            </div>
          </div>
        </>
      )}
    </div>
  );
}

const ALL_LINKS = [
  { id: 'dashboard', path: '/', icon: LayoutDashboard, label: 'Dashboard', roles: ['admin', 'organization', 'mentor', 'student', 'faculty'] },
  { id: 'classrooms', path: '/classrooms', icon: Building2, label: 'Classrooms', roles: ['admin', 'organization', 'faculty', 'student'] },
  { id: 'projects', path: '/projects', icon: FolderKanban, label: 'My Projects', roles: ['admin', 'organization', 'mentor', 'student', 'faculty'] },
  { id: 'milestones', path: '/milestones', icon: Target, label: 'Milestones', roles: ['mentor', 'faculty'] },
  { id: 'kanban', path: '/kanban', icon: KanbanSquare, label: 'Tasks Board', roles: ['student', 'mentor', 'faculty'] },
  { id: 'meetings', path: '/meetings', icon: Users, label: 'Meetings (MoM)', roles: ['organization', 'mentor', 'student', 'faculty'] },
  { id: 'orgs', path: '/organizations', icon: Building2, label: 'Organizations', roles: ['admin'] },
  { id: 'admin-users', path: '/admin/users', icon: Users, label: 'All Users', roles: ['admin'] },
  { id: 'admin-roles', path: '/admin/roles', icon: Shield, label: 'Role Permissions', roles: ['admin'] },
  { id: 'admin-user-perms', path: '/admin/user-permissions', icon: Key, label: 'User Permissions', roles: ['admin'] },
  { id: 'users', path: '/users', icon: Users, label: 'Manage Members', roles: ['admin', 'organization'] },
  { id: 'templates', path: '/templates', icon: Copy, label: 'Project Templates', roles: ['admin'] },
  { id: 'reports', path: '/reports', icon: BarChart3, label: 'Analytics', roles: ['admin', 'organization', 'mentor', 'faculty'] },
  { id: 'settings', path: '/settings', icon: SettingsIcon, label: 'Settings', roles: ['admin', 'organization', 'mentor', 'student', 'faculty'] }
];

export function AppLayout() {
  const { user, isAuthenticated, logout, isLoading } = useAuthStore();
  const location = useLocation();
  const [isDark, setIsDark] = React.useState(false);
  const [sidebarOpen, setSidebarOpen] = React.useState(false);

  React.useEffect(() => {
    if (isDark) {
      document.documentElement.classList.add('dark');
    } else {
      document.documentElement.classList.remove('dark');
    }
  }, [isDark]);

  if (isLoading) {
    return <div className="h-screen w-screen flex items-center justify-center bg-light dark:bg-darker">
      <div className="w-8 h-8 border-4 border-primary border-t-transparent rounded-full animate-spin"></div>
    </div>;
  }

  if (!isAuthenticated || !user) {
    return <Navigate to="/login" replace />;
  }

  const allowedLinks = ALL_LINKS.filter(link => link.roles.includes(user.role));
  
  const currentLink = allowedLinks.find(l => l.path === location.pathname) || { label: 'Dashboard' };

  const sidebarContent = (
    <>
      <div className="h-16 flex items-center justify-between px-6 border-b border-slate-200 dark:border-slate-800">
        <h2 className="text-xl font-bold text-primary flex items-center gap-2">
          <Layers className="w-6 h-6" /> PLMS
        </h2>
        <button onClick={() => setSidebarOpen(false)} className="md:hidden p-2 rounded-lg text-slate-500 hover:bg-slate-100 dark:hover:bg-slate-800 transition-colors" aria-label="Close menu">
          <X className="w-5 h-5" />
        </button>
      </div>
      
      <nav className="flex-1 overflow-y-auto py-4 px-3 space-y-1">
        {allowedLinks.map(link => {
          const Icon = link.icon;
          
          // Dynamic label renaming based on role
          let label = link.label;
          if ((user?.role === 'organization' || user?.role === 'admin') && link.id === 'projects') {
            label = 'All Projects';
          }
          if ((user?.role === 'organization' || user?.role === 'admin') && link.id === 'classrooms') {
            label = 'All Classrooms';
          }

          return (
            <NavLink
              key={link.id}
              to={link.path}
              onClick={() => setSidebarOpen(false)}
              className={({ isActive }) => cn(
                "w-full flex items-center gap-3 px-4 py-2.5 rounded-lg text-sm font-medium transition-colors",
                isActive 
                  ? "bg-primary/10 text-primary" 
                  : "text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800"
              )}
            >
              <Icon className="w-5 h-5" />
              {label}
            </NavLink>
          );
        })}
        {gitlabPublicUrl && (
          <a
            href={gitlabPublicUrl}
            target="_blank"
            rel="noopener noreferrer"
            onClick={() => setSidebarOpen(false)}
            className="w-full flex items-center gap-3 px-4 py-2.5 rounded-lg text-sm font-medium transition-colors text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800"
          >
            <GitBranch className="w-5 h-5" />
            <span className="flex-1">Open GitLab</span>
            <ExternalLink className="w-3.5 h-3.5 opacity-60" />
          </a>
        )}
      </nav>
      
      <div className="p-4 border-t border-slate-200 dark:border-slate-800">
        <div className="flex items-center gap-3 mb-4">
          <div className="w-10 h-10 rounded-full bg-gradient-to-tr from-primary to-blue-400 flex items-center justify-center text-white font-bold">
            {user.name.charAt(0)}
          </div>
          <div>
            <p className="text-sm font-medium dark:text-white">{user.name}</p>
            <p className="text-xs text-slate-500 dark:text-slate-400 capitalize">{user.role}</p>
          </div>
        </div>
        <button 
          onClick={logout}
          className="w-full flex items-center justify-center gap-2 px-4 py-2 text-sm text-red-600 hover:bg-red-50 dark:hover:bg-red-900/20 rounded-lg transition-colors"
        >
          <LogOut className="w-4 h-4" />
          Sign Out
        </button>
      </div>
    </>
  );

  return (
    <div className="flex h-screen overflow-hidden bg-light dark:bg-darker">
      {/* Sidebar (desktop, always visible) */}
      <aside className="hidden md:flex w-64 bg-white dark:bg-panel border-r border-slate-200 dark:border-slate-800 flex-col transition-all duration-300">
        {sidebarContent}
      </aside>

      {/* Mobile drawer */}
      {sidebarOpen && (
        <div className="fixed inset-0 z-50 md:hidden">
          <div className="absolute inset-0 bg-black/50 animate-fade-in" onClick={() => setSidebarOpen(false)} />
          <aside className="fixed inset-y-0 left-0 w-64 bg-white dark:bg-panel border-r border-slate-200 dark:border-slate-800 flex flex-col animate-slide-in z-10">
            {sidebarContent}
          </aside>
        </div>
      )}

      {/* Main Content Area */}
      <main className="flex-1 flex flex-col h-full overflow-hidden relative">
        <header className="h-16 bg-white/80 dark:bg-panel/80 backdrop-blur-md border-b border-slate-200 dark:border-slate-800 flex items-center justify-between px-6 z-10">
          <div className="flex items-center gap-3 min-w-0">
            <button 
              onClick={() => setSidebarOpen(true)} 
              className="md:hidden p-2 rounded-lg hover:bg-slate-100 dark:hover:bg-slate-800 transition-colors" 
              aria-label="Open menu"
            >
              <Menu className="w-5 h-5" />
            </button>
            <h1 className="text-xl font-semibold dark:text-white truncate">{currentLink.label}</h1>
          </div>
          
          <div className="flex items-center gap-4 text-slate-600 dark:text-slate-300">
            <NotificationBell userId={user.uid || user.email} />
            <button 
              onClick={() => setIsDark(!isDark)}
              className="p-2 rounded-full hover:bg-slate-100 dark:hover:bg-slate-800 transition-colors"
            >
              {isDark ? <Sun className="w-5 h-5" /> : <Moon className="w-5 h-5" />}
            </button>
          </div>
        </header>

        <div className="flex-1 overflow-y-auto p-6 bg-slate-50 dark:bg-darker relative">
          <Outlet />
        </div>
      </main>
    </div>
  );
}
