import React, { lazy, Suspense } from 'react';
import { Navigate, Route, Routes, useLocation } from 'react-router-dom';
import { useAuth } from './context/AuthContext';
import Layout from './components/Layout';

const Login = lazy(() => import('./pages/Login'));
const Dashboard = lazy(() => import('./pages/Dashboard'));
const Documents = lazy(() => import('./pages/Documents'));
const DocumentDetail = lazy(() => import('./pages/DocumentDetail'));
const Review = lazy(() => import('./pages/Review'));
const Search = lazy(() => import('./pages/Search'));
const Ask = lazy(() => import('./pages/Ask'));
const Analytics = lazy(() => import('./pages/Analytics'));
const Settings = lazy(() => import('./pages/Settings'));

function PageLoader() {
  return <div className="loading-block"><span className="spinner" />Loading page…</div>;
}

function ProtectedLayout() {
  const { token, user, loading } = useAuth();
  const location = useLocation();
  if (loading || (token && !user)) {
    return <div className="loading-block"><div className="spinner" /> Loading your workspace…</div>;
  }
  if (!token) {
    return <Navigate to="/login" replace state={{ from: location }} />;
  }
  return <Layout />;
}

export default function App() {
  const { token, loading } = useAuth();

  if (loading) {
    return <div className="loading-block"><div className="spinner" /> Initialising workspace…</div>;
  }

  return (
    <Routes>
      <Route path="/login" element={token ? <Navigate to="/" replace /> : <Suspense fallback={<PageLoader />}><Login /></Suspense>} />
      <Route element={<ProtectedLayout />}>
        <Route path="/" element={<Suspense fallback={<PageLoader />}><Dashboard /></Suspense>} />
        <Route path="/documents" element={<Suspense fallback={<PageLoader />}><Documents /></Suspense>} />
        <Route path="/documents/:id" element={<Suspense fallback={<PageLoader />}><DocumentDetail /></Suspense>} />
        <Route path="/review" element={<Suspense fallback={<PageLoader />}><Review /></Suspense>} />
        <Route path="/search" element={<Suspense fallback={<PageLoader />}><Search /></Suspense>} />
        <Route path="/ask" element={<Suspense fallback={<PageLoader />}><Ask /></Suspense>} />
        <Route path="/analytics" element={<Suspense fallback={<PageLoader />}><Analytics /></Suspense>} />
        <Route path="/settings" element={<Suspense fallback={<PageLoader />}><Settings /></Suspense>} />
      </Route>
      <Route path="*" element={<Navigate to={token ? '/' : '/login'} replace />} />
    </Routes>
  );
}
