import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import {
  Download, ExternalLink, FileImage, FileText, Grid2X2, List, RefreshCw, RotateCcw,
  Search, Trash2, UploadCloud, Eye, ChevronLeft, ChevronRight,
} from 'lucide-react';
import client, { apiError } from '../api/client';
import DocumentPreview from '../components/DocumentPreview';
import EmptyState from '../components/EmptyState';
import StatusBadge from '../components/StatusBadge';
import { useToast } from '../context/ToastContext';
import { formatBytes, formatDate } from '../utils/format';
import { formatError } from '../utils/error';
import { formatMoney, getFieldText, parseAmount } from '../utils/document';

const MAX_BYTES = 20 * 1024 * 1024;
const PAGE_SIZE = 10;

function isAllowedFile(file) {
  const extension = file.name.split('.').pop()?.toLowerCase();
  return ['pdf', 'jpg', 'jpeg', 'png'].includes(extension) && file.size <= MAX_BYTES;
}

function fileIcon(document) {
  return document.content_type?.startsWith('image/') ? FileImage : FileText;
}

function documentSummary(detail) {
  const fields = detail?.fields || [];
  const supplier = getFieldText(fields, 'supplier_name', 'vendor_name', 'vendor', 'supplier', 'merchant_name');
  const invoice = getFieldText(fields, 'invoice_number', 'invoice_no', 'bill_number');
  const invoiceDate = getFieldText(fields, 'invoice_date', 'bill_date', 'date');
  const amountText = getFieldText(fields, 'total_amount', 'invoice_total', 'grand_total', 'amount_due', 'total');
  const average = fields.reduce((sum, field) => sum + (Number.isFinite(field.confidence) ? field.confidence : 0), 0);
  const confidentFields = fields.filter((field) => Number.isFinite(field.confidence)).length;
  const currency = getFieldText(fields, 'currency', 'currency_code');
  return {
    supplier,
    invoice,
    invoiceDate,
    amount: parseAmount(amountText),
    currency,
    confidence: confidentFields ? average / confidentFields : null,
    pageCount: detail?.pages?.length || detail?.page_count || 0,
  };
}

async function fetchDetails(ids, cache, onItem, onFailure, isActive) {
  const pending = ids.filter((id) => !Object.prototype.hasOwnProperty.call(cache, id));
  let index = 0;
  const workers = Array.from({ length: Math.min(4, pending.length) }, async () => {
    while (index < pending.length) {
      const current = pending[index++];
      try {
        const response = await client.get(`/documents/${current}`);
        if (isActive()) onItem(current, response.data);
      } catch (error) {
        if (isActive()) {
          onItem(current, null);
          onFailure(apiError(error));
        }
      }
    }
  });
  await Promise.all(workers);
}

