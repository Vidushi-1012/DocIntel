import React, { useEffect, useMemo, useState } from 'react';
import {
  BarChart3, Bell, CheckCircle2, ChevronRight, CircleHelp, ClipboardCheck,
  FileStack, Files, LayoutDashboard, LogOut, Menu, MessageSquareText, Search,
  Settings, Upload, X,
} from 'lucide-react';
import { Link, NavLink, Outlet, useLocation, useNavigate } from 'react-router-dom';
import client from '../api/client';
import { useAuth } from '../context/AuthContext';
import { useToast } from '../context/ToastContext';

const NAV = [
  { to: '/', label: 'Overview', icon: LayoutDashboard, end: true },
  { to: '/documents', label: 'All documents', icon: Files },
  { to: '/documents?upload=1', label: 'Upload documents', icon: Upload },
  { to: '/review', label: 'Review & verify', icon: ClipboardCheck },
  { to: '/search', label: 'AI Search', icon: Search },
  { to: '/ask', label: 'Ask AI', icon: MessageSquareText },
  { to: '/analytics', label: 'Analytics', icon: BarChart3 },
  { to: '/settings', label: 'Settings', icon: Settings },
];

const PAGE_META = {
  '/': ['Overview', 'Your document operations at a glance'],
  '/documents': ['All documents', 'Manage, review, and find your files'],
  '/review': ['Review & verify', 'Confirm extracted values against source evidence'],
  '/search': ['AI Search', 'Find source passages across your workspace'],
  '/ask': ['Ask AI', 'Get answers grounded in your documents'],
  '/analytics': ['Analytics', 'Understand document volume and processing outcomes'],
  '/settings': ['Settings', 'Workspace and processing information'],
};

function initials(email) {
  if (!email) return 'U';
  return email.slice(0, 1).toUpperCase();
}

