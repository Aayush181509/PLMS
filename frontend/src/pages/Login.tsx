import { useState, useEffect } from 'react';
import { useNavigate, useLocation } from 'react-router-dom';
import { useAuthStore } from '../store/authStore';
import { requestPasswordReset } from '../api/auth';
import { ApiError } from '../api/client';
import { PasswordInput } from '../components/ui/PasswordInput';
import { Layers, ArrowRight, AlertCircle, Clock, CheckCircle, ArrowLeft, Mail } from 'lucide-react';

/** Only same-origin OIDC paths are allowed as a post-login target (no open redirect). */
function oidcReturnTo(search: string): string | null {
  const value = new URLSearchParams(search).get('return_to');
  if (!value || !value.startsWith('/oidc/') || value.startsWith('//') || value.includes('\\')) return null;
  return value;
}

export function Login() {
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);
  
  // Forgot password view state
  const [showForgot, setShowForgot] = useState(false);
  const [forgotEmail, setForgotEmail] = useState('');
  const [forgotLoading, setForgotLoading] = useState(false);
  const [forgotSuccessMessage, setForgotSuccessMessage] = useState('');
  const [forgotError, setForgotError] = useState('');

  const navigate = useNavigate();
  const location = useLocation();
  const { pendingVerification, logout, login, refreshVerification } = useAuthStore();

  const successMessage = (location.state as { message?: string })?.message;

  // Poll for verification status every 10 seconds while pending
  useEffect(() => {
    if (!pendingVerification) return;
    const id = setInterval(() => { refreshVerification(); }, 10_000);
    return () => clearInterval(id);
  }, [pendingVerification, refreshVerification]);

  const handleLogin = async (e: React.FormEvent) => {
    e.preventDefault();
    setError('');
    setLoading(true);

    try {
      await login(email, password);
      const returnTo = oidcReturnTo(location.search);
      if (returnTo) {
        // Full page load: /oidc/* is served by the backend, not the SPA.
        window.location.assign(returnTo);
        return;
      }
      navigate('/');
    } catch (err: unknown) {
      if (err instanceof ApiError) {
        setError(err.message || 'Failed to login');
      } else if (err instanceof Error) {
        setError(err.message || 'Failed to login');
      } else {
        setError('An unexpected error occurred');
      }
    } finally {
      setLoading(false);
    }
  };

  const handleForgotSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setForgotError('');
    setForgotSuccessMessage('');
    setForgotLoading(true);

    try {
      const res = await requestPasswordReset(forgotEmail);
      setForgotSuccessMessage(res.message || 'If that email exists, a reset link has been sent.');
    } catch (err: unknown) {
      if (err instanceof ApiError) {
        setForgotError(err.message || 'Failed to request password reset.');
      } else {
        setForgotError('An unexpected error occurred.');
      }
    } finally {
      setForgotLoading(false);
    }
  };

  if (pendingVerification) {
    return (
      <div className="fixed inset-0 z-50 flex items-center justify-center bg-light dark:bg-darker">
        <div className="bg-white dark:bg-panel p-8 rounded-2xl shadow-2xl w-full max-w-md border border-slate-200 dark:border-slate-700 text-center">
          <div className="w-16 h-16 mx-auto mb-4 bg-orange-100 dark:bg-orange-900/30 rounded-full flex items-center justify-center">
            <Clock className="w-8 h-8 text-orange-500" />
          </div>
          <h2 className="text-xl font-bold dark:text-white mb-2">Verification Pending</h2>
          <p className="text-sm text-slate-500 dark:text-slate-400 mb-6">
            Your organization account is awaiting approval from the PLMS Super Admin. You will be able to access your dashboard once your account has been verified.
          </p>
          <button onClick={logout} className="bg-slate-800 hover:bg-slate-700 text-white px-6 py-2 rounded-lg text-sm font-medium transition-colors">
            Sign Out
          </button>
        </div>
      </div>
    );
  }

  // Forgot password form or confirmation state
  if (showForgot) {
    return (
      <div className="fixed inset-0 z-50 flex items-center justify-center bg-light dark:bg-darker">
        <div className="bg-white dark:bg-panel p-8 rounded-2xl shadow-2xl w-full max-w-md transform transition-all border border-slate-200 dark:border-slate-700">
          <div className="text-center mb-8">
            <h1 className="text-3xl font-bold text-primary mb-2 flex items-center justify-center gap-2">
              <Layers className="w-8 h-8" /> PLMS
            </h1>
            <h2 className="text-lg font-semibold text-slate-800 dark:text-slate-100">Reset Your Password</h2>
            <p className="text-sm text-slate-500 dark:text-slate-400 mt-1">
              Enter your email address and we'll send you a password reset link.
            </p>
          </div>

          {forgotSuccessMessage ? (
            <div className="space-y-6 text-center">
              <div className="w-14 h-14 mx-auto bg-emerald-100 dark:bg-emerald-900/30 rounded-full flex items-center justify-center">
                <CheckCircle className="w-7 h-7 text-emerald-500" />
              </div>
              <div className="p-4 bg-emerald-50 dark:bg-emerald-900/20 border border-emerald-200 dark:border-emerald-800 rounded-lg text-sm text-emerald-700 dark:text-emerald-300">
                {forgotSuccessMessage}
              </div>
              <button
                type="button"
                onClick={() => {
                  setShowForgot(false);
                  setForgotSuccessMessage('');
                  setForgotEmail('');
                }}
                className="w-full bg-slate-800 hover:bg-slate-700 text-white font-medium py-2 rounded-lg transition-colors flex justify-center items-center gap-2 text-sm"
              >
                <ArrowLeft className="w-4 h-4" />
                <span>Back to Sign In</span>
              </button>
            </div>
          ) : (
            <>
              {forgotError && (
                <div className="mb-4 p-3 bg-red-50 dark:bg-red-900/30 border border-red-200 dark:border-red-800 text-red-600 dark:text-red-400 rounded-lg flex items-center gap-2 text-sm">
                  <AlertCircle className="w-4 h-4 flex-shrink-0" />
                  <span>{forgotError}</span>
                </div>
              )}

              <form onSubmit={handleForgotSubmit} className="space-y-4">
                <div>
                  <label className="block text-sm font-medium mb-1 dark:text-slate-200">Email Address</label>
                  <div className="relative">
                    <input
                      type="email"
                      value={forgotEmail}
                      onChange={(e) => setForgotEmail(e.target.value)}
                      placeholder="name@example.com"
                      className="w-full pl-10 pr-4 py-2 rounded-lg border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 dark:text-white focus:ring-2 focus:ring-primary outline-none transition-all"
                      required
                    />
                    <Mail className="w-4 h-4 text-slate-400 absolute left-3 top-3" />
                  </div>
                </div>

                <button
                  type="submit"
                  disabled={forgotLoading}
                  className="w-full bg-primary hover:bg-blue-700 disabled:bg-blue-400 text-white font-medium py-2 rounded-lg transition-colors flex justify-center items-center gap-2"
                >
                  <span>{forgotLoading ? 'Sending Reset Link...' : 'Send Reset Link'}</span>
                  {!forgotLoading && <ArrowRight className="w-4 h-4" />}
                </button>

                <div className="text-center pt-2">
                  <button
                    type="button"
                    onClick={() => {
                      setShowForgot(false);
                      setForgotError('');
                    }}
                    className="text-sm text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-white transition-colors flex items-center justify-center gap-1 mx-auto"
                  >
                    <ArrowLeft className="w-3.5 h-3.5" />
                    <span>Back to Sign In</span>
                  </button>
                </div>
              </form>
            </>
          )}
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
          <p className="text-slate-500 dark:text-slate-400">Sign in to your account</p>
        </div>

        {successMessage && (
          <div className="mb-4 p-3 bg-emerald-50 dark:bg-emerald-900/30 border border-emerald-200 dark:border-emerald-800 text-emerald-600 dark:text-emerald-400 rounded-lg flex items-center gap-2 text-sm">
            <CheckCircle className="w-4 h-4 flex-shrink-0" />
            <span>{successMessage}</span>
          </div>
        )}

        {error && (
          <div className="mb-4 p-3 bg-red-50 dark:bg-red-900/30 border border-red-200 dark:border-red-800 text-red-600 dark:text-red-400 rounded-lg flex items-center gap-2 text-sm">
            <AlertCircle className="w-4 h-4 flex-shrink-0" />
            <span>{error}</span>
          </div>
        )}

        <form onSubmit={handleLogin} className="space-y-4">
          <div>
            <label className="block text-sm font-medium mb-1 dark:text-slate-200">Email</label>
            <input
              type="email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              className="w-full px-4 py-2 rounded-lg border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 dark:text-white focus:ring-2 focus:ring-primary outline-none transition-all"
              required
            />
          </div>
          <div>
            <div className="flex justify-between items-center mb-1">
              <label className="block text-sm font-medium dark:text-slate-200">Password</label>
              <button
                type="button"
                onClick={() => {
                  setShowForgot(true);
                  setError('');
                }}
                className="text-xs text-primary hover:underline font-medium focus:outline-none"
              >
                Forgot Password?
              </button>
            </div>
            <PasswordInput
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              required
            />
          </div>

          <button
            type="submit"
            disabled={loading}
            className="w-full bg-primary hover:bg-blue-700 disabled:bg-blue-400 text-white font-medium py-2 rounded-lg transition-colors flex justify-center items-center gap-2"
          >
            <span>{loading ? 'Signing In...' : 'Sign In'}</span>
            {!loading && <ArrowRight className="w-4 h-4" />}
          </button>
        </form>

        <div className="mt-4 text-center">
          <button
            type="button"
            onClick={() => {
              setShowForgot(true);
              setError('');
            }}
            className="text-sm text-slate-500 hover:text-primary dark:text-slate-400 dark:hover:text-primary transition-colors"
          >
            Forgot your password?
          </button>
        </div>
      </div>
    </div>
  );
}
