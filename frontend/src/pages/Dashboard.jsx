import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { Activity, AlertCircle, ArrowRight, BadgeCheck, BarChart3, Clock3, FileText, Plus, RefreshCw } from 'lucide-react';
import { Link, useNavigate } from 'react-router-dom';
import client, { apiError } from '../api/client';
import EmptyState from '../components/EmptyState';
import MetricCard from '../components/MetricCard';
import StatusBadge from '../components/StatusBadge';
import { useAuth } from '../context/AuthContext';
import { useToast } from '../context/ToastContext';
import { formatDate } from '../utils/format';
import { formatError } from '../utils/error';

const STATUS_ORDER = ['verified', 'review_required', 'processing', 'uploaded', 'failed'];
const RANGE_OPTIONS = [{ value: 7, label: 'Last 7 days' }, { value: 30, label: 'Last 30 days' }, { value: 90, label: 'Last 90 days' }];

function activityFor(documents, days) {
  const now = new Date();
  const start = new Date(now);
  start.setDate(start.getDate() - days + 1);
  const bins = Array.from({ length: 10 }, (_, index) => {
    const binStart = new Date(start);
    binStart.setDate(start.getDate() + Math.floor(index * days / 10));
    const binEnd = new Date(start);
    binEnd.setDate(start.getDate() + Math.floor((index + 1) * days / 10));
    return { label: days <= 7 ? binStart.toLocaleDateString(undefined, { weekday: 'short' }) : binStart.toLocaleDateString(undefined, { month: 'short', day: 'numeric' }), start: binStart, end: binEnd, count: 0 };
  });
  documents.forEach((doc) => {
    const date = new Date(doc.created_at);
    const index = Math.floor((date - start) / (days * 86400000) * 10);
    if (Number.isFinite(date.getTime()) && index >= 0 && index < bins.length) bins[index].count += 1;
  });
  return bins;
}

function formatDuration(seconds) {
  if (seconds === null || seconds === undefined || !Number.isFinite(Number(seconds))) return '—';
  const value = Number(seconds);
  if (value < 60) return `${value < 10 ? value.toFixed(1) : Math.round(value)}s`;
  const minutes = Math.floor(value / 60);
  const remainder = Math.round(value % 60);
  return `${minutes}m ${remainder}s`;
}

function rangeCount(documents, days, offsetDays = 0) {
  const end = Date.now() - offsetDays * 86400000;
  const start = end - days * 86400000;
  return documents.filter((doc) => {
    const date = new Date(doc.created_at).getTime();
    return Number.isFinite(date) && date >= start && date < end;
  }).length;
}

