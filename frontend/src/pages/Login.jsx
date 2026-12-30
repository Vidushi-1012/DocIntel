import React, { useState } from 'react';
import { ArrowRight, BadgeCheck, FileStack, Search, ShieldCheck, Sparkles } from 'lucide-react';
import { Navigate, useLocation, useNavigate } from 'react-router-dom';
import { useAuth } from '../context/AuthContext';
import { useToast } from '../context/ToastContext';
import { apiError } from '../api/client';

export default function Login() {
  const { config, error: authConfigError, token, sessionExpired, clearSessionExpired, signIn, signUp } = useAuth();
  const { toast } = useToast();
  const navigate = useNavigate();
  const location = useLocation();
  const [mode, setMode] = useState('login');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);

  if (token) return <Navigate to="/" replace />;
  const destination = location.state?.from?.pathname || '/';

  const submit = async (event) => {
    event.preventDefault();
    setBusy(true);
    setError(null);
    clearSessionExpired();
    try {
      if (mode === 'register') await signUp(email, password);
      else await signIn(email, password);
      toast(mode === 'register' ? 'Account created.' : 'Welcome back.', 'success');
      navigate(destination, { replace: true });
    } catch (err) {
      setError(apiError(err));
    } finally {
      setBusy(false);
    }
  };

  const toggleMode = () => {
    setMode((current) => current === 'login' ? 'register' : 'login');
    setError(null);
  };

  return (
    <main className="auth-page">
      <div className="auth-layout">
        <aside className="auth-story">
          <div className="auth-brand"><span className="brand-mark"><FileStack size={20} /></span><span><strong>DocIntel</strong><small>DOCUMENT INTELLIGENCE</small></span></div>
          <div className="auth-story-content">
            <span className="auth-eyebrow"><Sparkles size={14} />AI-powered document workflows</span>
            <h1>Turn documents into decisions.</h1>
            <p>Bring your business documents into one private workspace. Extract, verify, and find the details that matter.</p>
            <div className="auth-feature"><span><BadgeCheck size={17} /></span><div><strong>Structured extraction</strong><small>Review fields with their original evidence.</small></div></div>
            <div className="auth-feature"><span><ShieldCheck size={17} /></span><div><strong>Human verification</strong><small>Keep people in control of important data.</small></div></div>
            <div className="auth-feature"><span><Search size={17} /></span><div><strong>Grounded search</strong><small>Find source passages and page references.</small></div></div>
          </div>
          <div className="auth-story-foot">Private workspace · Secure backend access</div>
        </aside>
        <section className="auth-form-wrap">
          <div className="auth-mobile-brand"><span className="brand-mark"><FileStack size={19} /></span><strong>DocIntel</strong></div>
          <div className="auth-form-head">
            <span className="auth-eyebrow">{mode === 'login' ? 'Welcome back' : 'Get started'}</span>
            <h2>{mode === 'login' ? 'Sign in to your workspace' : 'Create your account'}</h2>
            <p>{mode === 'login' ? 'Enter your account details to continue.' : 'Create a workspace account to begin.'}</p>
          </div>
          {sessionExpired && <div className="warn-banner" role="status" style={{ marginBottom: 15 }}>Your session expired. Sign in again to continue.</div>}
          {error && <div className="form-error" role="alert">{error}</div>}
          {!config && authConfigError && <div className="form-error" role="alert">Could not load authentication settings from the backend: {authConfigError}</div>}
          <form onSubmit={submit} className="stack">
            <div className="field"><label htmlFor="email">Work email</label><input id="email" className="input" type="email" autoComplete="email" required value={email} onChange={(event) => setEmail(event.target.value)} placeholder="you@company.com" disabled={busy} /></div>
            <div className="field"><label htmlFor="password">Password</label><input id="password" className="input" type="password" autoComplete={mode === 'login' ? 'current-password' : 'new-password'} minLength={8} required value={password} onChange={(event) => setPassword(event.target.value)} placeholder="At least 8 characters" disabled={busy} /></div>
            <button type="submit" className="btn btn-primary auth-submit" disabled={busy}>{busy ? <><span className="spinner" />Please wait…</> : <>{mode === 'login' ? 'Sign in' : 'Create account'}<ArrowRight size={15} /></>}</button>
          </form>
          <div className="auth-switch">{mode === 'login' ? 'New to DocIntel?' : 'Already have an account?'}<button className="btn-link" disabled={busy} onClick={toggleMode}>{mode === 'login' ? 'Create an account' : 'Sign in'}</button></div>
          {config?.mode === 'local' && <div className="auth-mode-note" role="status"><strong>Local account sign-in is active.</strong><span>Use a DocIntel account registered through this app. Supabase Auth accounts are not enabled for this backend.</span></div>}
          <p className="auth-privacy"><ShieldCheck size={13} />Your credentials are handled by the configured authentication provider.</p>
        </section>
      </div>
    </main>
  );
}
