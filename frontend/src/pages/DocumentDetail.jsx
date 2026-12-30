import React, { useCallback, useEffect, useState } from 'react';
import { useNavigate, useParams, useSearchParams } from 'react-router-dom';
import { ArrowLeft, FileText, RotateCcw, ShieldCheck } from 'lucide-react';
import client, { apiError } from '../api/client';
import DocumentPreview from '../components/DocumentPreview';
import ReviewEditor from '../components/ReviewEditor';
import StatusBadge from '../components/StatusBadge';
import { useToast } from '../context/ToastContext';
import { displayValue, formatBytes, formatDate } from '../utils/format';
import { formatError } from '../utils/error';

const TABS = [
  ['fields', 'Extracted fields'],
  ['pages', 'Page text'],
  ['history', 'Verification history'],
  ['jobs', 'Processing jobs'],
];

export default function DocumentDetail() {
  const { id } = useParams();
  const [searchParams, setSearchParams] = useSearchParams();
  const tab = searchParams.get('tab') || 'fields';
  const [doc, setDoc] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [previewPage, setPreviewPage] = useState(1);
  const { toast } = useToast();
  const navigate = useNavigate();

  const load = useCallback(async () => {
    try {
      setError(null);
      setDoc((await client.get(`/documents/${id}`)).data);
    } catch (err) {
      setError(apiError(err));
    } finally {
      setLoading(false);
    }
  }, [id]);

  useEffect(() => { load(); }, [load]);
  useEffect(() => {
    if (!doc || !['uploaded', 'processing'].includes(doc.status)) return undefined;
    const timer = setInterval(load, 4000);
    return () => clearInterval(timer);
  }, [doc, load]);

  const changeTab = (nextTab) => {
    const next = new URLSearchParams(searchParams);
    if (nextTab === 'fields') next.delete('tab');
    else next.set('tab', nextTab);
    setSearchParams(next);
  };

  const retry = async () => {
    try {
      await client.post(`/documents/${id}/retry`);
      toast('Processing re-queued.', 'success');
      await load();
    } catch (err) {
      toast(apiError(err), 'error');
    }
  };

  if (loading) return <div className="loading-block"><span className="spinner" />Loading document workspace…</div>;
  if (error || !doc) return <div className="stack"><div className="error-panel" role="alert">{error || 'Document could not be found.'}</div><button className="btn" onClick={() => navigate('/documents')}><ArrowLeft size={14} />Back to documents</button></div>;

  const processingMethod = doc.ai_provider === 'gemini' ? 'Gemini extraction' : 'Local extraction fallback';
  const staleQuotaError = /openai|insufficient_quota|credit_balance_exhausted/i.test(doc.error_message || '');
  const pageCount = doc.pages?.length || doc.page_count || 1;

  return (
    <div className="stack">
      <section className="card">
        <div className="detail-heading">
          <div className="detail-file">
            <span className="detail-file-icon"><FileText size={21} /></span>
            <div style={{ minWidth: 0 }}>
              <div className="row" style={{ flexWrap: 'wrap' }}><h2>{doc.filename}</h2><StatusBadge status={doc.status} />{doc.document_type && <span className="badge badge-subtle badge-plain">{doc.document_type}</span>}</div>
              <div className="detail-meta"><span>{formatBytes(doc.size_bytes)}</span><span>Uploaded {formatDate(doc.created_at)}</span><span>{pageCount} page{pageCount === 1 ? '' : 's'}</span><span>{processingMethod}</span></div>
            </div>
          </div>
          <div className="detail-actions">
            <button type="button" className="btn btn-sm" onClick={() => navigate('/documents')}><ArrowLeft size={14} />Documents</button>
            {doc.status === 'failed' && <button type="button" className="btn btn-sm btn-primary" onClick={retry}><RotateCcw size={14} />Retry processing</button>}
          </div>
        </div>
        {doc.error_message && staleQuotaError && <div className="warn-banner" style={{ marginTop: 16 }}><strong>Previous processing did not complete.</strong><span>Retry to process this document with the configured provider and fallback.</span></div>}
        {doc.error_message && !staleQuotaError && <div className="error-panel" role="alert" style={{ marginTop: 16 }}><strong>{doc.failure_stage || 'Processing'} failed:</strong> {formatError(doc.error_message)}</div>}
        {doc.ai_provider && doc.ai_provider !== 'gemini' && <div className="warn-banner" style={{ marginTop: 12 }}><ShieldCheck size={16} /><span><strong>Local extraction fallback.</strong> The fields below require human confirmation. The fallback is not Gemini extraction.</span></div>}
      </section>

      <nav className="tab-list" aria-label="Document sections">
        {TABS.map(([key, label]) => <button key={key} type="button" className={`tab-button ${tab === key ? 'active' : ''}`} onClick={() => changeTab(key)}>{label}</button>)}
      </nav>

      {tab === 'fields' && (
        <div className="review-layout">
          <DocumentPreview documentId={doc.id} filename={doc.filename} pageCount={pageCount} initialPage={previewPage} />
          <ReviewEditor document={doc} onUpdated={setDoc} />
        </div>
      )}

      {tab === 'pages' && (
        <div className="stack">
          {!doc.pages?.length ? <div className="card"><div className="empty-state"><FileText size={21} /><h3>No page text available</h3></div></div> : doc.pages.map((page) => (
            <article className="card" key={page.id}>
              <div className="card-heading" style={{ marginBottom: 13 }}>
                <div><h2 className="section-title">Page {page.page_number}</h2><p className="section-subtitle">Method: {page.extraction_method}{page.ocr_confidence != null ? ` · OCR confidence ${Math.round(page.ocr_confidence * 100)}%` : ''}</p></div>
                <button type="button" className="btn btn-sm" onClick={() => { setPreviewPage(page.page_number); changeTab('fields'); }}>View source page</button>
              </div>
              <pre style={{ margin: 0, color: '#596478', font: '11px/1.7 var(--font-sans)', whiteSpace: 'pre-wrap', overflowWrap: 'anywhere' }}>{page.text || '(No text extracted from this page.)'}</pre>
            </article>
          ))}
        </div>
      )}

      {tab === 'history' && (
        <section className="card">
          <div className="card-heading"><div><h2 className="section-title">Verification audit trail</h2><p className="section-subtitle">Corrections and approvals recorded for this document</p></div></div>
          {!doc.history?.length ? <div className="empty-state"><ShieldCheck size={22} /><h3>No verification actions recorded yet</h3><p>Review and approval activity will be recorded here.</p></div> : doc.history.map((item) => (
            <div className="history-item" key={item.id}>
              <div className="row" style={{ flexWrap: 'wrap' }}><strong style={{ fontSize: 11 }}>{item.field_name === '__document__' ? 'Document approval' : item.field_name}</strong><span className="badge badge-subtle badge-plain">{item.verification_status}</span><span className="small">{formatDate(item.created_at)}</span></div>
              <div className="small muted" style={{ marginTop: 5 }}>Original AI value: <span className="mono">{displayValue(item.original_ai_value)}</span> → Corrected value: <span className="mono">{displayValue(item.corrected_value)}</span>{item.confidence != null && ` · confidence ${Math.round(item.confidence * 100)}%`}{item.changed_by && ` · user ${item.changed_by.slice(0, 8)}…`}</div>
            </div>
          ))}
        </section>
      )}

      {tab === 'jobs' && (
        <section className="card">
          <div className="card-heading"><div><h2 className="section-title">Processing jobs</h2><p className="section-subtitle">Job attempts and processing stages reported by the backend</p></div>{doc.status === 'failed' && <button type="button" className="btn btn-sm btn-primary" onClick={retry}><RotateCcw size={14} />Retry</button>}</div>
          {!doc.jobs?.length ? <div className="empty-state"><h3>No processing jobs recorded</h3></div> : doc.jobs.map((job) => (
            <div className="list-item" key={job.id}>
              <div className="row" style={{ justifyContent: 'space-between', flexWrap: 'wrap' }}><div className="row"><StatusBadge status={job.status} /><strong style={{ fontSize: 11 }}>Stage: {job.current_stage}</strong><span className="small">Attempt {job.attempts}/{job.max_attempts}</span></div><span className="small">{formatDate(job.updated_at)}</span></div>
              <div className="small muted" style={{ marginTop: 6 }}>Completed stages: {job.completed_stages?.join(' → ') || 'None reported'}</div>
              {job.error_message && <div className="small" role="alert" style={{ marginTop: 5, color: 'var(--color-danger)' }}>{formatError(job.error_message)}</div>}
            </div>
          ))}
        </section>
      )}
    </div>
  );
}
