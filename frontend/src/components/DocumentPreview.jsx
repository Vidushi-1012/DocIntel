import React, { useEffect, useState } from 'react';
import { Download, Expand, Minus, Plus, ChevronLeft, ChevronRight, FileWarning, LoaderCircle } from 'lucide-react';
import client, { apiError } from '../api/client';
import { useToast } from '../context/ToastContext';

export default function DocumentPreview({ documentId, filename, pageCount = 1, initialPage = 1 }) {
  const [page, setPage] = useState(initialPage);
  const [zoom, setZoom] = useState(1);
  const [url, setUrl] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [fullscreen, setFullscreen] = useState(false);
  const { toast } = useToast();
  const pages = Math.max(pageCount || 1, 1);

  useEffect(() => {
    setPage(Math.min(Math.max(initialPage || 1, 1), pages));
  }, [documentId, initialPage, pages]);

  useEffect(() => {
    let active = true;
    let objectUrl;
    setLoading(true);
    setError(null);
    client.get(`/documents/${documentId}/preview?page=${page}`, { responseType: 'blob' })
      .then((response) => {
        if (!active) return;
        objectUrl = URL.createObjectURL(response.data);
        setUrl(objectUrl);
      })
      .catch((err) => {
        if (active) {
          setUrl(null);
          setError(apiError(err));
        }
      })
      .finally(() => { if (active) setLoading(false); });
    return () => {
      active = false;
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [documentId, page]);

  const download = async () => {
    try {
      const response = await client.get(`/documents/${documentId}/download`, { responseType: 'blob' });
      const downloadUrl = URL.createObjectURL(response.data);
      const anchor = document.createElement('a');
      anchor.href = downloadUrl;
      anchor.download = filename;
      anchor.click();
      setTimeout(() => URL.revokeObjectURL(downloadUrl), 1000);
    } catch (err) {
      toast(apiError(err), 'error');
    }
  };

  const image = loading
    ? <div className="preview-message"><LoaderCircle className="spin" size={20} />Loading secure preview…</div>
    : error
      ? <div className="preview-message preview-error"><FileWarning size={21} /><span>{error}</span></div>
      : <img className="preview-image" src={url} alt={`Page ${page} of ${filename}`} style={{ transform: `scale(${zoom})` }} />;

  return (
    <>
      <section className="card preview-card">
        <div className="card-heading preview-toolbar">
          <div>
            <h2 className="section-title">Original document</h2>
            <p className="section-subtitle">Private preview · Page {page} of {pages}</p>
          </div>
          <div className="toolbar-actions">
            <button type="button" className="icon-button" onClick={() => setZoom((value) => Math.max(.6, +(value - .1).toFixed(1)))} aria-label="Zoom out" disabled={zoom <= .6}><Minus size={16} /></button>
            <span className="zoom-label">{Math.round(zoom * 100)}%</span>
            <button type="button" className="icon-button" onClick={() => setZoom((value) => Math.min(1.8, +(value + .1).toFixed(1)))} aria-label="Zoom in" disabled={zoom >= 1.8}><Plus size={16} /></button>
            <button type="button" className="icon-button" onClick={() => setFullscreen(true)} aria-label="Open full-screen preview"><Expand size={16} /></button>
            <button type="button" className="icon-button" onClick={download} aria-label="Download original document"><Download size={16} /></button>
          </div>
        </div>
        <div className="preview-viewport">{image}</div>
        <div className="preview-pagination">
          <button type="button" className="btn btn-sm" onClick={() => setPage((value) => Math.max(1, value - 1))} disabled={page <= 1}><ChevronLeft size={15} />Previous</button>
          <span className="small muted">Page {page} / {pages}</span>
          <button type="button" className="btn btn-sm" onClick={() => setPage((value) => Math.min(pages, value + 1))} disabled={page >= pages}>Next<ChevronRight size={15} /></button>
        </div>
      </section>
      {fullscreen && (
        <div className="modal-backdrop" role="presentation" onClick={() => setFullscreen(false)}>
          <section className="preview-fullscreen" role="dialog" aria-modal="true" aria-label={`Preview ${filename}`} onClick={(event) => event.stopPropagation()}>
            <div className="preview-fullscreen-head">
              <strong className="truncate">{filename}</strong>
              <div className="toolbar-actions">
                <button type="button" className="icon-button" onClick={() => setZoom((value) => Math.max(.6, +(value - .1).toFixed(1)))} aria-label="Zoom out"><Minus size={16} /></button>
                <span className="zoom-label">{Math.round(zoom * 100)}%</span>
                <button type="button" className="icon-button" onClick={() => setZoom((value) => Math.min(1.8, +(value + .1).toFixed(1)))} aria-label="Zoom in"><Plus size={16} /></button>
                <button type="button" className="btn btn-sm" onClick={() => setFullscreen(false)}>Close</button>
              </div>
            </div>
            <div className="preview-viewport fullscreen-viewport">{image}</div>
            <div className="preview-pagination">
              <button type="button" className="btn btn-sm" onClick={() => setPage((value) => Math.max(1, value - 1))} disabled={page <= 1}><ChevronLeft size={15} />Previous</button>
              <span className="small muted">Page {page} / {pages}</span>
              <button type="button" className="btn btn-sm" onClick={() => setPage((value) => Math.min(pages, value + 1))} disabled={page >= pages}>Next<ChevronRight size={15} /></button>
            </div>
          </section>
        </div>
      )}
    </>
  );
}
