import { Component } from 'react';
import TitleControls from './TitleControls.jsx';

/* Keeps one page's crash (say, a connector saved in a shape nobody expected)
 * from blanking the whole app: the page is replaced by a calm note and a way
 * to try again, while the sidebar keeps working. */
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
      <div className="pane lib-pane">
        <div className="bar"><TitleControls side="start" /><div className="bar-drag" data-tauri-drag-region /><TitleControls side="end" /></div>
        <div className="lib-scroll">
          <div className="lib">
            <div className="lib-empty">
              <h2>This page hit a problem</h2>
              <p>Something on it couldn’t be shown. Your {this.props.what ?? 'settings'} are fine. Try again, and if it keeps happening, restart Simpld.</p>
              <div className="lib-empty-actions">
                <button type="button" className="btn btn-primary" onClick={() => this.setState({ failed: false })}>Try again</button>
              </div>
            </div>
          </div>
        </div>
      </div>
    );
  }
}
