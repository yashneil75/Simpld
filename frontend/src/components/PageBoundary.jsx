import { Component } from 'react';

/* Keeps one settings page's crash (say, a connector saved in a shape nobody
 * expected) from blanking the whole app: the page is replaced by a calm note and
 * a way to try again, while the rest of Settings keeps working. */
export default class PageBoundary extends Component {
  constructor(props) {
    super(props);
    this.state = { failed: false };
  }

  static getDerivedStateFromError() {
    return { failed: true };
  }

  componentDidCatch(error, info) {
    console.error(error, info?.componentStack);
  }

  render() {
    if (!this.state.failed) return this.props.children;
    return (
      <div className="set-empty" role="alert">
        <h3>This page hit a problem</h3>
        <p>Something on it couldn’t be shown. Your {this.props.what ?? 'settings'} are fine. Try again, and if it keeps happening, restart Simpld.</p>
        <div className="set-empty-actions">
          <button type="button" className="btn" onClick={() => this.setState({ failed: false })}>Try again</button>
        </div>
      </div>
    );
  }
}