export default function Documents() {
  const [docs, setDocs] = useState([]);
  const [details, setDetails] = useState({});
  const [loading, setLoading] = useState(true);
  const [loadingSuppliers, setLoadingSuppliers] = useState(false);
  const [detailError, setDetailError] = useState(null);
  const [error, setError] = useState(null);
  const [dragging, setDragging] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [uploadProgress, setUploadProgress] = useState(0);
  const [uploadName, setUploadName] = useState('');
  const [uploadError, setUploadError] = useState('');
  const [previewDoc, setPreviewDoc] = useState(null);
  const [query, setQuery] = useState('');
  const [typeFilter, setTypeFilter] = useState('all');
  const [supplierFilter, setSupplierFilter] = useState('');
  const [dateFrom, setDateFrom] = useState('');
  const [dateTo, setDateTo] = useState('');
  const [sort, setSort] = useState('newest');
  const [view, setView] = useState('list');
  const [page, setPage] = useState(1);
  const [searchParams, setSearchParams] = useSearchParams();
  const statusFilter = searchParams.get('status') || 'all';
  const uploadInput = useRef(null);
  const uploadSection = useRef(null);
  const { toast } = useToast();
  const navigate = useNavigate();

  const load = useCallback(async () => {
    try {
      setError(null);
      setDocs((await client.get('/documents')).data);
    } catch (err) {
      setError(apiError(err));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { load(); }, [load]);
  useEffect(() => {
    if (searchParams.get('upload') === '1') {
      uploadSection.current?.scrollIntoView({ behavior: 'smooth', block: 'center' });
      setTimeout(() => document.getElementById('upload-browse')?.focus(), 200);
      const next = new URLSearchParams(searchParams);
      next.delete('upload');
      setSearchParams(next, { replace: true });
    }
  }, [searchParams, setSearchParams]);

  const hasActive = docs.some((doc) => ['uploaded', 'processing'].includes(doc.status));
  useEffect(() => {
    const timer = setInterval(load, hasActive ? 5000 : 20000);
    return () => clearInterval(timer);
  }, [load, hasActive]);

  const upload = async (file) => {
    if (!file) return;
    if (!isAllowedFile(file)) {
      const message = file.size > MAX_BYTES ? 'File exceeds the 20 MB limit.' : 'Only PDF, JPG/JPEG, and PNG files are supported.';
      setUploadError(message);
      toast(message, 'error');
      if (uploadInput.current) uploadInput.current.value = '';
      return;
    }
    setUploading(true);
    setUploadError('');
    setUploadProgress(0);
    setUploadName(file.name);
    try {
      const form = new FormData();
      form.append('file', file);
      const response = await client.post('/documents/upload', form, {
        onUploadProgress: (event) => { if (event.total) setUploadProgress(Math.round(event.loaded / event.total * 100)); },
      });
      toast(response.data.duplicate ? 'Duplicate file detected; opening the existing document.' : 'Upload accepted and queued for processing.', response.data.duplicate ? 'info' : 'success');
      if (response.data.duplicate && response.data.document?.id) navigate(`/documents/${response.data.document.id}`);
      await load();
    } catch (err) {
      const message = apiError(err);
      setUploadError(message);
      toast(message, 'error');
    } finally {
      setUploading(false);
      if (uploadInput.current) uploadInput.current.value = '';
    }
  };

  const onDrop = (event) => {
    event.preventDefault();
    setDragging(false);
    if (!uploading) upload(event.dataTransfer.files?.[0]);
  };

  const remove = async (doc) => {
    if (!window.confirm(`Delete "${doc.filename}" and its extracted data? This cannot be undone.`)) return;
    try {
      await client.delete(`/documents/${doc.id}`);
      toast('Document deleted.', 'success');
      setDetails((current) => { const next = { ...current }; delete next[doc.id]; return next; });
      await load();
    } catch (err) { toast(apiError(err), 'error'); }
  };

  const retry = async (doc) => {
    try {
      await client.post(`/documents/${doc.id}/retry`);
      toast('Processing re-queued.', 'success');
      load();
    } catch (err) { toast(apiError(err), 'error'); }
  };

  const download = async (doc) => {
    try {
      const response = await client.get(`/documents/${doc.id}/download`, { responseType: 'blob' });
      const url = URL.createObjectURL(response.data);
      const anchor = document.createElement('a');
      anchor.href = url;
      anchor.download = doc.filename;
      anchor.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (err) { toast(apiError(err), 'error'); }
  };

  const filteredDocs = useMemo(() => {
    const q = query.trim().toLowerCase();
    const from = dateFrom ? new Date(`${dateFrom}T00:00:00`).getTime() : null;
    const to = dateTo ? new Date(`${dateTo}T23:59:59.999`).getTime() : null;
    const list = docs.filter((doc) => {
      if (statusFilter !== 'all' && doc.status !== statusFilter) return false;
      if (typeFilter !== 'all' && (doc.document_type || 'Unclassified') !== typeFilter) return false;
      if (q && !`${doc.filename} ${doc.document_type || ''}`.toLowerCase().includes(q)) return false;
      const created = new Date(doc.created_at).getTime();
      if (from && created < from) return false;
      if (to && created > to) return false;
      return true;
    });
    return list.sort((a, b) => {
      if (sort === 'oldest') return new Date(a.created_at) - new Date(b.created_at);
      if (sort === 'name') return a.filename.localeCompare(b.filename);
      if (sort === 'largest') return (b.size_bytes || 0) - (a.size_bytes || 0);
      return new Date(b.created_at) - new Date(a.created_at);
    });
  }, [docs, statusFilter, typeFilter, query, dateFrom, dateTo, sort]);

  const detailsNeeded = useMemo(() => {
    const source = supplierFilter.trim() ? filteredDocs : filteredDocs.slice((page - 1) * PAGE_SIZE, page * PAGE_SIZE);
    return source.map((doc) => doc.id);
  }, [filteredDocs, page, supplierFilter]);

  useEffect(() => {
    let active = true;
    const shouldLoadAllForSupplier = Boolean(supplierFilter.trim());
    setDetailError(null);
    if (shouldLoadAllForSupplier) setLoadingSuppliers(true);
    fetchDetails(detailsNeeded, details, (id, value) => setDetails((current) => ({ ...current, [id]: value })), (message) => setDetailError(message), () => active)
      .finally(() => { if (active && shouldLoadAllForSupplier) setLoadingSuppliers(false); });
    return () => { active = false; };
  }, [detailsNeeded, supplierFilter]);

  const supplierMatches = supplierFilter.trim().toLowerCase();
  const matchingDocs = useMemo(() => {
    if (!supplierMatches) return filteredDocs;
    return filteredDocs.filter((doc) => documentSummary(details[doc.id]).supplier.toLowerCase().includes(supplierMatches));
  }, [filteredDocs, details, supplierMatches]);
  const totalPages = Math.max(1, Math.ceil(matchingDocs.length / PAGE_SIZE));
  const currentPage = Math.min(page, totalPages);
  const visibleDocs = matchingDocs.slice((currentPage - 1) * PAGE_SIZE, currentPage * PAGE_SIZE);
  const documentTypes = [...new Set(docs.map((doc) => doc.document_type || 'Unclassified'))].sort();

  useEffect(() => { setPage(1); }, [query, statusFilter, typeFilter, supplierFilter, dateFrom, dateTo, sort]);

  return (
    <div className="stack">
      <div className="page-intro">
        <div><h2>Documents</h2><p>{docs.length} file{docs.length === 1 ? '' : 's'} in your private workspace. Uploads and previews are served through the backend.</p></div>
        <button className="btn btn-primary" onClick={() => uploadSection.current?.scrollIntoView({ behavior: 'smooth', block: 'center' })}><UploadCloud size={15} />Upload document</button>
      </div>

      <section className="card" ref={uploadSection}>
        <div
          className={`dropzone ${dragging ? 'dragging' : ''}`}
          onDragOver={(event) => { event.preventDefault(); setDragging(true); }}
          onDragLeave={() => setDragging(false)}
          onDrop={onDrop}
        >
          <span className="dropzone-icon"><UploadCloud size={21} /></span>
          <h3>{dragging ? 'Drop your document to upload' : 'Drop a document here or browse'}</h3>
          <p>PDF, JPG/JPEG, PNG · Up to 20 MB · Private storage</p>
          <input ref={uploadInput} type="file" accept=".pdf,.jpg,.jpeg,.png,application/pdf,image/jpeg,image/png" aria-label="Choose a document" onChange={(event) => upload(event.target.files?.[0])} />
          <button type="button" className="btn btn-primary" id="upload-browse" disabled={uploading} onClick={(event) => { event.stopPropagation(); uploadInput.current?.click(); }}>{uploading ? 'Uploading…' : 'Browse files'}</button>
          {uploading && <div className="upload-progress"><div className="row" style={{ justifyContent: 'space-between', marginBottom: 5 }}><span className="small truncate">{uploadName}</span><span className="small">{uploadProgress}%</span></div><div className="progress-track"><div className="progress-fill" style={{ width: `${uploadProgress}%` }} /></div></div>}
          {uploadError && <div className="dropzone-error" role="alert">{uploadError}</div>}
        </div>
      </section>

      <section className="card">
        <div className="card-heading" style={{ marginBottom: 17 }}>
          <div><h2 className="section-title">Your documents</h2><p className="section-subtitle">{matchingDocs.length} matching · filter and sort your workspace</p></div>
          <button className="btn btn-sm" onClick={load} disabled={loading}><RefreshCw size={14} />Refresh</button>
        </div>
        <div className="filter-bar">
          <div className="search-control"><Search size={15} /><input className="input" type="search" placeholder="Search filenames or type…" value={query} onChange={(event) => setQuery(event.target.value)} aria-label="Search documents" /></div>
          <div className="filter-control"><label htmlFor="status-filter">Status</label><select className="select" id="status-filter" value={statusFilter} onChange={(event) => setSearchParams(event.target.value === 'all' ? {} : { status: event.target.value })}><option value="all">All statuses</option>{['uploaded', 'processing', 'review_required', 'verified', 'failed'].map((status) => <option key={status} value={status}>{status.replace(/_/g, ' ')}</option>)}</select></div>
          <div className="filter-control"><label htmlFor="type-filter">Document type</label><select className="select" id="type-filter" value={typeFilter} onChange={(event) => setTypeFilter(event.target.value)}><option value="all">All types</option>{documentTypes.map((type) => <option key={type} value={type}>{type}</option>)}</select></div>
          <div className="filter-control"><label htmlFor="supplier-filter">Supplier</label><input id="supplier-filter" className="input" placeholder="Supplier name" value={supplierFilter} onChange={(event) => setSupplierFilter(event.target.value)} /></div>
          <div className="filter-control"><label htmlFor="date-from">Uploaded from</label><input id="date-from" className="input" type="date" value={dateFrom} onChange={(event) => setDateFrom(event.target.value)} /></div>
          <div className="filter-control"><label htmlFor="date-to">Uploaded to</label><input id="date-to" className="input" type="date" value={dateTo} onChange={(event) => setDateTo(event.target.value)} /></div>
          <div className="filter-control"><label htmlFor="sort-docs">Sort by</label><select id="sort-docs" className="select" value={sort} onChange={(event) => setSort(event.target.value)}><option value="newest">Newest first</option><option value="oldest">Oldest first</option><option value="name">Name A–Z</option><option value="largest">Largest file</option></select></div>
          <div className="view-toggle" aria-label="Document view"><button type="button" className={view === 'list' ? 'active' : ''} aria-label="List view" onClick={() => setView('list')}><List size={15} /></button><button type="button" className={view === 'grid' ? 'active' : ''} aria-label="Grid view" onClick={() => setView('grid')}><Grid2X2 size={15} /></button></div>
        </div>
        {error && <div className="error-panel" role="alert" style={{ marginTop: 16 }}>{error}</div>}
        {detailError && <div className="info-banner" role="status" style={{ marginTop: 12 }}>Some extracted field details could not be loaded: {detailError}</div>}
        {loading ? <div className="loading-block"><span className="spinner" />Loading documents…</div> : loadingSuppliers ? <div className="loading-block"><span className="spinner" />Loading supplier details for filtering…</div> : visibleDocs.length === 0 ? <EmptyState icon={FileText} title="No documents match these filters" description={docs.length ? 'Try adjusting your search or clearing one of the filters.' : 'Upload a PDF or image to begin extracting structured information.'} action={docs.length === 0 ? <button className="btn btn-primary" onClick={() => uploadInput.current?.click()}><UploadCloud size={14} />Upload document</button> : null} /> : view === 'list' ? (
          <div className="table-wrap" style={{ marginTop: 13 }}>
            <table className="table">
              <thead><tr><th>Document</th><th>Supplier</th><th>Invoice #</th><th>Invoice date</th><th>Amount</th><th>Status</th><th>Confidence</th><th>Uploaded</th><th>Actions</th></tr></thead>
              <tbody>{visibleDocs.map((doc) => {
                const summary = documentSummary(details[doc.id]);
                const Icon = fileIcon(doc);
                return <tr key={doc.id}>
                  <td><div className="document-name-cell"><span className="file-icon"><Icon size={16} /></span><span><button className="btn-link file-title" onClick={() => navigate(`/documents/${doc.id}`)} title={doc.filename}>{doc.filename}</button><span className="file-subtitle" style={{ display: 'block' }}>{formatBytes(doc.size_bytes)} · {doc.page_count ?? summary.pageCount} page(s)</span></span></div></td>
                  <td>{summary.supplier || '—'}</td><td>{summary.invoice || '—'}</td><td>{summary.invoiceDate || '—'}</td><td>{summary.amount == null ? '—' : formatMoney(summary.amount, summary.currency || undefined)}</td>
                  <td><StatusBadge status={doc.status} /></td>
                  <td>{summary.confidence == null ? '—' : <div className="confidence-wrap"><span className={`confidence-score ${summary.confidence < .75 ? 'confidence-low' : 'confidence-high'}`}>{Math.round(summary.confidence * 100)}%</span><div className="confidence-track"><span style={{ width: `${Math.round(summary.confidence * 100)}%` }} /></div></div>}</td>
                  <td className="small">{formatDate(doc.created_at)}</td>
                  <td><div className="row" style={{ gap: 2 }}><button type="button" className="icon-button" title="Open document" aria-label={`Open ${doc.filename}`} onClick={() => navigate(`/documents/${doc.id}`)}><ExternalLink size={14} /></button><button type="button" className="icon-button" title="Preview" aria-label={`Preview ${doc.filename}`} onClick={() => setPreviewDoc(doc)}><Eye size={14} /></button><button type="button" className="icon-button" title="Download" aria-label={`Download ${doc.filename}`} onClick={() => download(doc)}><Download size={14} /></button><button type="button" className="icon-button" title="Delete" aria-label={`Delete ${doc.filename}`} onClick={() => remove(doc)}><Trash2 size={14} /></button>{doc.status === 'failed' && <button type="button" className="icon-button" title="Retry processing" aria-label={`Retry ${doc.filename}`} onClick={() => retry(doc)}><RotateCcw size={14} /></button>}</div></td>
                </tr>;
              })}</tbody>
            </table>
          </div>
        ) : (
          <div className="grid-view" style={{ marginTop: 14 }}>{visibleDocs.map((doc) => {
            const summary = documentSummary(details[doc.id]);
            const Icon = fileIcon(doc);
            return <article className="document-tile" key={doc.id}>
              <div className="document-tile-top"><div className="row"><span className="file-icon"><Icon size={17} /></span><div style={{ minWidth: 0 }}><button className="btn-link document-tile-name" title={doc.filename} onClick={() => navigate(`/documents/${doc.id}`)}>{doc.filename}</button><div className="file-subtitle">{formatBytes(doc.size_bytes)}</div></div></div><StatusBadge status={doc.status} /></div>
              <div className="document-tile-meta"><span>Supplier: {summary.supplier || '—'}</span><span>Invoice: {summary.invoice || '—'}</span><span>Amount: {summary.amount == null ? '—' : formatMoney(summary.amount, summary.currency || undefined)}</span><span>Uploaded: {formatDate(doc.created_at)}</span></div>
              <div className="tile-actions"><button className="btn btn-sm" onClick={() => navigate(`/documents/${doc.id}`)}>Open</button><button className="btn btn-sm" onClick={() => setPreviewDoc(doc)}><Eye size={13} />Preview</button><button className="btn btn-sm" onClick={() => download(doc)}><Download size={13} /></button><button className="btn btn-sm btn-ghost" onClick={() => remove(doc)} aria-label={`Delete ${doc.filename}`}><Trash2 size={13} /></button>{doc.status === 'failed' && <button className="btn btn-sm" onClick={() => retry(doc)}>Retry</button>}</div>
            </article>;
          })}</div>
        )}
        {!loading && matchingDocs.length > PAGE_SIZE && (
          <div className="pagination">
            <span className="small muted">Showing {(currentPage - 1) * PAGE_SIZE + 1}–{Math.min(currentPage * PAGE_SIZE, matchingDocs.length)} of {matchingDocs.length}</span>
            <div className="pagination-controls"><button className="btn btn-sm" disabled={currentPage <= 1} onClick={() => setPage(currentPage - 1)}><ChevronLeft size={14} />Previous</button><span className="small muted">Page {currentPage} of {totalPages}</span><button className="btn btn-sm" disabled={currentPage >= totalPages} onClick={() => setPage(currentPage + 1)}>Next<ChevronRight size={14} /></button></div>
          </div>
        )}
      </section>
      {previewDoc && <div className="modal-backdrop" role="presentation" onClick={() => setPreviewDoc(null)}><div className="modal" role="dialog" aria-modal="true" aria-label={`Preview ${previewDoc.filename}`} onClick={(event) => event.stopPropagation()}><div className="preview-fullscreen-head"><strong className="truncate">{previewDoc.filename}</strong><button className="btn btn-sm" onClick={() => setPreviewDoc(null)}>Close</button></div><DocumentPreview documentId={previewDoc.id} filename={previewDoc.filename} pageCount={previewDoc.page_count || 1} /></div></div>}
    </div>
  );
}
