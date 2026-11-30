import { useState } from 'react';
import { useSearchParams, useNavigate } from 'react-router-dom';
import { confirmPasswordReset } from '../api/auth';
import { ApiError } from '../api/client';
import { PasswordInput } from '../components/ui/PasswordInput';
import { validatePassword } from '../lib/validation';
import { Layers, ArrowRight, AlertCircle, Shield, KeyRound, ArrowLeft } from 'lucide-react';

export function ResetPassword() {
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();
  
  const token = searchParams.get('token') || '';
  const uid = searchParams.get('uid') || '';

  const [newPassword, setNewPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [formError, setFormError] = useState('');
  const [tokenError, setTokenError] = useState('');
  const [loading, setLoading] = useState(false);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setFormError('');

    if (!token || !uid) {
      setFormError('Invalid reset link. Missing token or user identifier.');
      return;
    }

    const validationError = validatePassword(newPassword);
    if (validationError) {
      setFormError(validationError);
      return;
    }

    if (newPassword !== confirmPassword) {
      setFormError('Passwords do not match.');
      return;
    }

    setLoading(true);
    try {
      await confirmPasswordReset(uid, token, newPassword);
      navigate('/login', {
        state: { message: 'Password reset successfully! Please sign in with your new password.' },
      });
    } catch (err: unknown) {
      if (err instanceof ApiError) {
        if (err.status === 400) {
          setTokenError(err.message || 'Invalid or expired reset link.');
        } else {
          setFormError(err.message || 'Failed to reset password.');
        }
      } else {
        setFormError('An unexpected error occurred.');
      }
    } finally {
      setLoading(false);
    }
  };

  // If initial check fails (missing parameters)
  if (!token || !uid || tokenError) {
    const errorMsg = tokenError || 'Invalid or missing reset token in URL.';
    return (
      <div className="fixed inset-0 z-50 flex items-center justify-center bg-light dark:bg-darker">
        <div className="bg-white dark:bg-panel p-8 rounded-2xl shadow-2xl w-full max-w-md border border-slate-200 dark:border-slate-700 text-center">
          <div className="w-16 h-16 mx-auto mb-4 bg-red-100 dark:bg-red-900/30 rounded-full flex items-center justify-center">
            <AlertCircle className="w-8 h-8 text-red-500" />
          </div>
          <h2 className="text-xl font-bold dark:text-white mb-2">Invalid or Expired Link</h2>
          <p className="text-sm text-slate-500 dark:text-slate-400 mb-6">{errorMsg}</p>
          <div className="flex flex-col gap-2">
            <button
              onClick={() => navigate('/login')}
              className="w-full bg-primary hover:bg-blue-700 text-white font-medium py-2 rounded-lg transition-colors text-sm"
            >
              Request New Password Reset
            </button>
            <button
              onClick={() => navigate('/login')}
              className="text-xs text-slate-500 hover:text-slate-800 dark:text-slate-400 dark:hover:text-white py-1 flex items-center justify-center gap-1"
            >
              <ArrowLeft className="w-3.5 h-3.5" />
              <span>Back to Login</span>
            </button>
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-light dark:bg-darker">
      <div className="bg-white dark:bg-panel p-8 rounded-2xl shadow-2xl w-full max-w-md transform transition-all border border-slate-200 dark:border-slate-700">
        <div className="text-center mb-8">
          <h1 className="text-3xl font-bold text-primary mb-2 flex items-center justify-center gap-2">
            <Layers className="w-8 h-8" /> PLMS
          </h1>
          <h2 className="text-lg font-semibold text-slate-800 dark:text-slate-100 flex items-center justify-center gap-2">
            <KeyRound className="w-5 h-5 text-primary" /> Reset Your Password
          </h2>
          <p className="text-sm text-slate-500 dark:text-slate-400 mt-1">
            Choose a new strong password for your account.
          </p>
        </div>

        {formError && (
          <div className="mb-4 p-3 bg-red-50 dark:bg-red-900/30 border border-red-200 dark:border-red-800 text-red-600 dark:text-red-400 rounded-lg flex items-center gap-2 text-sm">
            <AlertCircle className="w-4 h-4 flex-shrink-0" />
            <span>{formError}</span>
          </div>
        )}

        <form onSubmit={handleSubmit} className="space-y-4">
          <div>
            <label className="block text-sm font-medium mb-1 dark:text-slate-200">New Password</label>
            <PasswordInput
              value={newPassword}
              onChange={(e) => setNewPassword(e.target.value)}
              placeholder="Min 12 chars, uppercase, lowercase, number"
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

          <button
            type="submit"
            disabled={loading}
            className="w-full bg-primary hover:bg-blue-700 disabled:bg-blue-400 text-white font-medium py-2 rounded-lg transition-colors flex justify-center items-center gap-2"
          >
            <span>{loading ? 'Resetting Password...' : 'Reset Password'}</span>
            {!loading && <ArrowRight className="w-4 h-4" />}
          </button>
        </form>

        <div className="mt-4 text-center">
          <button
            type="button"
            onClick={() => navigate('/login')}
            className="text-xs text-slate-500 hover:text-slate-800 dark:text-slate-400 dark:hover:text-white transition-colors flex items-center justify-center gap-1 mx-auto"
          >
            <ArrowLeft className="w-3.5 h-3.5" />
            <span>Back to Login</span>
          </button>
        </div>
      </div>
    </div>
  );
}
