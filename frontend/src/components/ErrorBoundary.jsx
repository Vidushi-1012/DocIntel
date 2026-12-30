import React from 'react';
import { formatError } from '../utils/error';

export default class ErrorBoundary extends React.Component {
  constructor(props) {
    super(props);
    this.state = { error: null };
  }

  static getDerivedStateFromError(error) {
    return { error };
  }

  componentDidCatch(error, info) {
    console.error('Application error:', error, info?.componentStack);
  }

  handleReset = () => window.location.reload();

  handleDashboard = () => window.location.assign('/');

  render() {
    if (!this.state.error) return this.props.children;
    const message = formatError(this.state.error, 'An unexpected application error occurred.');
    return (
      <div className="auth-page">
        <div className="card auth-card" role="alert">
          <div className="auth-logo">
            <div className="brand-mark">!</div>
            <div>
              <div className="brand-name" style={{ color: 'var(--color-text)' }}>Something went wrong</div>
              <div className="brand-sub">The page hit an unexpected error, but your data is safe.</div>
            </div>
          </div>
          <div className="form-error" style={{ marginBottom: 16 }}>{message}</div>
          <div className="row">
            <button className="btn btn-primary" onClick={this.handleReset}>Reload application</button>
            <button className="btn" onClick={this.handleDashboard}>Return to dashboard</button>
          </div>
        </div>
      </div>
    );
  }
}
