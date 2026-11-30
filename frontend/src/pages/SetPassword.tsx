import { useState, useEffect } from 'react';
import { useSearchParams, useNavigate } from 'react-router-dom';
import { verifyInviteToken, setPassword } from '../api/invite';
import { ApiError } from '../api/client';
import { PasswordInput } from '../components/ui/PasswordInput';
import { validatePassword } from '../lib/validation';
import { Layers, ArrowRight, AlertCircle, CheckCircle, Shield } from 'lucide-react';

export function SetPassword() {
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();
  const token = searchParams.get('token') || '';

  const [verifying, setVerifying] = useState(true);
  const [verifyError, setVerifyError] = useState('');
  const [userEmail, setUserEmail] = useState('');
  const [userName, setUserName] = useState('');

  const [password, setPasswordValue] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [formError, setFormError] = useState('');
  const [loading, setLoading] = useState(false);
  const [success, setSuccess] = useState(false);

  useEffect(() => {
    if (!token) {
      setVerifyError('No invitation token provided.');
      setVerifying(false);
      return;
    }

    verifyInviteToken(token)
      .then((data) => {
        setUserEmail(data.email);
        setUserName(data.name || '');
      })
      .catch((err: unknown) => {
        if (err instanceof ApiError) {
          setVerifyError(err.message || 'Invalid or expired invitation link.');
        } else {
          setVerifyError('Invalid or expired invitation link.');
        }
      })
      .finally(() => setVerifying(false));
  }, [token]);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setFormError('');

    const validationError = validatePassword(password);
    if (validationError) {
      setFormError(validationError);
      return;
    }

    if (password !== confirmPassword) {
      setFormError('Passwords do not match.');
      return;
    }

    setLoading(true);
    try {
      await setPassword(token, password);
      setSuccess(true);
    } catch (err: unknown) {
      if (err instanceof ApiError) {
        setFormError(err.message || 'Failed to set password.');
      } else {
        setFormError('An unexpected error occurred.');
      }
    } finally {
      setLoading(false);
    }
  };

  // Loading spinner while verifying token
  if (verifying) {
    return (
      <div className="fixed inset-0 z-50 flex items-center justify-center bg-light dark:bg-darker">
        <div className="animate-spin w-8 h-8 border-4 border-primary border-t-transparent rounded-full" />
      </div>
    );
  }

  // Error state — invalid/expired token
  if (verifyError) {
    return (
      <div className="fixed inset-0 z-50 flex items-center justify-center bg-light dark:bg-darker">
        <div className="bg-white dark:bg-panel p-8 rounded-2xl shadow-2xl w-full max-w-md border border-slate-200 dark:border-slate-700 text-center">
          <div className="w-16 h-16 mx-auto mb-4 bg-red-100 dark:bg-red-900/30 rounded-full flex items-center justify-center">
            <AlertCircle className="w-8 h-8 text-red-500" />
          </div>
          <h2 className="text-xl font-bold dark:text-white mb-2">Invitation Invalid</h2>
          <p className="text-sm text-slate-500 dark:text-slate-400 mb-6">{verifyError}</p>
          <button
            onClick={() => navigate('/login')}
            className="bg-slate-800 hover:bg-slate-700 text-white px-6 py-2 rounded-lg text-sm font-medium transition-colors"
          >
            Go to Login
          </button>
        </div>
      </div>
    );
  }

  // Success state
  if (success) {
    return (
      <div className="fixed inset-0 z-50 flex items-center justify-center bg-light dark:bg-darker">
        <div className="bg-white dark:bg-panel p-8 rounded-2xl shadow-2xl w-full max-w-md border border-slate-200 dark:border-slate-700 text-center">
          <div className="w-16 h-16 mx-auto mb-4 bg-emerald-100 dark:bg-emerald-900/30 rounded-full flex items-center justify-center">
            <CheckCircle className="w-8 h-8 text-emerald-500" />
          </div>
          <h2 className="text-xl font-bold dark:text-white mb-2">Password Set Successfully</h2>
          <p className="text-sm text-slate-500 dark:text-slate-400 mb-6">
            Your account has been activated. You can now sign in with your new password.
          </p>
          <button
            onClick={() => navigate('/login')}
            className="w-full bg-primary hover:bg-blue-700 text-white font-medium py-2 rounded-lg transition-colors flex justify-center items-center gap-2"
          >
            <span>Go to Sign In</span>
            <ArrowRight className="w-4 h-4" />
          </button>
        </div>
      </div>
    );
  }

  // Set password form
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-light dark:bg-darker">
      <div className="bg-white dark:bg-panel p-8 rounded-2xl shadow-2xl w-full max-w-md transform transition-all border border-slate-200 dark:border-slate-700">
        <div className="text-center mb-8">
          <h1 className="text-3xl font-bold text-primary mb-2 flex items-center justify-center gap-2">
            <Layers className="w-8 h-8" /> PLMS
          </h1>
          <p className="text-slate-500 dark:text-slate-400">Set your password to activate your account</p>
          {userName && (
            <p className="text-sm text-slate-600 dark:text-slate-300 mt-2">
              Welcome, <span className="font-semibold">{userName}</span>
            </p>
          )}
          <p className="text-xs text-slate-400 mt-1">{userEmail}</p>
        </div>

        {formError && (
          <div className="mb-4 p-3 bg-red-50 dark:bg-red-900/30 border border-red-200 dark:border-red-800 text-red-600 dark:text-red-400 rounded-lg flex items-center gap-2 text-sm">
            <AlertCircle className="w-4 h-4 flex-shrink-0" />
            <span>{formError}</span>
          </div>
        )}

        <form onSubmit={handleSubmit} className="space-y-4">
          <div>
            <label className="block text-sm font-medium mb-1 dark:text-slate-200">Password</label>
            <PasswordInput
              value={password}
              onChange={(e) => setPasswordValue(e.target.value)}
              placeholder="Min 12 chars, uppercase, lowercase, number"
              required
              minLength={12}
            />
          </div>
          <div>
            <label className="block text-sm font-medium mb-1 dark:text-slate-200">Confirm Password</label>
            <PasswordInput
              value={confirmPassword}
              onChange={(e) => setConfirmPassword(e.target.value)}
              placeholder="Re-enter your password"
              required
              minLength={12}
            />
          </div>

          <div className="bg-slate-50 dark:bg-slate-800/50 rounded-lg p-3 text-xs text-slate-500 dark:text-slate-400 flex items-start gap-2">
            <Shield className="w-4 h-4 mt-0.5 flex-shrink-0" />
            <span>Password must be at least 12 characters and include an uppercase letter, a lowercase letter, and a number.</span>
          </div>

          <button
            type="submit"
            disabled={loading}
            className="w-full bg-primary hover:bg-blue-700 disabled:bg-blue-400 text-white font-medium py-2 rounded-lg transition-colors flex justify-center items-center gap-2"
          >
            <span>{loading ? 'Setting Password...' : 'Set Password & Continue'}</span>
            {!loading && <ArrowRight className="w-4 h-4" />}
          </button>
        </form>
      </div>
    </div>
  );
}
