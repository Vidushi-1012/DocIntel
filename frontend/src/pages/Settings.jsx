import React, { useEffect, useState } from 'react';
import { Activity, Bot, FileText, LockKeyhole, ShieldCheck, UserRound, Database, HardDrive } from 'lucide-react';
import { Link } from 'react-router-dom';
import client, { apiError } from '../api/client';
import { useAuth } from '../context/AuthContext';

function SettingRow({ label, children }) {
  return <div className="settings-row"><span className="settings-row-label">{label}</span><span className="settings-row-value">{children}</span></div>;
}

function SettingSection({ id, icon: Icon, title, description, children }) {
  return <section className="card settings-section" id={id}><div className="row" style={{ alignItems: 'flex-start', gap: 10, marginBottom: 13 }}><span className="metric-icon tone-purple"><Icon size={16} /></span><div><h2>{title}</h2><p>{description}</p></div></div>{children}</section>;
}

export default function Settings() {
  const { user, config, token } = useAuth();
  const [health, setHealth] = useState(null);
  const [stats, setStats] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  useEffect(() => {
    let active = true;
    Promise.all([client.get('/health'), client.get('/dashboard/stats')])
      .then(([healthResponse, statsResponse]) => {
        if (!active) return;
        setHealth(healthResponse.data);
        setStats(statsResponse.data);
      })
      .catch((err) => { if (active) setError(apiError(err)); })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, []);

  const reported = (value) => value || 'Not reported by the backend';
  return (
    <div className="stack">
      <div className="page-intro"><div><h2>Settings</h2><p>Profile and current platform configuration. Secret values are never displayed here.</p></div><span className="settings-readonly"><ShieldCheck size={14} />Read-only configuration</span></div>
      {error && <div className="error-panel" role="alert">{error}</div>}
      {loading && <div className="loading-block"><span className="spinner" />Loading workspace settings…</div>}
      <div className="settings-grid">
        <nav className="card settings-nav" aria-label="Settings sections">
          <a href="#profile"><UserRound size={15} />Profile</a>
          <a href="#account"><Activity size={15} />Account</a>
          <a href="#security"><LockKeyhole size={15} />Security</a>
          <a href="#ai"><Bot size={15} />AI processing</a>
          <a href="#preferences"><FileText size={15} />Document preferences</a>
          <a href="#storage"><HardDrive size={15} />Storage</a>
        </nav>
        <div className="settings-sections">
          <SettingSection id="profile" icon={UserRound} title="Profile" description="Identity currently associated with this signed-in session.">
            <SettingRow label="Email address">{user?.email || 'Not available'}</SettingRow>
            <SettingRow label="Profile editing"><span className="muted">Not available through the current API</span></SettingRow>
          </SettingSection>
          <SettingSection id="account" icon={Activity} title="Account" description="Current authentication and application connectivity modes.">
            <SettingRow label="Authentication mode">{reported(config?.mode)}</SettingRow>
            <SettingRow label="Database mode">{reported(stats?.database_mode || health?.database_mode || health?.database)}</SettingRow>
            <SettingRow label="Backend status"><span className={`badge ${health?.status === 'ok' ? 'badge-verified' : 'badge-failed'}`}>{health?.status === 'ok' ? 'Connected' : reported(health?.status)}</span></SettingRow>
          </SettingSection>
          <SettingSection id="security" icon={LockKeyhole} title="Security" description="Session and access details. This page does not expose credentials or tokens.">
            <SettingRow label="Session">{token ? <span className="settings-readonly"><ShieldCheck size={13} />Signed in</span> : 'Signed out'}</SettingRow>
            <SettingRow label="Access token">Stored for authenticated API requests; value hidden</SettingRow>
            <SettingRow label="Authorization policy"><span className="muted">Enforced by backend APIs</span></SettingRow>
          </SettingSection>
          <SettingSection id="ai" icon={Bot} title="AI processing" description="Processing provider mode reported by the backend.">
            <SettingRow label="Extraction provider">{reported(stats?.ai_mode || health?.ai_mode)}</SettingRow>
            <SettingRow label="Fallback behavior"><span className="muted">Provider behavior is managed by the backend</span></SettingRow>
          </SettingSection>
          <SettingSection id="preferences" icon={FileText} title="Document preferences" description="Current frontend upload constraints and supported file formats.">
            <SettingRow label="Supported formats">PDF, JPG/JPEG, PNG</SettingRow>
            <SettingRow label="Maximum upload size">20 MB per file</SettingRow>
            <SettingRow label="Review workflow"><Link to="/review" className="btn-link">Open review queue</Link></SettingRow>
          </SettingSection>
          <SettingSection id="storage" icon={Database} title="Storage" description="Storage provider information reported by the backend. No bucket keys or connection strings are shown.">
            <SettingRow label="Storage backend">{reported(stats?.storage_backend || health?.storage_backend || health?.storage)}</SettingRow>
            <SettingRow label="Document access"><span className="muted">Files are requested through authenticated backend routes</span></SettingRow>
            <SettingRow label="Storage management"><span className="muted">Not available through the current API</span></SettingRow>
          </SettingSection>
        </div>
      </div>
    </div>
  );
}
