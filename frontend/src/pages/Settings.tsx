import { useState, useEffect } from 'react';
import { useAuthStore } from '../store/authStore';
import { changePassword } from '../api/auth';
import { api } from '../lib/api';
import { ApiError } from '../api/client';
import { PasswordInput } from '../components/ui/PasswordInput';
import { validatePassword } from '../lib/validation';
import { KeyRound, Shield, AlertCircle, CheckCircle2, User, Mail, ShieldCheck, GitBranch, Link2, Loader2, Copy, Key, Terminal, ExternalLink } from 'lucide-react';

export function Settings() {
  const { user, logout } = useAuthStore();

  const [currentPassword, setCurrentPassword] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');

  const [error, setError] = useState('');
  const [success, setSuccess] = useState('');
  const [loading, setLoading] = useState(false);

  // GitLab account state
  const [gitlabLoading, setGitlabLoading] = useState(false);
  const [gitlabError, setGitlabError] = useState('');
  const [gitlabSuccess, setGitlabSuccess] = useState('');

  // One-time secret display states
  const [showGitToken, setShowGitToken] = useState(false);
  const [gitToken, setGitToken] = useState('');
  const [showGitPassword, setShowGitPassword] = useState(false);
  const [gitPassword, setGitPassword] = useState('');
  const [copied, setCopied] = useState<string | null>(null);

  useEffect(() => {
    // Auto-hide success/error messages after 5 seconds
    if (gitlabSuccess || gitlabError) {
      const timer = setTimeout(() => {
        setGitlabSuccess('');
        setGitlabError('');
      }, 5000);
      return () => clearTimeout(timer);
    }
  }, [gitlabSuccess, gitlabError]);

  const handleChangePassword = async (e: React.FormEvent) => {
    e.preventDefault();
    setError('');
    setSuccess('');

    const validationError = validatePassword(newPassword);
    if (validationError) {
      setError(validationError);
      return;
    }

    if (newPassword !== confirmPassword) {
      setError('New passwords do not match.');
      return;
    }

    setLoading(true);

    try {
      await changePassword(currentPassword, newPassword);
      setSuccess('Password changed successfully! All existing sessions have been revoked. Redirecting to login...');
      setCurrentPassword('');
      setNewPassword('');
      setConfirmPassword('');

      setTimeout(() => {
        logout();
      }, 2000);
    } catch (err: unknown) {
      if (err instanceof ApiError) {
        setError(err.message || 'Failed to change password.');
      } else {
        setError('An unexpected error occurred while changing password.');
      }
    } finally {
      setLoading(false);
    }
  };

  const handleCreateGitToken = async () => {
    setGitlabError('');
    setGitlabSuccess('');
    setGitlabLoading(true);
    try {
      const { token, warning } = await api.createGitlabToken();
      setGitToken(token);
      setGitlabSuccess(warning);
      setShowGitToken(true);
    } catch (err: any) {
      setGitlabError(err.message || 'Failed to create Git token.');
    } finally {
      setGitlabLoading(false);
    }
  };

  const handleResetGitlabPassword = async () => {
    setGitlabError('');
    setGitlabSuccess('');
    setGitlabLoading(true);
    try {
      const { password, warning } = await api.resetGitlabPassword();
      setGitPassword(password);
      setGitlabSuccess(warning);
      setShowGitPassword(true);
    } catch (err: any) {
      setGitlabError(err.message || 'Failed to reset GitLab password.');
    } finally {
      setGitlabLoading(false);
    }
  };

  const handleCopy = (value: string, label: string) => {
    navigator.clipboard.writeText(value);
    setCopied(label);
    setTimeout(() => setCopied(null), 2000);
  };

  const getGitlabPublicUrl = () => {
    return (import.meta.env.VITE_GITLAB_PUBLIC_URL || 'http://localhost:8929').replace(/\/+$/, '');
  };

  return (
    <div className="max-w-4xl mx-auto space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-slate-900 dark:text-white">Account Settings</h1>
        <p className="text-slate-500 dark:text-slate-400 text-sm">
          Manage your account credentials and security preferences.
        </p>
      </div>

      {/* Account Info Summary Card */}
      <div className="bg-white dark:bg-panel p-6 rounded-xl border border-slate-200 dark:border-slate-800 shadow-sm">
        <h2 className="text-lg font-semibold text-slate-900 dark:text-white mb-4 flex items-center gap-2">
          <User className="w-5 h-5 text-primary" /> Profile Overview
        </h2>
        <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
          <div className="p-4 bg-slate-50 dark:bg-slate-800/50 rounded-lg">
            <span className="text-xs text-slate-500 dark:text-slate-400 font-medium uppercase tracking-wider block mb-1">
              Full Name
            </span>
            <span className="text-sm font-semibold text-slate-900 dark:text-white">{user?.name || '—'}</span>
          </div>
          <div className="p-4 bg-slate-50 dark:bg-slate-800/50 rounded-lg">
            <span className="text-xs text-slate-500 dark:text-slate-400 font-medium uppercase tracking-wider block mb-1">
              Email Address
            </span>
            <span className="text-sm font-semibold text-slate-900 dark:text-white flex items-center gap-1.5">
              <Mail className="w-4 h-4 text-slate-400" />
              {user?.email || '—'}
            </span>
          </div>
          <div className="p-4 bg-slate-50 dark:bg-slate-800/50 rounded-lg">
            <span className="text-xs text-slate-500 dark:text-slate-400 font-medium uppercase tracking-wider block mb-1">
              Account Role
            </span>
            <span className="text-sm font-semibold text-slate-900 dark:text-white capitalize flex items-center gap-1.5">
              <ShieldCheck className="w-4 h-4 text-emerald-500" />
              {user?.role || '—'}
            </span>
          </div>
        </div>
      </div>

      {/* Git Access Card */}
      <div className="bg-white dark:bg-panel p-6 rounded-xl border border-slate-200 dark:border-slate-800 shadow-sm">
        <h2 className="text-lg font-semibold text-slate-900 dark:text-white mb-1 flex items-center gap-2">
          <GitBranch className="w-5 h-5 text-amber-600" /> Git Access
        </h2>
        <p className="text-sm text-slate-500 dark:text-slate-400 mb-6">
          Your GitLab account is managed automatically by PLMS. Use the buttons below to create credentials for Git operations.
        </p>

        {gitlabSuccess && (
          <div className="mb-6 p-4 bg-emerald-50 dark:bg-emerald-900/30 border border-emerald-200 dark:border-emerald-800 text-emerald-700 dark:text-emerald-300 rounded-lg flex items-start gap-3 text-sm">
            <AlertCircle className="w-5 h-5 text-emerald-500 flex-shrink-0 mt-0.5" />
            <span>{gitlabSuccess}</span>
          </div>
        )}

        {gitlabError && (
          <div className="mb-6 p-4 bg-red-50 dark:bg-red-900/30 border border-red-200 dark:border-red-800 text-red-600 dark:text-red-400 rounded-lg flex items-center gap-3 text-sm">
            <AlertCircle className="w-5 h-5 flex-shrink-0" />
            <span>{gitlabError}</span>
          </div>
        )}

        {/* GitLab Account Status */}
        <div className="mb-6 p-4 bg-slate-50 dark:bg-slate-800/50 rounded-lg border border-slate-200 dark:border-slate-700">
          <div className="flex items-center justify-between mb-3">
            <h3 className="font-medium text-slate-900 dark:text-white">GitLab Account</h3>
            <span className={`px-2 py-1 text-xs font-medium rounded-full ${
              user?.gitlab_user_id
                ? 'bg-emerald-100 dark:bg-emerald-900/30 text-emerald-700 dark:text-emerald-300'
                : 'bg-amber-100 dark:bg-amber-900/30 text-amber-700 dark:text-amber-300'
            }`}>
              {user?.gitlab_user_id ? 'Linked' : 'Not Linked'}
            </span>
          </div>
          {user?.gitlab_user_id && (
            <div className="flex items-center justify-between text-sm">
              <div className="flex items-center gap-2">
                <span className="text-slate-500 dark:text-slate-400">Username:</span>
                <code className="bg-slate-100 dark:bg-slate-700 px-2 py-0.5 rounded font-mono">@{user.gitlab_username}</code>
              </div>
              <div className="flex items-center gap-2">
                <a
                  href={`${getGitlabPublicUrl()}/${user.gitlab_username}`}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="text-primary hover:underline flex items-center gap-1 text-sm"
                >
                  <Link2 className="w-3.5 h-3.5" />
                  View Profile
                </a>
                <a
                  href={`${import.meta.env.VITE_API_URL || ''}/api/core/gitlab/open?repo=dashboard`}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="text-primary hover:underline flex items-center gap-1 text-sm"
                >
                  <ExternalLink className="w-3.5 h-3.5" />
                  Open GitLab
                </a>
              </div>
            </div>
          )}
        </div>

        {/* Git Token Section */}
        <div className="mb-6">
          <h3 className="font-medium text-slate-900 dark:text-white mb-3 flex items-center gap-2">
            <Key className="w-5 h-5 text-primary" /> Personal Access Token (for Git push)
          </h3>
          {showGitToken ? (
            <div className="p-4 bg-slate-50 dark:bg-slate-800/50 rounded-lg border border-slate-200 dark:border-slate-700 space-y-3">
              <div className="flex items-center justify-between">
                <label className="text-sm font-medium text-slate-700 dark:text-slate-300">Your Git Token</label>
                <button
                  onClick={() => handleCopy(gitToken, 'token')}
                  disabled={copied === 'token'}
                  className="text-primary hover:text-blue-700 dark:hover:text-blue-400 text-sm font-medium flex items-center gap-1"
                >
                  <Copy className="w-4 h-4" />
                  {copied === 'token' ? 'Copied!' : 'Copy'}
                </button>
              </div>
              <div className="relative">
                <code className="bg-slate-900 dark:bg-slate-100 text-emerald-400 dark:text-emerald-600 px-3 py-2 rounded font-mono text-sm break-all block w-full select-all">
                  {gitToken}
                </code>
              </div>
              <div className="bg-red-50 dark:bg-red-900/30 border border-red-200 dark:border-red-800 text-red-700 dark:text-red-300 rounded-lg p-3 text-xs">
                <strong>⚠️ You will not see this token again.</strong> Save it securely now.
                Use it as your Git password when cloning/pushing via HTTPS:
                <div className="mt-2 font-mono text-xs bg-red-100 dark:bg-red-900/50 px-2 py-1 rounded">
                  git clone https://{user?.gitlab_username}:{gitToken}@{getGitlabPublicUrl().replace('http://', '').replace('https://', '')}/plms/your-repo.git
                </div>
              </div>
              <button
                onClick={() => { setShowGitToken(false); setGitToken(''); }}
                className="text-sm text-slate-500 hover:text-slate-700 dark:hover:text-slate-300"
              >
                I have saved this token →
              </button>
            </div>
          ) : (
            <button
              onClick={handleCreateGitToken}
              disabled={gitlabLoading || !user?.gitlab_user_id}
              className="w-full bg-primary hover:bg-blue-700 disabled:bg-blue-400 text-white font-medium px-5 py-2.5 rounded-lg transition-colors flex items-center justify-center gap-2 text-sm"
            >
              <Key className="w-4 h-4" />
              <span>{gitlabLoading ? <Loader2 className="w-4 h-4 animate-spin" /> : 'Create Git Token'}</span>
            </button>
          )}
        </div>

        {/* GitLab Web Password Section */}
        <div>
          <h3 className="font-medium text-slate-900 dark:text-white mb-3 flex items-center gap-2">
            <Terminal className="w-5 h-5 text-amber-600" /> GitLab Web Password
          </h3>
          {showGitPassword ? (
            <div className="p-4 bg-slate-50 dark:bg-slate-800/50 rounded-lg border border-slate-200 dark:border-slate-700 space-y-3">
              <div className="flex items-center justify-between">
                <label className="text-sm font-medium text-slate-700 dark:text-slate-300">Your GitLab Web Password</label>
                <button
                  onClick={() => handleCopy(gitPassword, 'password')}
                  disabled={copied === 'password'}
                  className="text-primary hover:text-blue-700 dark:hover:text-blue-400 text-sm font-medium flex items-center gap-1"
                >
                  <Copy className="w-4 h-4" />
                  {copied === 'password' ? 'Copied!' : 'Copy'}
                </button>
              </div>
              <div className="relative">
                <code className="bg-slate-900 dark:bg-slate-100 text-amber-400 dark:text-amber-600 px-3 py-2 rounded font-mono text-sm break-all block w-full select-all">
                  {gitPassword}
                </code>
              </div>
              <div className="bg-amber-50 dark:bg-amber-900/30 border border-amber-200 dark:border-amber-800 text-amber-700 dark:text-amber-300 rounded-lg p-3 text-xs">
                <strong>⚠️ You will not see this password again.</strong> Save it securely now.
                Use this to log in to the GitLab web interface at {getGitlabPublicUrl()}.
              </div>
              <button
                onClick={() => { setShowGitPassword(false); setGitPassword(''); }}
                className="text-sm text-slate-500 hover:text-slate-700 dark:hover:text-slate-300"
              >
                I have saved this password →
              </button>
            </div>
          ) : (
            <button
              onClick={handleResetGitlabPassword}
              disabled={gitlabLoading || !user?.gitlab_user_id}
              className="w-full bg-amber-600 hover:bg-amber-700 disabled:bg-amber-400 text-white font-medium px-5 py-2.5 rounded-lg transition-colors flex items-center justify-center gap-2 text-sm"
            >
              <Terminal className="w-4 h-4" />
              <span>{gitlabLoading ? <Loader2 className="w-4 h-4 animate-spin" /> : 'Reset GitLab Password'}</span>
            </button>
          )}
        </div>
      </div>

      {/* Change Password Card */}
      <div className="bg-white dark:bg-panel p-6 rounded-xl border border-slate-200 dark:border-slate-800 shadow-sm">
        <h2 className="text-lg font-semibold text-slate-900 dark:text-white mb-1 flex items-center gap-2">
          <KeyRound className="w-5 h-5 text-primary" /> Change Password
        </h2>
        <p className="text-sm text-slate-500 dark:text-slate-400 mb-6">
          Update your account password. Once changed, all other active sessions will be terminated.
        </p>

        {success && (
          <div className="mb-6 p-4 bg-emerald-50 dark:bg-emerald-900/30 border border-emerald-200 dark:border-emerald-800 text-emerald-700 dark:text-emerald-300 rounded-lg flex items-center gap-3 text-sm">
            <CheckCircle2 className="w-5 h-5 text-emerald-500 flex-shrink-0" />
            <span>{success}</span>
          </div>
        )}

        {error && (
          <div className="mb-6 p-4 bg-red-50 dark:bg-red-900/30 border border-red-200 dark:border-red-800 text-red-600 dark:text-red-400 rounded-lg flex items-center gap-3 text-sm">
            <AlertCircle className="w-5 h-5 flex-shrink-0" />
            <span>{error}</span>
          </div>
        )}

        <form onSubmit={handleChangePassword} className="space-y-4 max-w-md">
          <div>
            <label className="block text-sm font-medium mb-1 dark:text-slate-200">Current Password</label>
            <PasswordInput
              value={currentPassword}
              onChange={(e) => setCurrentPassword(e.target.value)}
              placeholder="Enter current password"
              required
            />
          </div>

          <div>
            <label className="block text-sm font-medium mb-1 dark:text-slate-200">New Password</label>
            <PasswordInput
              value={newPassword}
              onChange={(e) => setNewPassword(e.target.value)}
              placeholder="Enter new password"
              required
              minLength={12}
            />
          </div>

          <div>
            <label className="block text-sm font-medium mb-1 dark:text-slate-200">Confirm New Password</label>
            <PasswordInput
              value={confirmPassword}
              onChange={(e) => setConfirmPassword(e.target.value)}
              placeholder="Re-enter new password"
              required
              minLength={12}
            />
          </div>

          <div className="bg-slate-50 dark:bg-slate-800/50 rounded-lg p-3 text-xs text-slate-500 dark:text-slate-400 flex items-start gap-2 border border-slate-200 dark:border-slate-700">
            <Shield className="w-4 h-4 mt-0.5 flex-shrink-0 text-primary" />
            <span>Password must be at least 12 characters and include an uppercase letter, a lowercase letter, and a number.</span>
          </div>

          <div className="pt-2">
            <button
              type="submit"
              disabled={loading}
              className="bg-primary hover:bg-blue-700 disabled:bg-blue-400 text-white font-medium px-5 py-2.5 rounded-lg transition-colors flex items-center gap-2 text-sm"
            >
              <KeyRound className="w-4 h-4" />
              <span>{loading ? 'Updating Password...' : 'Update Password'}</span>
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
