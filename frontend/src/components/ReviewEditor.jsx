import React, { useEffect, useState } from 'react';
import { Check, CheckCheck, Save, ShieldCheck } from 'lucide-react';
import client, { apiError } from '../api/client';
import { useToast } from '../context/ToastContext';
import { displayValue } from '../utils/format';
import StatusBadge from './StatusBadge';

export default function ReviewEditor({ document: doc, onUpdated }) {
  const [edits, setEdits] = useState({});
  const [saving, setSaving] = useState(false);
  const { toast } = useToast();

  useEffect(() => { setEdits({}); }, [doc?.id]);

  const save = async (approveDocument) => {
    const corrections = doc.fields
      .filter((field) => Object.prototype.hasOwnProperty.call(edits, field.field_name))
      .map((field) => ({
        field_name: field.field_name,
        value: edits[field.field_name],
        approve: approveDocument,
      }));
    setSaving(true);
    try {
      const response = await client.post(`/documents/${doc.id}/review`, {
        corrections,
        approve_document: approveDocument,
      });
      setEdits({});
      onUpdated(response.data);
      toast(approveDocument ? 'Document verified.' : 'Field changes saved to the review history.', 'success');
    } catch (err) {
      toast(apiError(err), 'error');
    } finally {
      setSaving(false);
    }
  };

  const approveField = async (field) => {
    const hasEdit = Object.prototype.hasOwnProperty.call(edits, field.field_name);
    setSaving(true);
    try {
      const response = await client.post(`/documents/${doc.id}/review`, {
        corrections: [{ field_name: field.field_name, value: hasEdit ? edits[field.field_name] : null, approve: true }],
        approve_document: false,
      });
      setEdits((current) => {
        const next = { ...current };
        delete next[field.field_name];
        return next;
      });
      onUpdated(response.data);
      toast('Field verified.', 'success');
    } catch (err) {
      toast(apiError(err), 'error');
    } finally {
      setSaving(false);
    }
  };

  if (!doc.fields?.length) {
    return <div className="card"><div className="empty-state"><ShieldCheck size={23} /><h3>No extracted fields yet</h3><p>{['uploaded', 'processing'].includes(doc.status) ? 'Processing is underway. This workspace will update when fields are available.' : 'No fields were returned. Check the processing jobs for details.'}</p></div></div>;
  }

  const editable = ['review_required', 'verified'].includes(doc.status);
  const changedCount = Object.keys(edits).length;
  return (
    <section className="review-editor">
      <div className="review-editor-header">
        <div>
          <h2 className="section-title">Extracted information</h2>
          <p className="section-subtitle">{doc.fields.length} fields · Review values against the original evidence</p>
        </div>
        <div className="row">
          {changedCount > 0 && <button className="btn btn-sm" type="button" onClick={() => setEdits({})} disabled={saving}>Discard edits</button>}
          {editable && <button className="btn btn-sm" type="button" onClick={() => save(false)} disabled={saving || changedCount === 0}><Save size={15} />Save changes{changedCount ? ` (${changedCount})` : ''}</button>}
          {doc.status === 'review_required' && <button className="btn btn-sm btn-primary" type="button" onClick={() => save(true)} disabled={saving}><CheckCheck size={15} />Approve document</button>}
        </div>
      </div>
      {!editable && doc.status !== 'review_required' && <div className="info-banner"><ShieldCheck size={16} />This document is not awaiting review. Existing field values are shown read-only.</div>}
      <div className="field-grid">
        {doc.fields.map((field) => {
          const edited = Object.prototype.hasOwnProperty.call(edits, field.field_name);
          const value = edited ? edits[field.field_name] : (field.verified_value ?? field.ai_value);
          const confidence = field.confidence == null ? null : Math.max(0, Math.min(100, Math.round(field.confidence * 100)));
          return (
            <article key={field.id} className={`field-card ${confidence !== null && confidence < 75 ? 'field-low-confidence' : ''}`}>
              <div className="field-card-heading">
                <div>
                  <div className="row field-title-row"><strong>{field.label}</strong><StatusBadge status={field.state} subtle /></div>
                  <span className="field-name">{field.field_name}</span>
                </div>
                {confidence !== null && (
                  <div className="confidence-wrap" title={`${confidence}% extraction confidence`}>
                    <span className={`confidence-score ${confidence < 75 ? 'confidence-low' : confidence >= 90 ? 'confidence-high' : ''}`}>{confidence}%</span>
                    <div className="confidence-track"><span style={{ width: `${confidence}%` }} /></div>
                  </div>
                )}
              </div>
              {field.validation_note && <div className="field-note">{field.validation_note}</div>}
              <label className="sr-only" htmlFor={`field-${doc.id}-${field.field_name}`}>{field.label}</label>
              <textarea
                id={`field-${doc.id}-${field.field_name}`}
                className="textarea field-value-input"
                value={value == null ? '' : displayValue(value)}
                onChange={(event) => setEdits((current) => ({ ...current, [field.field_name]: event.target.value }))}
                placeholder="No value found — enter a correction if known"
                readOnly={!editable}
              />
              {field.verified_value != null && <div className="original-value">Original extraction: <span>{displayValue(field.ai_value)}</span></div>}
              {field.evidence_text && (
                <div className="evidence-box">
                  <span className="evidence-label">Source evidence{field.evidence_page ? ` · page ${field.evidence_page}` : ''}</span>
                  <p>{field.evidence_text}</p>
                </div>
              )}
              {editable && field.state !== 'verified' && (
                <button type="button" className="btn btn-sm field-approve" disabled={saving || (field.state === 'missing' && !(typeof value === 'string' && value.trim()))} onClick={() => approveField(field)}>
                  <Check size={14} />{edited ? 'Save & verify field' : 'Verify field'}
                </button>
              )}
              {field.state === 'missing' && <div className="field-helper">Missing values are never inferred; leave blank when absent from the source.</div>}
            </article>
          );
        })}
      </div>
    </section>
  );
}
