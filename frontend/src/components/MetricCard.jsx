import React from 'react';
import { ArrowDownRight, ArrowUpRight } from 'lucide-react';

export default function MetricCard({ label, value, detail, icon: Icon, tone = 'purple', trend }) {
  return (
    <section className="card metric-card">
      <div className="metric-top">
        <span className={`metric-icon tone-${tone}`}><Icon size={18} strokeWidth={1.9} /></span>
        {trend && (
          <span className={`metric-trend ${trend.direction === 'down' ? 'trend-down' : 'trend-up'}`}>
            {trend.direction === 'down' ? <ArrowDownRight size={14} /> : <ArrowUpRight size={14} />}
            {trend.label}
          </span>
        )}
      </div>
      <div className="metric-value">{value}</div>
      <div className="metric-label">{label}</div>
      {detail && <div className="metric-detail">{detail}</div>}
    </section>
  );
}
