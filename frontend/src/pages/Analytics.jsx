import React, { useEffect, useMemo, useState } from 'react';
import { AlertCircle, BadgeCheck, BarChart3, Clock3, FileText, RefreshCw, TrendingUp } from 'lucide-react';
import client, { apiError } from '../api/client';
import EmptyState from '../components/EmptyState';
import MetricCard from '../components/MetricCard';
import StatusBadge from '../components/StatusBadge';
import { formatMoney, getFieldText, parseAmount } from '../utils/document';

const STATUSES = ['verified', 'review_required', 'processing', 'uploaded', 'failed'];
const SAMPLE_SIZE = 12;

async function loadDetails(documents) {
  const results = [];
  let index = 0;
  const workers = Array.from({ length: Math.min(4, documents.length) }, async () => {
    while (index < documents.length) {
      const doc = documents[index++];
      try {
        const response = await client.get(`/documents/${doc.id}`);
        results.push(response.data);
      } catch (error) {
        results.push({ id: doc.id, _error: apiError(error), fields: [] });
      }
    }
  });
  await Promise.all(workers);
  return results;
}

function monthSeries(documents) {
  const today = new Date();
  const months = Array.from({ length: 6 }, (_, index) => {
    const date = new Date(today.getFullYear(), today.getMonth() - (5 - index), 1);
    return { key: `${date.getFullYear()}-${date.getMonth()}`, label: date.toLocaleDateString(undefined, { month: 'short' }), count: 0 };
  });
  documents.forEach((doc) => {
    const date = new Date(doc.created_at);
    if (!Number.isFinite(date.getTime())) return;
    const key = `${date.getFullYear()}-${date.getMonth()}`;
    const match = months.find((month) => month.key === key);
    if (match) match.count += 1;
  });
  return months;
}

function aggregateSample(details) {
  const suppliers = new Map();
  const confidence = { high: 0, medium: 0, low: 0 };
  details.forEach((doc) => {
    const fields = doc.fields || [];
    const supplier = getFieldText(fields, 'supplier_name', 'vendor_name', 'vendor', 'supplier', 'merchant_name');
    const amountText = getFieldText(fields, 'total_amount', 'invoice_total', 'grand_total', 'amount_due', 'total');
    const amount = parseAmount(amountText);
    const currency = getFieldText(fields, 'currency', 'currency_code');
    if (supplier && amount != null) {
      const key = `${supplier.toLowerCase()}|${currency}`;
      const current = suppliers.get(key) || { name: supplier, currency, count: 0, total: 0 };
      current.count += 1;
      current.total += amount;
      suppliers.set(key, current);
    }
    fields.forEach((field) => {
      if (!Number.isFinite(field.confidence)) return;
      if (field.confidence >= .9) confidence.high += 1;
      else if (field.confidence >= .75) confidence.medium += 1;
      else confidence.low += 1;
    });
  });
  return { suppliers: [...suppliers.values()].sort((a, b) => b.total - a.total), confidence };
}

