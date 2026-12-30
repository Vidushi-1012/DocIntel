import React, { useCallback, useEffect, useRef, useState } from 'react';
import { Search as SearchIcon, Sparkles, FileText, ArrowUpRight } from 'lucide-react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import client, { apiError } from '../api/client';
import EmptyState from '../components/EmptyState';
import { formatDate } from '../utils/format';

const EXAMPLES = [
  'Invoices with an amount due over 10,000',
  'Payment terms and due dates',
  'Find a supplier by name',
];

export default function Search() {
  const [searchParams] = useSearchParams();
  const [query, setQuery] = useState(searchParams.get('q') || '');
  const [documentId, setDocumentId] = useState('');
  const [docs, setDocs] = useState([]);
  const [docsError, setDocsError] = useState(null);
  const [result, setResult] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);
  const autoSubmittedQuery = useRef('');
  const navigate = useNavigate();

  useEffect(() => {
    let active = true;
    client.get('/documents')
      .then((response) => { if (active) setDocs(response.data); })
      .catch((err) => { if (active) setDocsError(apiError(err)); });
    return () => { active = false; };
  }, []);

  const submit = useCallback(async (event, text = query) => {
    event?.preventDefault();
    if (text.trim().length < 2) return;
    setLoading(true);
    setError(null);
    try {
      const response = await client.post('/search', { query: text.trim(), document_id: documentId || null, limit: 10 });
      setResult(response.data);
    } catch (err) {
      setError(apiError(err));
    } finally {
      setLoading(false);
    }
  }, [documentId, query]);

  useEffect(() => {
    const urlQuery = searchParams.get('q') || '';
    if (urlQuery.trim().length >= 2 && urlQuery !== autoSubmittedQuery.current && !loading) {
      autoSubmittedQuery.current = urlQuery;
      if (urlQuery !== query) setQuery(urlQuery);
      submit(null, urlQuery);
    }
  }, [searchParams, loading, query, submit]);

  const runExample = (example) => {
    setQuery(example);
    submit(null, example);
  };

  return (
    <div className="stack">
      <section className="search-hero">
        <div className="row" style={{ gap: 7, color: 'var(--color-primary)', fontSize: 9, fontWeight: 700, letterSpacing: '.1em', textTransform: 'uppercase' }}><Sparkles size={14} />AI-powered retrieval</div>
        <h2>Find the detail you need.</h2>
        <p>Search across document text and extracted content. Results link to source passages and page numbers.</p>
        <form className="search-form" onSubmit={submit}>
          <div className="search-input-wrap"><SearchIcon size={17} /><input className="input" type="search" aria-label="Search your documents" placeholder="Try a supplier, amount, date, or phrase…" value={query} onChange={(event) => setQuery(event.target.value)} minLength={2} required /></div>
          <select className="select" value={documentId} onChange={(event) => setDocumentId(event.target.value)} aria-label="Filter by document"><option value="">All documents</option>{docs.map((doc) => <option key={doc.id} value={doc.id}>{doc.filename}</option>)}</select>
          <button className="btn btn-primary" type="submit" disabled={loading}>{loading ? <span className="spinner" /> : <SearchIcon size={15} />}{loading ? 'Searching…' : 'Search'}</button>
        </form>
        {docsError && <p className="small" role="status" style={{ margin: '9px 0 0' }}>Document filter unavailable: {docsError}</p>}
        {!result && <div className="suggestions"><span className="small muted">Try:</span>{EXAMPLES.map((example) => <button key={example} type="button" className="suggestion-chip" onClick={() => runExample(example)}>{example}</button>)}</div>}
      </section>

      {error && <div className="error-panel" role="alert">{error}</div>}
      {result?.disclaimer && <div className="info-banner"><Sparkles size={15} /><span>{result.disclaimer}</span></div>}
      {result && (
        <section className="card">
          <div className="card-heading"><div><h2 className="section-title">{result.hits.length} matching passage{result.hits.length === 1 ? '' : 's'}</h2><p className="section-subtitle">Results for “{result.query}” · ordered by relevance</p></div><span className="badge badge-subtle badge-plain">{result.mode}</span></div>
          {result.hits.length === 0 ? <EmptyState icon={FileText} title="No relevant passages found" description="Try different terms, remove the document filter, or upload more source documents." /> : result.hits.map((hit) => (
            <article className="result-item" key={hit.chunk_id}>
              <div className="result-meta">
                <Link className="btn-link" to={`/documents/${hit.document_id}?tab=pages`}>{hit.document_name}</Link>
                <span className="badge badge-subtle badge-plain">Page {hit.page_number}</span>
                {hit.created_at && <span className="small">{formatDate(hit.created_at)}</span>}
                <span className="spacer" />
                <span className="small muted">Relevance {Number(hit.score).toFixed(3)}</span>
                <button className="icon-button" type="button" aria-label={`Open ${hit.document_name}`} onClick={() => navigate(`/documents/${hit.document_id}?tab=pages`)}><ArrowUpRight size={15} /></button>
              </div>
              <p className="result-passage">{hit.content}</p>
            </article>
          ))}
        </section>
      )}
    </div>
  );
}
