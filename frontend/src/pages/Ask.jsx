import React, { useEffect, useRef, useState } from 'react';
import { Bot, FileText, MessageSquareText, Send, Sparkles } from 'lucide-react';
import { Link } from 'react-router-dom';
import client, { apiError } from '../api/client';
import EmptyState from '../components/EmptyState';
import { useToast } from '../context/ToastContext';

const SUGGESTIONS = [
  'What is the total amount on this invoice?',
  'Which suppliers have invoices due soon?',
  'Summarize the payment terms in my documents.',
];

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
      .then((response) => { if (active) setDocs(response.data); })
      .catch((err) => { if (active) setDocsError(apiError(err)); });
    return () => { active = false; };
  }, []);

  useEffect(() => { messagesEnd.current?.scrollIntoView({ behavior: 'smooth', block: 'end' }); }, [messages, loading]);

  const submit = async (event, text = question) => {
    event?.preventDefault();
    const prompt = text.trim();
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
          <div className="conversation-heading"><span className="ai-mark"><Bot size={18} /></span><span><strong>Document assistant</strong><small>Answers and citations come from your uploaded content · history is for this page session</small></span></div>
          {messages.length === 0 ? <div className="message-list"><EmptyState icon={MessageSquareText} title="Start a conversation" description="Ask about invoice values, suppliers, dates, or business terms found in your documents." /></div> : (
            <div className="message-list">
              {messages.map((message) => (
                <React.Fragment key={message.id}>
                  <div className="message message-user">{message.question}</div>
                  {message.result ? (
                    <div className="message message-assistant">
                      <div className="row" style={{ justifyContent: 'space-between', marginBottom: 8 }}><span className={`badge ${message.result.abstained ? 'badge-uncertain' : 'badge-verified'}`}>{message.result.abstained ? 'Not enough evidence' : 'Source-grounded'}</span><span className="badge badge-subtle badge-plain">{message.result.mode}</span></div>
                      <p style={{ margin: 0 }}>{message.result.answer}</p>
                      {message.result.disclaimer && <p className="small" style={{ margin: '8px 0 0' }}>{message.result.disclaimer}</p>}
                      {message.result.citations?.length > 0 && <div className="message-citations">{message.result.citations.map((citation, index) => <Link className="citation-link" key={`${citation.document_id}-${citation.page_number}-${index}`} to={`/documents/${citation.document_id}?tab=pages`}><FileText size={13} /><span>{citation.document_name}</span><span>· Page {citation.page_number}</span><span>· [{index + 1}]</span></Link>)}</div>}
                    </div>
                  ) : message.error ? <div className="message message-assistant" role="alert">{message.error}</div> : null}
                </React.Fragment>
              ))}
              {loading && <div className="message message-assistant"><span className="spinner" />Retrieving source passages…</div>}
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
            <h2 className="section-title">Scope</h2><p className="section-subtitle" style={{ marginBottom: 11 }}>Choose which documents to use as sources.</p>
            <label htmlFor="ask-document" className="sr-only">Limit to document</label>
            <select id="ask-document" className="select" style={{ width: '100%' }} value={documentId} onChange={(event) => setDocumentId(event.target.value)}><option value="">All workspace documents</option>{docs.map((doc) => <option key={doc.id} value={doc.id}>{doc.filename}</option>)}</select>
            {docsError && <p className="small" role="status" style={{ margin: '8px 0 0' }}>Document list unavailable: {docsError}</p>}
          </section>
          <section className="card"><h2 className="section-title">Suggested questions</h2><p className="section-subtitle" style={{ marginBottom: 10 }}>Choose a prompt to get started.</p>{SUGGESTIONS.map((suggestion) => <button key={suggestion} className="suggestion-chip" style={{ width: '100%', marginBottom: 6, textAlign: 'left', whiteSpace: 'normal' }} type="button" onClick={() => { setQuestion(suggestion); submit(null, suggestion); }} disabled={loading}>{suggestion}</button>)}</section>
          <div className="info-banner"><Sparkles size={15} /><span>AI answers may be incomplete. Verify important values against the linked source documents.</span></div>
        </aside>
      </div>
    </div>
  );
}
