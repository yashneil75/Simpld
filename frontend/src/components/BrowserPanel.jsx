import { useCallback, useEffect, useRef, useState } from 'react';
import { BACK, CLOSE, PLUS } from './icons.jsx';

/* One chat's browser, with tabs, which the AI drives (electron/browser.cjs, through
 * chrome-devtools-mcp) and the person can use too. Every tab is a <webview> in the
 * chat's own session (partition). It stays mounted in one place while hidden
 * (popup closed, another tab or chat): pages keep their place, and the AI can keep
 * working in them, out of sight. Shown, CSS lays it over the workspace popup's body.
 * Tabs behind the selected one stay laid out under it, so they still paint and the
 * AI can read and screenshot them. */

const START = 'about:blank';
const newTabId = () => `t${Math.random().toString(36).slice(2, 12)}`;

// A tab the AI clicks in takes keyboard focus (with no focus event on its element).
// When that tab is out of sight, focus goes back to what the person was in, so they
// can keep typing there.
const outOfSight = (element) => element?.tagName === 'WEBVIEW'
  && (element.classList.contains('is-background') || !!element.closest('.is-offstage'));
if (typeof document !== 'undefined') {
  document.addEventListener('focusout', (event) => {
    const from = event.target;
    if (from.tagName === 'WEBVIEW') return;
    setTimeout(() => { if (outOfSight(document.activeElement) && from.isConnected) from.focus(); }, 0);
  });
}

