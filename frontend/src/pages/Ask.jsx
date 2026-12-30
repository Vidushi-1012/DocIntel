import React, { useEffect, useRef, useState } from 'react';
import { Bot, FileText, MessageSquareText, RefreshCw, Send, Sparkles } from 'lucide-react';
import { Link } from 'react-router-dom';
import client, { apiError } from '../api/client';
import EmptyState from '../components/EmptyState';
import { useToast } from '../context/ToastContext';

const SUGGESTIONS = [
  'What is the total amount on this invoice?',
  'What is the invoice number?',
  'Who is the supplier?',
  'What is the taxable value?',
  'What are the line items?',
  'What is the invoice date?',
];

const STATUS_META = {
  verified: { label: 'Verified', className: 'badge-verified' },
  extracted: { label: 'Extracted · unverified', className: 'badge-review_required' },
  calculated: { label: 'Calculated', className: 'badge-processing' },
  unavailable: { label: 'Not in source', className: 'badge-missing' },
  document: { label: 'From document', className: 'badge-subtle' },
};

const MODE_LABELS = {
  local_structured: 'Local · structured fields',
  local_extractive: 'Local · verbatim extract',
  local_lexical: 'Local · lexical',
  gemini: 'Gemini · grounded',
};

const asText = (value, fallback = '') => {
  if (typeof value === 'string') return value.trim();
  if (typeof value === 'number' || typeof value === 'boolean') return String(value);
  return fallback;
};

const asList = (value) => (Array.isArray(value) ? value.filter((item) => item && typeof item === 'object') : []);

const statusMeta = (status) => STATUS_META[status] || { label: asText(status, 'Document'), className: 'badge-subtle' };

function StatusBadge({ status }) {
  if (!status) return null;
  const meta = statusMeta(status);
  return <span className={`badge ${meta.className}`}>{meta.label}</span>;
}

function AnswerCard({ result }) {
  const safeResult = result && typeof result === 'object' ? result : {};
  const answer = asText(safeResult.answer, 'No answer text was returned for this question.');
  const abstained = Boolean(safeResult.abstained);
  const answerStatus = asText(safeResult.answer_status, abstained ? 'insufficient_evidence' : 'answered');
  const mode = asText(safeResult.mode);
  const disclaimer = asText(safeResult.disclaimer);
  const facts = asList(safeResult.facts);
  const citations = asList(safeResult.citations);
  const primaryFact = facts[0] || null;
  const primaryStatus = primaryFact ? asText(primaryFact.status) : null;
  const extraFacts = facts.slice(1).filter((fact) => asText(fact.label) || asText(fact.value));
  const primaryNote = primaryFact ? asText(primaryFact.note) : '';
  const headingBadge = abstained ? 'Not enough evidence' : 'Source-grounded';
  const headingClass = abstained ? 'badge-uncertain' : 'badge-verified';
  const statusLabel = answerStatus === 'unavailable' ? 'Not in source' : primaryStatus;

  return (
    <div className="message message-assistant">
      <div className="answer-meta">
        <span className={`badge ${headingClass}`}>{headingBadge}</span>
        <StatusBadge status={statusLabel} />
        {mode && <span className="badge badge-subtle badge-plain">{MODE_LABELS[mode] || mode}</span>}
      </div>
      <p className={`answer-primary${abstained ? ' answer-abstained' : ''}`}>{answer}</p>
      {primaryFact && asText(primaryFact.label) && !abstained ? (
        <p className="answer-field-label">{asText(primaryFact.label)}</p>
      ) : null}
      {primaryNote && <p className="answer-note">{primaryNote}</p>}
      {extraFacts.length > 0 && (
        <div className="answer-facts">
          {extraFacts.map((fact, index) => (
            <div className="answer-fact" key={`${asText(fact.label, 'fact')}-${index}`}>
              <div className="answer-fact-head">
                <span className="answer-fact-label">{asText(fact.label, 'Value')}</span>
                <StatusBadge status={asText(fact.status)} />
              </div>
              <div className="answer-fact-value">{asText(fact.value, '—')}</div>
              {asText(fact.note) && <div className="answer-fact-note">{asText(fact.note)}</div>}
            </div>
          ))}
        </div>
      )}
      {citations.length > 0 && (
        <div className="message-citations">
          <span className="citations-heading">Sources</span>
          {citations.map((citation, index) => {
            const documentId = asText(citation.document_id);
            const documentName = asText(citation.document_name, 'Document');
            const pageNumber = Number.isFinite(Number(citation.page_number)) ? Number(citation.page_number) : 1;
            const passage = asText(citation.supporting_passage, 'No supporting passage was returned.');
            const citationLabel = asText(citation.label);
            const citationValue = asText(citation.value);
            const link = (
              <Link className="citation-link" to={`/documents/${documentId}?tab=pages`}>
                <FileText size={13} />
                <span>{documentName}</span>
                <span>· Page {pageNumber}</span>
                <span>· [{index + 1}]</span>
              </Link>
            );
            return (
              <div className="citation-item" key={`${documentId}-${pageNumber}-${index}`}>
                <div className="citation-row">
                  {documentId ? link : <span className="citation-link"><FileText size={13} /><span>{documentName}</span></span>}
                  <StatusBadge status={asText(citation.evidence_type)} />
                </div>
                <details className="evidence-details">
                  <summary>Supporting evidence</summary>
                  {citationLabel && (
                    <div className="evidence-meta">
                      {citationLabel}{citationValue ? `: ${citationValue}` : ''}
                    </div>
                  )}
                  <pre className="evidence-text">{passage}</pre>
                </details>
              </div>
            );
          })}
        </div>
      )}
      {disclaimer && <p className="answer-disclaimer">{disclaimer}</p>}
    </div>
  );
}

