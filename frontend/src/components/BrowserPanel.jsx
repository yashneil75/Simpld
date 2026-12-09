import { useEffect, useRef, useState } from 'react';
import { BACK } from './icons.jsx';

/* One chat's browser, which the AI drives (electron/browser.cjs) and the person
 * can use too. Its session (partition) is the chat's own. It stays mounted in
 * one place while hidden (popup closed, another tab or chat): the page keeps its
 * place, and the AI can keep working in it, out of sight. Shown, CSS lays it
 * over the workspace popup's body. */

const START = 'about:blank';

function address(text) {
  const value = text.trim();
  if (!value) return null;
  if (/^https?:\/\//i.test(value)) return value;
  // Something like a host name goes to that site; anything else is a search.
  if (/^[^\s/]+\.[^\s/]{2,}(\/\S*)?$/.test(value)) return `https://${value}`;
  return `https://duckduckgo.com/?q=${encodeURIComponent(value)}`;
}

export default function BrowserPanel({ hidden, partition }) {
  const view = useRef(null);
  const [url, setUrl] = useState('');
  const [typed, setTyped] = useState(null);
  const [loading, setLoading] = useState(false);
  const [history, setHistory] = useState({ back: false, forward: false });

  useEffect(() => {
    const element = view.current;
    if (!element) return undefined;
    const sync = () => {
      try {
        const current = element.getURL();
        setUrl(current === START ? '' : current);
        setHistory({ back: element.canGoBack(), forward: element.canGoForward() });
      } catch { /* not attached yet */ }
    };
    const start = () => setLoading(true);
    const stop = () => { setLoading(false); sync(); };
    element.addEventListener('did-navigate', sync);
    element.addEventListener('did-navigate-in-page', sync);
    element.addEventListener('did-start-loading', start);
    element.addEventListener('did-stop-loading', stop);
    return () => {
      element.removeEventListener('did-navigate', sync);
      element.removeEventListener('did-navigate-in-page', sync);
      element.removeEventListener('did-start-loading', start);
      element.removeEventListener('did-stop-loading', stop);
    };
  }, []);

  function go(event) {
    event.preventDefault();
    const target = address(typed ?? url);
    if (!target) return;
    setTyped(null);
    view.current?.loadURL(target).catch(() => {});
  }

  return (
    <section className={`browser-panel${hidden ? ' is-offstage' : ' is-shown'}`} aria-label="Browser" aria-hidden={hidden}>
      <form className="browser-bar" onSubmit={go}>
        <button type="button" className="side-icon" aria-label="Back" title="Back" disabled={!history.back} onClick={() => view.current?.goBack()}>{BACK}</button>
        <button type="button" className="side-icon browser-forward" aria-label="Forward" title="Forward" disabled={!history.forward} onClick={() => view.current?.goForward()}>{BACK}</button>
        <button type="button" className="side-icon" aria-label={loading ? 'Stop' : 'Reload'} title={loading ? 'Stop' : 'Reload'} disabled={!url} onClick={() => (loading ? view.current?.stop() : view.current?.reload())}>{loading ? '×' : '↻'}</button>
        <input
          className="browser-address"
          aria-label="Address"
          placeholder="Search or type an address"
          value={typed ?? url}
          onChange={(event) => setTyped(event.target.value)}
          onBlur={() => setTyped(null)}
          spellCheck={false}
        />
      </form>
      <div className="browser-page">
        {loading && <div className="browser-progress" aria-hidden="true" />}
        <webview ref={view} src={START} partition={partition} className="browser-view" />
        {!url && !loading && <div className="browser-empty"><div><strong>This chat’s browser</strong><p>Pages the AI opens show up here. You can browse too; sign-ins stay with this chat.</p></div></div>}
      </div>
    </section>
  );
}