function address(text) {
  const value = text.trim();
  if (!value) return null;
  if (/^https?:\/\//i.test(value)) return value;
  // Something like a host name goes to that site; anything else is a search.
  if (/^[^\s/]+\.[^\s/]{2,}(\/\S*)?$/.test(value)) return `https://${value}`;
  return `https://duckduckgo.com/?q=${encodeURIComponent(value)}`;
}

// One tab's webview; reports what it shows (address, title, loading, history) up.
function TabView({ tab, partition, selected, onState, register }) {
  const view = useRef(null);

  useEffect(() => {
    const element = view.current;
    if (!element) return undefined;
    register(tab.id, element);
    const sync = (extra = {}) => {
      try {
        const url = element.getURL();
        onState(tab.id, { url: url === START ? '' : url, title: element.getTitle(), back: element.canGoBack(), forward: element.canGoForward(), ...extra });
        return true;
      } catch {
        return false; // not ready yet
      }
    };
    // A restored tab gets its pages back before its events reach this element:
    // read its state once it has loaded one (polled for up to 10 seconds).
    let tries = 0;
    const poll = setInterval(() => { if ((sync() && !element.isLoading() && element.getURL()) || ++tries > 40) clearInterval(poll); }, 250);
    const handlers = {
      'dom-ready': () => sync(),
      'did-navigate': () => sync(),
      'did-navigate-in-page': () => sync(),
      'page-title-updated': () => sync(),
      'did-start-loading': () => onState(tab.id, { loading: true }),
      'did-stop-loading': () => sync({ loading: false }),
    };
    for (const [name, handler] of Object.entries(handlers)) element.addEventListener(name, handler);
    return () => {
      clearInterval(poll);
      for (const [name, handler] of Object.entries(handlers)) element.removeEventListener(name, handler);
      register(tab.id, null);
    };
  }, [tab.id, onState, register]);

  // The main process reads the tab's id from this first address, then starts it on
  // its real first page, or puts a restored tab's saved pages back (browser.cjs).
  return <webview ref={view} src={`about:blank#simpld-tab=${tab.id}`} partition={partition}
    className={`browser-view${selected ? '' : ' is-background'}`} />;
}

export default function BrowserPanel({ hidden, chat }) {
  const partition = `persist:simpld-chat-${chat}`;
  const [tabs, setTabs] = useState(null); // [{ id }]
  const [selected, setSelected] = useState(null);
  const [states, setStates] = useState({}); // tab id -> { url, title, loading, back, forward }
  const [typed, setTyped] = useState(null);
  const views = useRef(new Map());

  const register = useCallback((id, element) => {
    if (element) views.current.set(id, element); else views.current.delete(id);
  }, []);
  const onState = useCallback((id, patch) => setStates((current) => ({ ...current, [id]: { ...current[id], ...patch } })), []);

  // Open with the chat's saved tabs, or one blank tab.
  useEffect(() => {
    let cancelled = false;
    (window.electron.browserTabs?.(chat) ?? Promise.resolve({ tabs: [] })).then((saved) => {
      if (cancelled) return;
      if (saved.tabs.length) {
        setTabs(saved.tabs.map((tab) => ({ id: tab.id })));
        setStates(Object.fromEntries(saved.tabs.map((tab) => [tab.id, { url: tab.url, title: tab.title }])));
        setSelected(saved.active ?? saved.tabs[0].id);
      } else {
        const id = newTabId();
        setTabs([{ id }]);
        setSelected(id);
      }
    }).catch(console.error);
    return () => { cancelled = true; };
  }, [chat]);

  const select = useCallback((id) => {
    setSelected(id);
    setTyped(null);
    window.electron.browserTabSelected?.(chat, id).catch(console.error);
  }, [chat]);

  const close = useCallback((id) => {
    setTabs((list) => {
      if (!list || list.length <= 1) return list;
      const index = list.findIndex((tab) => tab.id === id);
      const next = list.filter((tab) => tab.id !== id);
      setSelected((current) => (current === id ? next[Math.max(0, index - 1)].id : current));
      return next;
    });
    window.electron.browserTabClosed?.(chat, id).catch(console.error);
  }, [chat]);

  // A new tab; the main process knows the page a tab the AI opens starts on.
  const open = useCallback((id, background) => {
    setTabs((list) => [...(list ?? []), { id }]);
    if (!background) select(id);
  }, [select]);

  // The AI opens, closes and switches this chat's tabs.
  useEffect(() => window.electron.onBrowserTab?.((kind, conversation, id, _url, background) => {
    if (conversation !== chat) return;
    if (kind === 'new') open(id, background);
    else if (kind === 'close') close(id);
    else if (kind === 'select') select(id);
  }), [chat, open, close, select]);

  const view = views.current.get(selected);
  const state = states[selected] ?? {};
  const url = state.url ?? '';

  function go(event) {
    event.preventDefault();
    const target = address(typed ?? url);
    if (!target) return;
    setTyped(null);
    view?.loadURL(target).catch(() => {});
  }

  return (
    <section className={`browser-panel${hidden ? ' is-offstage' : ' is-shown'}`} aria-label="Browser" aria-hidden={hidden}>
      <div className="browser-tabs" role="tablist" aria-label="Tabs">
        {(tabs ?? []).map((tab) => {
          const info = states[tab.id] ?? {};
          const label = (info.url && (info.title || info.url)) || 'New tab';
          return (
            <div key={tab.id} className={`browser-tab${tab.id === selected ? ' is-selected' : ''}`}>
              <button type="button" role="tab" aria-selected={tab.id === selected} className="browser-tab-main" title={info.url || label} onClick={() => select(tab.id)}>
                {info.loading && <span className="browser-tab-dot" aria-hidden="true" />}
                <span>{label}</span>
              </button>
              {tabs.length > 1 && <button type="button" className="browser-tab-close" aria-label={`Close ${label}`} title="Close tab" onClick={() => close(tab.id)}>{CLOSE}</button>}
            </div>
          );
        })}
        <button type="button" className="browser-tab-new" aria-label="New tab" title="New tab" onClick={() => open(newTabId(), false)}>{PLUS}</button>
      </div>
      <form className="browser-bar" onSubmit={go}>
        <button type="button" className="side-icon" aria-label="Back" title="Back" disabled={!state.back} onClick={() => view?.goBack()}>{BACK}</button>
        <button type="button" className="side-icon browser-forward" aria-label="Forward" title="Forward" disabled={!state.forward} onClick={() => view?.goForward()}>{BACK}</button>
        <button type="button" className="side-icon" aria-label={state.loading ? 'Stop' : 'Reload'} title={state.loading ? 'Stop' : 'Reload'} disabled={!url} onClick={() => (state.loading ? view?.stop() : view?.reload())}>{state.loading ? '×' : '↻'}</button>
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
        {state.loading && <div className="browser-progress" aria-hidden="true" />}
        {(tabs ?? []).map((tab) => (
          <TabView key={tab.id} tab={tab} partition={partition} selected={tab.id === selected}
            onState={onState} register={register} />
        ))}
        {!url && !state.loading && <div className="browser-empty"><div><strong>This chat’s browser</strong><p>Pages the AI opens show up here. You can browse too; sign-ins stay with this chat.</p></div></div>}
      </div>
    </section>
  );
}