export default function Analytics() {
  const [stats, setStats] = useState(null);
  const [documents, setDocuments] = useState([]);
  const [sample, setSample] = useState([]);
  const [loading, setLoading] = useState(true);
  const [sampleLoading, setSampleLoading] = useState(false);
  const [error, setError] = useState(null);

  const load = async () => {
    setLoading(true);
    setError(null);
    try {
      const [statsResponse, docsResponse] = await Promise.all([client.get('/dashboard/stats'), client.get('/documents')]);
      setStats(statsResponse.data);
      setDocuments(docsResponse.data);
    } catch (err) {
      setError(apiError(err));
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => { load(); }, []);
  useEffect(() => {
    if (!documents.length) { setSample([]); return undefined; }
    let active = true;
    setSampleLoading(true);
    loadDetails(documents.slice(0, SAMPLE_SIZE))
      .then((result) => { if (active) setSample(result); })
      .finally(() => { if (active) setSampleLoading(false); });
    return () => { active = false; };
  }, [documents]);

  const months = useMemo(() => monthSeries(documents), [documents]);
  const maxMonth = Math.max(...months.map((month) => month.count), 1);
  const byType = useMemo(() => {
    const counts = new Map();
    documents.forEach((doc) => {
      const type = doc.document_type || 'Unclassified';
      counts.set(type, (counts.get(type) || 0) + 1);
    });
    return [...counts.entries()].map(([label, count]) => ({ label, count })).sort((a, b) => b.count - a.count);
  }, [documents]);
  const derived = useMemo(() => aggregateSample(sample), [sample]);

  if (loading) return <div className="loading-block"><span className="spinner" />Loading workspace analytics…</div>;
  if (error) return <div className="stack"><div className="error-panel" role="alert">{error}</div><button className="btn" onClick={load}><RefreshCw size={14} />Try again</button></div>;

  const statusCounts = stats.by_status || {};
  const complete = (statusCounts.verified || 0) + (statusCounts.review_required || 0);
  const failed = statusCounts.failed || 0;
  const finishedTotal = complete + failed;
  const successRate = finishedTotal ? `${Math.round(complete / finishedTotal * 100)}%` : '—';
  const typeMax = Math.max(...byType.map((item) => item.count), 1);
  const confidenceTotal = Object.values(derived.confidence).reduce((sum, value) => sum + value, 0);
  const sampleErrors = sample.filter((doc) => doc._error).length;

  return (
    <div className="stack">
      <div className="page-intro"><div><h2>Analytics</h2><p>Operational metrics calculated from documents in your workspace.</p></div><button className="btn" onClick={load}><RefreshCw size={14} />Refresh</button></div>
      <div className="grid grid-4">
        <MetricCard label="Total documents" value={stats.total_documents} detail="Current workspace total" icon={FileText} tone="purple" />
        <MetricCard label="Processing success" value={successRate} detail={finishedTotal ? `${complete} completed · ${failed} failed` : 'No completed or failed jobs yet'} icon={TrendingUp} tone="green" />
        <MetricCard label="Review workload" value={statusCounts.review_required || 0} detail="Documents awaiting verification" icon={Clock3} tone="amber" />
        <MetricCard label="Processing failed" value={failed} detail={failed ? 'Failed documents can be retried' : 'No failed documents'} icon={AlertCircle} tone="red" />
      </div>
      <div className="grid grid-2">
        <section className="card">
          <div className="card-heading"><div><h2 className="section-title">Document volume</h2><p className="section-subtitle">Uploads by month · last 6 calendar months</p></div></div>
          {documents.length === 0 ? <EmptyState icon={BarChart3} title="No activity to chart" description="Upload documents to populate volume analytics." /> : (
            <div className="activity-chart" role="img" aria-label="Monthly document upload counts">
              {months.map((month) => <div className="activity-column" key={month.key} title={`${month.count} documents`}><div className="activity-bar-wrap"><div className="activity-bar" style={{ height: `${Math.max(3, month.count / maxMonth * 100)}%` }} /></div><span className="activity-label">{month.label}</span></div>)}
            </div>
          )}
        </section>
        <section className="card">
          <div className="card-heading"><div><h2 className="section-title">Processing outcomes</h2><p className="section-subtitle">Actual workflow status counts</p></div></div>
          {documents.length === 0 ? <EmptyState icon={BadgeCheck} title="No processing data" description="Status distribution will appear after your first upload." /> : <div className="status-list">{STATUSES.map((status) => {
            const count = statusCounts[status] || 0;
            return <div className="status-row" key={status}><StatusBadge status={status} /><div className="status-track"><div className={`status-fill status-${status}`} style={{ width: `${stats.total_documents ? Math.max(count ? 3 : 0, count / stats.total_documents * 100) : 0}%` }} /></div><span className="status-count">{count}</span></div>;
          })}</div>}
        </section>
      </div>
      <div className="grid grid-2">
        <section className="card">
          <div className="card-heading"><div><h2 className="section-title">Document type distribution</h2><p className="section-subtitle">Derived from document classifications returned by the backend</p></div></div>
          {!byType.length ? <EmptyState icon={FileText} title="No document types available" /> : <div className="analytics-bars">{byType.map((item) => <div className="analytics-bar-row" key={item.label}><span className="analytics-bar-label" title={item.label}>{item.label}</span><div className="analytics-bar-track"><span style={{ width: `${Math.max(2, item.count / typeMax * 100)}%` }} /></div><span className="analytics-bar-count">{item.count}</span></div>)}</div>}
        </section>
        <section className="card">
          <div className="card-heading"><div><h2 className="section-title">Supplier invoice summary</h2><p className="section-subtitle">Latest {Math.min(documents.length, SAMPLE_SIZE)} documents with extracted field details</p></div></div>
          {sampleLoading ? <div className="loading-block"><span className="spinner" />Loading field details…</div> : derived.suppliers.length === 0 ? <EmptyState icon={FileText} title="Supplier totals unavailable" description="No supplier and amount pairs were found in the loaded document fields." /> : derived.suppliers.slice(0, 6).map((supplier) => <div className="supplier-row" key={`${supplier.name}-${supplier.currency}`}><div style={{ minWidth: 0 }}><div className="supplier-name">{supplier.name}</div><div className="supplier-meta">{supplier.count} invoice{supplier.count === 1 ? '' : 's'} in latest sample</div></div><strong style={{ color: '#3e4a5e', fontSize: 11 }}>{formatMoney(supplier.total, supplier.currency || undefined)}</strong></div>)}
        </section>
      </div>
      <section className="card">
        <div className="card-heading"><div><h2 className="section-title">Extraction confidence</h2><p className="section-subtitle">Field confidence distribution · latest {Math.min(documents.length, SAMPLE_SIZE)} documents, not the full archive</p></div></div>
        {sampleLoading ? <div className="loading-block"><span className="spinner" />Loading field details…</div> : confidenceTotal === 0 ? <EmptyState icon={BarChart3} title="Confidence data unavailable" description="The API did not return confidence values for these extracted fields." /> : (
          <div className="analytics-bars">{[['High · 90%+', 'high', 'var(--color-success)'], ['Medium · 75–89%', 'medium', 'var(--color-warning)'], ['Low · below 75%', 'low', 'var(--color-danger)']].map(([label, key, color]) => <div className="analytics-bar-row" key={key}><span className="analytics-bar-label">{label}</span><div className="analytics-bar-track"><span style={{ width: `${Math.max(derived.confidence[key] ? 2 : 0, derived.confidence[key] / confidenceTotal * 100)}%`, background: color }} /></div><span className="analytics-bar-count">{derived.confidence[key]}</span></div>)}</div>
        )}
        {sampleErrors > 0 && <p className="small" role="status" style={{ margin: '12px 0 0' }}>{sampleErrors} document detail request(s) failed; field aggregates reflect only the available sample records.</p>}
      </section>
    </div>
  );
}
