import React, { createContext, useCallback, useContext, useEffect, useState } from 'react';
import client, { apiError, getAuthToken, setAuthToken, setUnauthorizedHandler } from '../api/client';

async function getConfiguredSupabaseClient(config) {
  if (!config || config.mode !== 'supabase') return null;
  const { getSupabaseClient } = await import('../api/supabaseClient');
  return getSupabaseClient(config);
}

const AuthContext = createContext(null);
export const useAuth = () => useContext(AuthContext);

export function AuthProvider({ children }) {
  const [config, setConfig] = useState(null);
  const [token, setToken] = useState(() => getAuthToken());
  const [user, setUser] = useState(null);
  const [loading, setLoading] = useState(true);
  const [sessionExpired, setSessionExpired] = useState(false);
  const [error, setError] = useState(null);

  const clearSession = useCallback((expired = false) => {
    setAuthToken(null);
    setToken(null);
    setUser(null);
    setSessionExpired(expired);
    if (expired) setError('Your session has expired. Please sign in again.');
  }, []);

  const applyToken = useCallback(async (newToken) => {
    if (!newToken) {
      clearSession(false);
      return null;
    }
    // Update the Axios token synchronously BEFORE issuing authenticated requests.
    setAuthToken(newToken);
    setToken(newToken);
    try {
      const resp = await client.get('/auth/me');
      setUser(resp.data);
      setError(null);
      setSessionExpired(false);
      return resp.data;
    } catch (err) {
      clearSession(err?.response?.status === 401);
      setError(apiError(err));
      throw err;
    }
  }, [clearSession]);

  useEffect(() => {
    setUnauthorizedHandler(() => clearSession(true));
    return () => setUnauthorizedHandler(null);
  }, [clearSession]);

  useEffect(() => {
    let active = true;
    let unsubscribe = null;
    (async () => {
      try {
        const cfg = (await client.get('/auth/config')).data;
        if (!active) return;
        setConfig(cfg);
        const supabase = await getConfiguredSupabaseClient(cfg);
        if (supabase) {
          const { data } = await supabase.auth.getSession();
          if (!active) return;
          if (data?.session?.access_token) {
            try { await applyToken(data.session.access_token); } catch { /* handled by applyToken */ }
          } else {
            clearSession(false);
          }
          const { data: sub } = supabase.auth.onAuthStateChange((_event, session) => {
            if (!active) return;
            if (session?.access_token) {
              applyToken(session.access_token).catch(() => {});
            } else {
              clearSession(false);
            }
          });
          unsubscribe = () => sub?.subscription?.unsubscribe?.();
        } else if (getAuthToken()) {
          try { await applyToken(getAuthToken()); } catch { /* handled by applyToken */ }
        }
      } catch (err) {
        if (active) setError(apiError(err));
      } finally {
        if (active) setLoading(false);
      }
    })();
    return () => {
      active = false;
      unsubscribe?.();
    };
  }, [applyToken, clearSession]);

  const signIn = async (email, password) => {
    const supabase = await getConfiguredSupabaseClient(config);
    if (supabase) {
      const { data, error: sbError } = await supabase.auth.signInWithPassword({ email, password });
      if (sbError) throw new Error(sbError.message);
      return applyToken(data.session.access_token);
    }
    const resp = await client.post('/auth/login', { email, password });
    return applyToken(resp.data.access_token);
  };

  const signUp = async (email, password) => {
    const supabase = await getConfiguredSupabaseClient(config);
    if (supabase) {
      const { data, error: sbError } = await supabase.auth.signUp({ email, password });
      if (sbError) throw new Error(sbError.message);
      if (!data.session) throw new Error('Check your email to confirm your account before signing in.');
      return applyToken(data.session.access_token);
    }
    const resp = await client.post('/auth/register', { email, password });
    return applyToken(resp.data.access_token);
  };

  const signOut = async () => {
    const supabase = await getConfiguredSupabaseClient(config);
    try {
      if (supabase) await supabase.auth.signOut();
    } finally {
      clearSession(false);
    }
  };

  return (
    <AuthContext.Provider value={{
      config, token, user, loading, error, sessionExpired,
      clearSessionExpired: () => setSessionExpired(false),
      signIn, signUp, signOut,
    }}>
      {children}
    </AuthContext.Provider>
  );
}