export default function Dashboard() {
  const { user } = useAuth();
  const { toast } = useToast();
  const navigate = useNavigate();
  const [stats, setStats] = useState(null);
  const [documents, setDocuments] = useState([]);
  const [range, setRange] = useState(30);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  const load = useCallback(async () => {
    try {
      setError(null);
      const [statsResponse, docsResponse] = await Promise.all([client.get('/dashboard/stats'), client.get('/documents')]);
      setStats(statsResponse.data);
      setDocuments(docsResponse.data);
    } catch (err) {
      setError(apiError(err));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { load(); }, [load]);
  useEffect(() => {
    const active = documents.some((doc) => ['uploaded', 'processing'].includes(doc.status));
    const timer = setInterval(load, active ? 5000 : 20000);
    return () => clearInterval(timer);
  }, [documents, load]);

  const activity = useMemo(() => activityFor(documents, range), [documents, range]);
  const maxActivity = Math.max(...activity.map((item) => item.count), 1);
  const currentUploads = rangeCount(documents, range);
  const previousUploads = rangeCount(documents, range, range);
  const uploadDelta = currentUploads - previousUploads;
  const greeting = new Date().getHours() < 12 ? 'Good morning' : new Date().getHours() < 18 ? 'Good afternoon' : 'Good evening';
  const name = user?.email?.split('@')[0] || 'there';

  const retry = async (id) => {
    try {
      await client.post(`/documents/${id}/retry`);
      toast('Document re-queued for processing.', 'success');
      load();
    } catch (err) {
      toast(apiError(err), 'error');
    }
  };

  if (loading) return <div className="loading-block"><span className="spinner" />Loading your live workspace…</div>;
  if (error) return <div className="stack"><div className="error-panel" role="alert">{error}</div><button className="btn" onClick={load}><RefreshCw size={15} />Try again</button></div>;

  const byStatus = stats.by_status || {};
  const completed = (byStatus.verified || 0) + (byStatus.review_required || 0);
  const uploadTrend = uploadDelta === 0 ? null : { direction: uploadDelta < 0 ? 'down' : 'up', label: `${Math.abs(uploadDelta)} vs prior` };
  const totalByStatus = STATUS_ORDER.reduce((sum, status) => sum + (byStatus[status] || 0), 0);
  const recent = stats.recent_uploads || [];
  const activityStats = stats.processing_activity || {};

  return (
    <div className="stack">
      <section className="hero-card">
        <div className="hero-content">
          <div className="hero-eyebrow">Your workspace</div>
          <h2>{greeting}, {name}</h2>
          <p>Here’s the latest activity across your document workflows.</p>
        </div>
        <div className="hero-actions">
          <Link to="/analytics" className="btn"><BarChart3 size={15} />View analytics</Link>
          <Link to="/documents?upload=1" className="btn btn-primary"><Plus size={16} />Upload document</Link>
        </div>
      </section>

      <div className="grid grid-4">
        <MetricCard label="Total documents" value={stats.total_documents} detail={`${stats.total_pages} pages · ${stats.total_fields} extracted fields`} icon={FileText} tone="purple" trend={uploadTrend} />
        <MetricCard label="Successfully processed" value={completed} detail="Extraction complete; includes documents awaiting review" icon={BadgeCheck} tone="green" />
        <MetricCard label="Awaiting review" value={byStatus.review_required || 0} detail={`${stats.verified_fields} fields verified by your team`} icon={Clock3} tone="amber" />
        <MetricCard label="Processing failed" value={byStatus.failed || 0} detail={(stats.failed_documents || []).length ? 'Retry available for failed jobs' : 'No failed documents'} icon={AlertCircle} tone="red" />
      </div>

      <div className="grid grid-2">
        <section className="card">
          <div className="card-heading">
            <div><h2 className="section-title">Document activity</h2><p className="section-subtitle">{currentUploads} uploads in the selected period · compared with {previousUploads} before</p></div>
            <select className="select" aria-label="Activity date range" value={range} onChange={(event) => setRange(Number(event.target.value))}>
              {RANGE_OPTIONS.map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}
            </select>
          </div>
          {documents.length === 0 ? <EmptyState icon={FileText} title="Activity will appear here" description="Upload your first document to see processing activity." /> : (
            <div className="activity-chart" role="img" aria-label={`${currentUploads} uploaded documents over the last ${range} days`}>
              {activity.map((item, index) => (
                <div className="activity-column" key={`${item.label}-${index}`} title={`${item.count} document${item.count === 1 ? '' : 's'}`}>
                  <div className="activity-bar-wrap"><div className="activity-bar" style={{ height: `${Math.max(3, item.count / maxActivity * 100)}%` }} /></div>
                  <span className="activity-label">{item.label}</span>
                </div>
              ))}
            </div>
          )}
        </section>
        <section className="card">
          <div className="card-heading"><div><h2 className="section-title">Processing status</h2><p className="section-subtitle">Current document counts by workflow state</p></div><Link className="btn btn-sm" to="/documents">All documents<ArrowRight size={14} /></Link></div>
          {totalByStatus === 0 ? <EmptyState icon={FileText} title="No documents to summarize" description="Document status will be shown after your first upload." /> : (
            <div className="status-list">
              {STATUS_ORDER.map((status) => {
                const count = byStatus[status] || 0;
                const colorClass = `status-fill status-${status}`;
                return <div className="status-row" key={status}><StatusBadge status={status} /><div className="status-track"><div className={colorClass} style={{ width: `${count ? Math.max(3, count / totalByStatus * 100) : 0}%` }} /></div><span className="status-count">{count}</span></div>;
              })}
            </div>
          )}
        </section>
      </div>

      <div className="grid grid-2">
        <section className="card">
          <div className="card-heading"><div><h2 className="section-title">Recent documents</h2><p className="section-subtitle">Latest files added to your workspace</p></div><Link className="btn btn-sm" to="/documents">View all<ArrowRight size={14} /></Link></div>
          {recent.length === 0 ? <EmptyState icon={FileText} title="No documents yet" description="Upload an invoice or business document to get started." action={<Link className="btn btn-primary" to="/documents?upload=1"><Plus size={14} />Upload a document</Link>} /> : recent.slice(0, 5).map((doc) => (
            <div className="list-item row" key={doc.id}>
              <span className="file-icon"><FileText size={17} /></span>
              <div className="account-copy" style={{ flex: 1 }}><Link className="file-title" to={`/documents/${doc.id}`}>{doc.filename}</Link><span className="file-subtitle">{formatDate(doc.created_at)} · {doc.document_type || 'Unclassified'}</span></div>
              <StatusBadge status={doc.status} />
            </div>
          ))}
        </section>

        <div className="stack">
          <section className="card">
            <div className="card-heading"><div><h2 className="section-title">Review queue</h2><p className="section-subtitle">Documents that need a human check</p></div><Link className="btn btn-sm" to="/review">Open queue<ArrowRight size={14} /></Link></div>
            {(stats.pending_verification || []).length === 0 ? <EmptyState icon={BadgeCheck} title="You’re all caught up" description="New documents requiring verification will show up here." /> : stats.pending_verification.slice(0, 3).map((doc) => (
              <div className="list-item row" key={doc.id}>
                <div className="account-copy" style={{ flex: 1 }}><Link className="file-title" to={`/documents/${doc.id}?tab=fields`}>{doc.filename}</Link><span className="file-subtitle">{doc.uncertain_count || 0} uncertain · {doc.missing_count || 0} missing fields</span></div>
                <Link className="btn btn-sm" to={`/documents/${doc.id}?tab=fields`}>Review</Link>
              </div>
            ))}
          </section>
          <section className="card">
            <div className="card-heading">
              <div><h2 className="section-title">Processing activity</h2><p className="section-subtitle">Completed processing runs from your workspace</p></div>
              <span className="metric-icon tone-purple"><Activity size={17} /></span>
            </div>
            <div className="activity-metrics">
              <div className="activity-metric"><span className="activity-metric-value">{activityStats.processed_today ?? 0}</span><span className="activity-metric-label">Processed today</span></div>
              <div className="activity-metric"><span className="activity-metric-value">{activityStats.awaiting_review ?? byStatus.review_required ?? 0}</span><span className="activity-metric-label">Awaiting review</span></div>
              <div className="activity-metric"><span className="activity-metric-value">{formatDuration(activityStats.average_processing_seconds)}</span><span className="activity-metric-label">Avg. processing time</span></div>
              <div className="activity-metric"><span className="activity-metric-value">{activityStats.success_rate === null || activityStats.success_rate === undefined ? '—' : `${Math.round(activityStats.success_rate * 100)}%`}</span><span className="activity-metric-label">Processing success rate</span></div>
            </div>
            {(activityStats.recent_events || []).length > 0 ? (
              <div className="activity-events">
                {activityStats.recent_events.slice(0, 4).map((event) => (
                  <Link className="list-item row activity-event" key={`${event.document_id}-${event.finished_at}`} to={`/documents/${event.document_id}`}>
                    <div className="account-copy" style={{ flex: 1 }}>
                      <span className="file-title">{event.filename}</span>
                      <span className="file-subtitle">
                        {formatDate(event.finished_at)}
                        {event.duration_seconds !== null && event.duration_seconds !== undefined ? ` · ${formatDuration(event.duration_seconds)}` : ''}
                        {event.ai_provider ? ` · ${event.ai_provider === 'gemini' ? 'Gemini' : 'Local fallback'}` : ''}
                      </span>
                    </div>
                    <StatusBadge status={event.status} subtle />
                  </Link>
                ))}
              </div>
            ) : (
              <p className="small muted" style={{ margin: '12px 0 0' }}>No completed processing runs yet. Metrics appear after your first document finishes processing.</p>
            )}
            {(stats.processing_documents || []).length > 0 && <p className="small muted" style={{ margin: '10px 0 0' }}>{stats.processing_documents.length} document(s) currently processing.</p>}
          </section>
          {(stats.failed_documents || []).length > 0 && (
            <section className="card">
              <div className="card-heading"><div><h2 className="section-title">Needs attention</h2><p className="section-subtitle">Failed jobs can be retried without re-uploading.</p></div></div>
              {stats.failed_documents.slice(0, 3).map((doc) => <div className="list-item row" key={doc.id}><div className="account-copy" style={{ flex: 1 }}><Link className="file-title" to={`/documents/${doc.id}`}>{doc.filename}</Link><span className="small" style={{ color: 'var(--color-danger)' }}>{formatError(doc.error_message)}</span></div><button className="btn btn-sm" onClick={() => retry(doc.id)}>Retry</button></div>)}
            </section>
          )}
        </div>
      </div>
    </div>
  );
}
