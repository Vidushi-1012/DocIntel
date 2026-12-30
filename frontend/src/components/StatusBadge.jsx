import React from 'react';
import { statusLabel } from '../utils/format';

export default function StatusBadge({ status, subtle = false }) {
  const normalized = (status || 'uploaded').toLowerCase();
  const cls = subtle ? `badge badge-subtle badge-${normalized}` : `badge badge-${normalized}`;
  return <span className={cls}><span className="badge-dot" aria-hidden="true" />{statusLabel(status || 'uploaded')}</span>;
}