export default function Ask() {
  const [question, setQuestion] = useState('');
  const [documentId, setDocumentId] = useState('');
  const [docs, setDocs] = useState([]);
  const [docsError, setDocsError] = useState(null);
  const [messages, setMessages] = useState([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);
  const messagesEnd = useRef(null);
  const { toast } = useToast();

  useEffect(() => {
    let active = true;
    client.get('/documents')
      .then((response) => { if (active) setDocs(Array.isArray(response.data) ? response.data : []); })
      .catch((err) => { if (active) setDocsError(apiError(err)); });
    return () => { active = false; };
  }, []);

  useEffect(() => { messagesEnd.current?.scrollIntoView({ behavior: 'smooth', block: 'end' }); }, [messages, loading]);

  const submit = async (event, text = question) => {
    event?.preventDefault();
    const prompt = String(text ?? '').trim();
    if (prompt.length < 2 || loading) return;
    const id = `${Date.now()}-${Math.random()}`;
    setMessages((current) => [...current, { id, question: prompt, result: null }]);
    setQuestion('');
    setError(null);
    setLoading(true);
    try {
      const response = await client.post('/ask', { question: prompt, document_id: documentId || null, limit: 6 });
      setMessages((current) => current.map((message) => message.id === id ? { ...message, result: response.data } : message));
    } catch (err) {
      const message = apiError(err);
      setMessages((current) => current.map((entry) => entry.id === id ? { ...entry, error: message } : entry));
      setError(message);
      toast('The answer could not be generated. Your question remains in this session.', 'error');
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="stack">
      <div className="page-intro"><div><h2>Ask AI</h2><p>Ask questions about your files and review the cited source passages.</p></div><span className="badge badge-subtle badge-plain"><Sparkles size={12} />Source-grounded</span></div>
      <div className="ask-layout">
        <section className="card conversation">
          <div className="conversation-heading"><span className="ai-mark"><Bot size={18} /></span><span><strong>Document assistant</strong><small>Answers come from your uploaded content · history is for this page session</small></span></div>
          {messages.length === 0 ? <div className="message-list"><EmptyState icon={MessageSquareText} title="Start a conversation" description="Ask about invoice totals, GST, invoice numbers, suppliers, dates, or other details found in your documents. Answers show whether each value is verified, extracted, calculated, or not present in the source." /></div> : (
            <div className="message-list">
              {messages.map((message) => (
                <React.Fragment key={message.id}>
                  <div className="message message-user">{message.question}</div>
                  {message.result ? <AnswerCard result={message.result} /> : message.error ? (
                    <div className="message message-assistant message-error" role="alert">
                      <p className="answer-primary answer-abstained">{asText(message.error, 'The answer could not be generated. Please try again.')}</p>
                      <button type="button" className="btn btn-sm" onClick={() => submit(null, message.question)} disabled={loading}>
                        <RefreshCw size={13} />Try again
                      </button>
                    </div>
                  ) : null}
                </React.Fragment>
              ))}
              {loading && <div className="message message-assistant message-loading"><span className="spinner" /><span>Searching your documents and composing an answer…</span></div>}
              <div ref={messagesEnd} />
            </div>
          )}
          {error && <div className="small" role="status" style={{ color: 'var(--color-danger)', marginBottom: 8 }}>{error}</div>}
          <form className="ask-form" onSubmit={(event) => submit(event)}>
            <label htmlFor="ask-question" className="sr-only">Ask a question about your documents</label>
            <textarea id="ask-question" className="textarea" value={question} onChange={(event) => setQuestion(event.target.value)} placeholder="Ask a question about your documents…" minLength={2} required />
            <button type="submit" className="btn btn-primary" disabled={loading || question.trim().length < 2}><Send size={15} />Ask</button>
          </form>
        </section>
        <aside className="ask-side">
          <section className="card">
            <h2 className="section-title">Scope</h2><p className="section-subtitle" style={{ marginBottom: 11 }}>Choose which documents to use as sources. Verified fields are used first, then AI-extracted fields, then source passages.</p>
            <label htmlFor="ask-document" className="sr-only">Limit to document</label>
            <select id="ask-document" className="select" style={{ width: '100%' }} value={documentId} onChange={(event) => setDocumentId(event.target.value)}><option value="">All workspace documents</option>{docs.map((doc) => <option key={doc.id} value={doc.id}>{doc.filename}</option>)}</select>
            {docsError && <p className="small" role="status" style={{ margin: '8px 0 0' }}>Document list unavailable: {docsError}</p>}
          </section>
          <section className="card"><h2 className="section-title">Suggested questions</h2><p className="section-subtitle" style={{ marginBottom: 10 }}>Choose a prompt to get started.</p>{SUGGESTIONS.map((suggestion) => <button key={suggestion} className="suggestion-chip" style={{ width: '100%', marginBottom: 6, textAlign: 'left', whiteSpace: 'normal' }} type="button" onClick={() => { setQuestion(suggestion); submit(null, suggestion); }} disabled={loading}>{suggestion}</button>)}</section>
          <div className="info-banner"><Sparkles size={15} /><span>AI answers may be incomplete. Verified values are used before AI-extracted ones, calculated values are labelled, and missing fields are reported as not provided in the source.</span></div>
        </aside>
      </div>
    </div>
  );
}
