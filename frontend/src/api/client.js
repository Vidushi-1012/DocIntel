import axios from 'axios';
import { formatError } from '../utils/error';

const TOKEN_KEY = 'docintel_token';

let authToken = typeof localStorage !== 'undefined' ? localStorage.getItem(TOKEN_KEY) : null;
let unauthorizedHandler = null;

/** Synchronously update both in-memory token (used by Axios) and localStorage. */
export const setAuthToken = (value) => {
  authToken = value || null;
  if (typeof localStorage !== 'undefined') {
    if (authToken) localStorage.setItem(TOKEN_KEY, authToken);
    else localStorage.removeItem(TOKEN_KEY);
  }
};

export const getAuthToken = () => authToken;

export const setUnauthorizedHandler = (fn) => { unauthorizedHandler = fn; };

// Kept for backwards compatibility with older callers.
export const setTokenGetter = (fn) => setAuthToken(typeof fn === 'function' ? fn() : fn);

const client = axios.create({
  baseURL: import.meta.env.VITE_API_BASE_URL || '/api',
  timeout: 180000,
});

client.interceptors.request.use((config) => {
  if (authToken) config.headers.Authorization = `Bearer ${authToken}`;
  return config;
});

client.interceptors.response.use(
  (response) => response,
  (err) => {
    const url = err?.config?.url || '';
    const isAuthAttempt = url.includes('/auth/login') || url.includes('/auth/register');
    if (err?.response?.status === 401 && !isAuthAttempt && unauthorizedHandler) {
      unauthorizedHandler(err);
    }
    return Promise.reject(err);
  }
);

export const apiError = (err) => formatError(err);

export default client;