export default function Layout() {
  const { user, signOut } = useAuth();
  const { toast } = useToast();
  const location = useLocation();
  const navigate = useNavigate();
  const [health, setHealth] = useState(null);
  const [stats, setStats] = useState(null);
  const [mobileNavOpen, setMobileNavOpen] = useState(false);
  const [popover, setPopover] = useState('');
  const [signingOut, setSigningOut] = useState(false);

  useEffect(() => {
    let active = true;
    Promise.allSettled([client.get('/health'), client.get('/dashboard/stats')]).then(([healthResult, statsResult]) => {
      if (!active) return;
      if (healthResult.status === 'fulfilled') setHealth(healthResult.value.data);
      if (statsResult.status === 'fulfilled') setStats(statsResult.value.data);
    });
    return () => { active = false; };
  }, []);

  useEffect(() => {
    setMobileNavOpen(false);
    setPopover('');
  }, [location.pathname, location.search]);

  const page = useMemo(() => {
    if (location.pathname.startsWith('/documents/')) return ['Document workspace', 'Extracted data, source evidence, and processing history'];
    return PAGE_META[location.pathname] || ['Workspace', 'Document Intelligence'];
  }, [location.pathname]);

  const handleGlobalSearch = (event) => {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const query = String(form.get('global-search') || '').trim();
    if (query) navigate(`/search?q=${encodeURIComponent(query)}`);
  };

  const handleSignOut = async () => {
    setSigningOut(true);
    try {
      await signOut();
      toast('Signed out successfully.', 'info');
      navigate('/login', { replace: true });
    } catch {
      toast('Could not complete remote sign-out; local session cleared.', 'info');
      navigate('/login', { replace: true });
    } finally {
      setSigningOut(false);
      setPopover('');
    }
  };

  return (
    <div className="app-shell">
      {mobileNavOpen && <button className="sidebar-backdrop" aria-label="Close navigation" onClick={() => setMobileNavOpen(false)} />}
      <aside className={`sidebar ${mobileNavOpen ? 'sidebar-open' : ''}`}>
        <Link to="/" className="brand">
          <span className="brand-mark"><FileStack size={20} strokeWidth={2.2} /></span>
          <span className="brand-copy"><strong>DocIntel</strong><small>DOCUMENT WORKSPACE</small></span>
          <button type="button" className="icon-button mobile-close" onClick={(event) => { event.preventDefault(); setMobileNavOpen(false); }} aria-label="Close navigation"><X size={18} /></button>
        </Link>
        <div className="sidebar-label">Workspace</div>
        <nav className="sidebar-nav" aria-label="Main navigation">
          {NAV.map(({ to, label, icon: Icon, end }) => (
            <NavLink
              key={to}
              to={to}
              end={end}
              title={label}
              className={({ isActive }) => {
                const docRoute = location.pathname.startsWith('/documents');
                const uploadRoute = to.includes('upload=1');
                const selected = docRoute
                  ? uploadRoute ? new URLSearchParams(location.search).get('upload') === '1' : new URLSearchParams(location.search).get('upload') !== '1'
                  : isActive;
                return `nav-link ${selected ? 'active' : ''}`;
              }}
            >
              <Icon size={18} strokeWidth={1.85} />
              <span>{label}</span>
              {to === '/review' && stats?.by_status?.review_required > 0 && <span className="nav-count">{stats.by_status.review_required}</span>}
            </NavLink>
          ))}
        </nav>
        <div className="sidebar-spacer" />
        <div className="sidebar-status">
          <span className={`health-dot ${health?.status === 'ok' ? 'health-ok' : health ? 'health-error' : ''}`} />
          <span>{health?.status === 'ok' ? 'Workspace connected' : health ? 'Connection issue' : 'Checking connection'}</span>
        </div>
        <div className="sidebar-account">
          <span className="avatar">{initials(user?.email)}</span>
          <span className="account-copy"><strong>{user?.email?.split('@')[0] || 'Account'}</strong><small>{user?.email || 'Signed in'}</small></span>
          <button type="button" className="icon-button account-menu-trigger" title="Account options" aria-label="Account options" onClick={() => setPopover(popover === 'account' ? '' : 'account')}><ChevronRight size={16} /></button>
          {popover === 'account' && (
            <div className="popover account-popover">
              <div className="popover-title">Signed in as</div>
              <div className="popover-email">{user?.email}</div>
              <button type="button" className="popover-action" onClick={handleSignOut} disabled={signingOut}><LogOut size={15} />{signingOut ? 'Signing out…' : 'Sign out'}</button>
            </div>
          )}
        </div>
      </aside>

      <div className="main-area">
        <header className="topbar">
          <div className="topbar-leading">
            <button type="button" className="icon-button mobile-menu" aria-label="Open navigation" onClick={() => setMobileNavOpen(true)}><Menu size={19} /></button>
            <div>
              <div className="breadcrumbs"><span>Workspace</span><ChevronRight size={13} /><span>{page[0]}</span></div>
              <h1>{page[0]}</h1>
              <p>{page[1]}</p>
            </div>
          </div>
          <div className="topbar-actions">
            <form className="global-search" onSubmit={handleGlobalSearch} role="search">
              <Search size={16} />
              <input name="global-search" type="search" placeholder="Search documents…" aria-label="Search documents" />
            </form>
            <div className="popover-anchor">
              <button type="button" className="icon-button topbar-icon" aria-label="Notifications" onClick={() => setPopover(popover === 'notifications' ? '' : 'notifications')}>
                <Bell size={18} />
                {stats?.by_status?.review_required > 0 && <span className="notification-dot" />}
              </button>
              {popover === 'notifications' && (
                <div className="popover notification-popover">
                  <div className="popover-heading"><strong>Notifications</strong><span>{stats?.by_status?.review_required || 0}</span></div>
                  {stats?.pending_verification?.length ? stats.pending_verification.slice(0, 4).map((doc) => (
                    <Link key={doc.id} to="/review" className="notification-item">
                      <span className="notification-icon"><CheckCircle2 size={16} /></span>
                      <span><strong>Review needed</strong><small>{doc.filename}</small></span>
                    </Link>
                  )) : <p className="popover-empty">No documents currently need review.</p>}
                </div>
              )}
            </div>
            <div className="popover-anchor">
              <button type="button" className="icon-button topbar-icon" aria-label="Help" onClick={() => setPopover(popover === 'help' ? '' : 'help')}><CircleHelp size={18} /></button>
              {popover === 'help' && <div className="popover help-popover"><strong>Workspace guide</strong><p>Upload a PDF or image, review extracted fields against the source, then use Search or Ask AI to find grounded information.</p><Link to="/documents?upload=1" className="popover-link">Upload a document <ChevronRight size={14} /></Link></div>}
            </div>
            <div className="popover-anchor">
              <button type="button" className="avatar topbar-avatar" aria-label={`Account: ${user?.email || 'signed in'}`} onClick={() => setPopover(popover === 'account-top' ? '' : 'account-top')}>{initials(user?.email)}</button>
              {popover === 'account-top' && (
                <div className="popover top-account-popover">
                  <div className="popover-title">Signed in as</div>
                  <div className="popover-email">{user?.email}</div>
                  <button type="button" className="popover-action" onClick={handleSignOut} disabled={signingOut}><LogOut size={15} />{signingOut ? 'Signing out…' : 'Sign out'}</button>
                </div>
              )}
            </div>
          </div>
        </header>
        <main className="content"><Outlet /></main>
      </div>
    </div>
  );
}
