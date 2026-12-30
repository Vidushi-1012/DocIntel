import React, { useEffect, useMemo, useState } from 'react';
import { AlertCircle, BadgeCheck, Search, ShieldCheck } from 'lucide-react';
import { Link } from 'react-router-dom';
import client, { apiError } from '../api/client';
import DocumentPreview from '../components/DocumentPreview';
import EmptyState from '../components/EmptyState';
import ReviewEditor from '../components/ReviewEditor';
import StatusBadge from '../components/StatusBadge';
import { formatDate } from '../utils/format';

export default function Review() {
  const [documents, setDocuments] = useState([]);
  const [selectedId, setSelectedId] = useState('');
  const [selected, setSelected] = useState(null);
  const [query, setQuery] = useState('');
  const [filter, setFilter] = useState('all');
  const [loading, setLoading] = useState(true);
  const [detailLoading, setDetailLoading] = useState(false);
  const [error, setError] = useState(null);
  const [detailError, setDetailError] = useState(null);

  useEffect(() => {
    let active = true;
    client.get('/documents')
      .then((response) => {
        if (!active) return;
        const pending = response.data.filter((doc) => doc.status === 'review_required');
        setDocuments(pending);
        setSelectedId((current) => current && pending.some((doc) => doc.id === current) ? current : pending[0]?.id || '');
      })
      .catch((err) => { if (active) setError(apiError(err)); })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, []);

  useEffect(() => {
    if (!selectedId) {
      setSelected(null);
      return undefined;
    }
    let active = true;
    setDetailLoading(true);
    setDetailError(null);
    client.get(`/documents/${selectedId}`)
      .then((response) => { if (active) setSelected(response.data); })
      .catch((err) => { if (active) setDetailError(apiError(err)); })
      .finally(() => { if (active) setDetailLoading(false); });
    return () => { active = false; };
  }, [selectedId]);

  const visible = useMemo(() => documents.filter((doc) => {
    if (filter === 'uncertain' && !doc.uncertain_count) return false;
    if (filter === 'missing' && !doc.missing_count) return false;
    return !query || doc.filename.toLowerCase().includes(query.toLowerCase());
  }), [documents, filter, query]);

  const handleUpdated = (updated) => {
    setSelected(updated);
    if (updated.status === 'verified') {
      const next = visible.find((doc) => doc.id !== updated.id);
      setDocuments((current) => current.filter((doc) => doc.id !== updated.id));
      setSelectedId(next?.id || '');
    }
  };

  if (loading) return <div className="loading-block"><span className="spinner" />Loading the review queue…</div>;
  if (error) return <div className="stack"><div className="error-panel" role="alert">{error}</div><button className="btn" onClick={() => window.location.reload()}>Reload review queue</button></div>;

  return (
    <div className="stack">
      <div className="page-intro">
        <div><h2>Review & verify</h2><p>Compare extracted values with original source evidence before approval.</p></div>
        <div className="status-summary"><ShieldCheck size={16} /><strong>{documents.length}</strong> awaiting verification</div>
      </div>
      <div className="info-banner"><AlertCircle size={16} /><span><strong>Review workflow.</strong> Save changes to record corrections without approving. Document rejection is not currently exposed by the backend API.</span></div>
      <div className="document-queue">
        <aside className="card queue-list">
          <div className="field" style={{ marginBottom: 12 }}>
            <label htmlFor="review-search">Find a document</label>
            <div className="search-control"><Search size={14} /><input id="review-search" className="input" value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Search queue…" /></div>
          </div>
          <div className="field" style={{ marginBottom: 11 }}>
            <label htmlFor="review-filter">Filter queue</label>
            <select id="review-filter" className="select" style={{ width: '100%' }} value={filter} onChange={(event) => setFilter(event.target.value)}>
              <option value="all">All pending</option>
              <option value="uncertain">Low / uncertain fields</option>
              <option value="missing">Missing fields</option>
            </select>
          </div>
          {visible.length === 0 ? <EmptyState icon={BadgeCheck} title={documents.length ? 'No matching documents' : 'Review queue is clear'} description={documents.length ? 'Adjust the search or filter to see more items.' : 'Documents that need verification will appear here.'} /> : visible.map((doc) => (
            <button type="button" className={`queue-item ${selectedId === doc.id ? 'selected' : ''}`} key={doc.id} onClick={() => setSelectedId(doc.id)}>
              <span className="file-icon"><BadgeCheck size={16} /></span>
              <span className="queue-item-content"><span className="queue-item-title">{doc.filename}</span><span className="queue-item-meta">{doc.uncertain_count || 0} uncertain · {doc.missing_count || 0} missing</span><span className="queue-item-meta">Uploaded {formatDate(doc.created_at)}</span></span>
              <StatusBadge status={doc.status} />
            </button>
          ))}
        </aside>
        {!selectedId ? <section className="card"><EmptyState icon={BadgeCheck} title="Nothing to review" description="Your review queue currently has no documents." action={<Link className="btn" to="/documents">Browse documents</Link>} /></section> : detailLoading ? <section className="card loading-block"><span className="spinner" />Loading selected document…</section> : detailError ? <section className="card"><div className="error-panel" role="alert">{detailError}</div></section> : selected && (
          <section className="review-workspace">
            <DocumentPreview documentId={selected.id} filename={selected.filename} pageCount={selected.pages?.length || selected.page_count || 1} />
            <ReviewEditor document={selected} onUpdated={handleUpdated} />
          </section>
        )}
      </div>
    </div>
  );
}
