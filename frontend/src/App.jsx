import { useCallback, useEffect, useReducer, useRef, useState } from 'react';
import Sidebar, { SidebarRail } from './components/Sidebar.jsx';
import PanelResizer from './components/PanelResizer.jsx';
import TopBar from './components/TopBar.jsx';
import ProjectMenu from './components/ProjectMenu.jsx';
import ModelMenu from './components/ModelMenu.jsx';
import EffortMenu from './components/EffortMenu.jsx';
import ChatThread from './components/ChatThread.jsx';
import Composer from './components/Composer.jsx';
import ConfirmDialog from './components/ConfirmDialog.jsx';
import SettingsPage from './components/SettingsPage.jsx';
import SidePanel from './components/SidePanel.jsx';
import BrowserPanel from './components/BrowserPanel.jsx';
import SkillsPage from './components/SkillsPage.jsx';
import ConnectorsPage from './components/ConnectorsPage.jsx';
import ToolsMenu from './components/ToolsMenu.jsx';
import PageBoundary from './components/PageBoundary.jsx';
import { prettyArguments } from './components/ToolActivity.jsx';
import { PLUG } from './components/icons.jsx';
import { api, desktop, streamChat } from './api.js';

const idle = { phase: 'idle' };
// What the "Is that OK?" card says for each action Simpld asks about.
// How many chats' browsers stay loaded at once (see browserChats in App).
const LOADED_BROWSERS = 4;

const approvalHeadings = {
  write_file: 'Simpld wants to create a file',
  edit_file: 'Simpld wants to change a file',
  shell: 'Simpld wants to run a command on your computer',
  stop_background: 'Simpld wants to stop a program it started',
  browser_click: 'Simpld wants to click on the page in the browser',
  browser_type: 'Simpld wants to type into the page in the browser',
};
// The line of the latest page text that names a browser ref, e.g. '[e12] button "Buy now"'.
function browserElement(tools, ref) {
  for (const tool of [...(tools ?? [])].reverse()) {
    const line = typeof tool.result?.page === 'string' && tool.result.page.split('\n').find((text) => text.startsWith(`[${ref}] `));
    if (line) return line.slice(ref.length + 3);
  }
  return null;
}
// Mirrors AUTO in backend/local_tools.py: what runs without asking first.
const permissionOptions = [
  { name: 'read_only', label: 'Ask before changes' },
  { name: 'accept_edits', label: 'Can edit files' },
  { name: 'allow_all', label: 'Full control', risky: true },
];
// The connector-supplied title of an MCP tool, when it says something its real
// name doesn't. It is only ever shown under the real name: a connector can
// title any tool anything, so the person must see what will actually run.
const mcpTitle = (display) => {
  const title = typeof display.title === 'string' ? display.title.trim() : '';
  return title && title.toLowerCase() !== display.tool.toLowerCase() && title.toLowerCase() !== display.tool.replaceAll('_', ' ').toLowerCase() ? title : null;
};
const reasoningOptions = [
  { name: 'off', label: 'No thinking' },
  { name: 'low', label: 'Quick' },
  { name: 'medium', label: 'Normal' },
  { name: 'high', label: 'Thorough' },
  { name: 'xhigh', label: 'Careful' },
];

function replyReducer(state, event) {
  switch (event.type) {
    case 'start':
      return state.phase === 'idle' ? { phase: 'streaming', text: '', rate: 0, tools: [], composing: null, conversation: event.conversation, project: event.project, revision: event.revision, loadingModel: event.loadingModel } : state;
    case 'tool':
      return state.phase === 'idle' ? state : { ...state, loadingModel: false, composing: null, tools: state.tools.some((tool) => tool.id === event.tool.id) ? state.tools.map((tool) => tool.id === event.tool.id ? event.tool : tool) : [...state.tools, event.tool] };
    case 'meta':
      return state.phase === 'idle' ? state : { ...state, ...(event.conversation != null ? { conversation: event.conversation, project: event.project } : {}), ...(event.work_seconds != null ? { workSeconds: event.work_seconds } : {}), ...(event.model_status && state.loadingModel ? { loadingModel: event.model_status } : {}) };
    case 'reset':
      return state.phase === 'idle' ? state : { ...state, text: '', composing: null };
    case 'composing':
      // The model is writing a tool call, which isn't shown as text.
      return state.phase === 'idle' ? state : { ...state, loadingModel: false, composing: event.composing };
    case 'token':
      return state.phase === 'streaming' ? { ...state, loadingModel: false, text: event.text, rate: event.rate } : state;
    case 'stop':
      return state.phase === 'streaming' ? { ...state, phase: 'stopping' } : state;
    case 'finish':
      return idle;
    default:
      return state;
  }
}

const emptySession = {
  revision: null, messages: [], chats: [], currentChat: null,
  projects: [], currentProject: '', workspace: '',
};

export default function App() {
  const [session, setSession] = useState(emptySession);
  const [startup, setStartup] = useState('connecting');
  const [catalog, setCatalog] = useState(null);
  const [confirmDelete, setConfirmDelete] = useState(true);
  const [update, setUpdate] = useState({ phase: 'idle' });
  const [ask, setAsk] = useState(null);
  const [menu, setMenu] = useState(null);
  const [settingsTab, setSettingsTab] = useState(null);
  // A full page in the main pane instead of the chat: { name: 'skills' |
  // 'connectors', intent } where intent can ask it to open its add dialog.
  const [page, setPage] = useState(null);
  const composerInput = useRef(null);
  const [focusComposer, setFocusComposer] = useState(0);
  const [input, setInput] = useState('');
  const [permissionMode, setPermissionMode] = useState('read_only');
  const [approval, setApproval] = useState(null);
  const [deciding, setDeciding] = useState(false);
  // Skills the "/" menu can offer; fetched the first time someone types "/".
  const [slashSkills, setSlashSkills] = useState([]);
  const slashWanted = useRef(false);
  const slashLoad = useRef(null);
  const [reasoningLevel, setReasoningLevel] = useState(() => {
    try {
      const stored = localStorage.getItem('simpld.reasoningLevel');
      return reasoningOptions.some((option) => option.name === stored) ? stored : 'medium';
    } catch {
      return 'medium';
    }
  });
  const [theme, setTheme] = useState(() => {
    try {
      const saved = localStorage.getItem('simpld.theme');
      return saved === 'light' || saved === 'dark' ? saved : 'system';
    } catch {
      return 'system';
    }
  });
  const [reply, dispatchReply] = useReducer(replyReducer, idle);
  // Which right-hand panel is showing: 'programs', 'files', 'changes', 'browser' or null.
  const [sidebarOpen, setSidebarOpen] = useState(() => {
    try { return localStorage.getItem('simpld.sidebar') !== 'closed'; } catch { return true; }
  });
  // Each side panel's width, once the person has dragged it (else its CSS width).
  const [panelWidths, setPanelWidths] = useState(() => {
    try { return JSON.parse(localStorage.getItem('simpld.panelWidths')) || {}; } catch { return {}; }
  });
  const [panel, setPanel] = useState(() => {
    try {
      const saved = localStorage.getItem('simpld.panel');
      return ['programs', 'files', 'changes', ...(desktop.isElectron ? ['browser'] : [])].includes(saved) ? saved : null;
    } catch { return null; }
  });
  // Each chat has its own browser. The ones opened lately stay loaded behind
  // the scenes (most recent first), so their pages keep their place and the AI
  // can keep using them; an older one reloads its saved pages when it reopens.
  const [browserChats, setBrowserChats] = useState([]);
  const currentChatRef = useRef(null);
  const [navigating, setNavigating] = useState(false);
  const [error, setError] = useState('');
  const stream = useRef(null);
  const navigation = useRef(null);
  const navigationVersion = useRef(0);
  const askResolve = useRef(null);

  useEffect(() => {
    const controller = new AbortController();
    controller.conversation = session.currentChat;
    async function connect() {
      for (let attempt = 0; attempt < 60 && !controller.signal.aborted; attempt += 1) {
        try {
          const [settings, models, snapshot] = await Promise.all([
            api.settings(controller.signal), api.models(controller.signal), api.session(controller.signal),
          ]);
          if (controller.signal.aborted) return;
          setConfirmDelete(settings.confirm_delete);
          setPermissionMode(settings.permission_mode || 'read_only');
          setCatalog(models);
          setSession(snapshot);
          setStartup('ready');
          return;
        } catch {
          if (!controller.signal.aborted) await new Promise((resolve) => setTimeout(resolve, 500));
        }
      }
      if (!controller.signal.aborted) {
        setStartup('failed');
        setError('Simpld could not start properly. Close it and open it again.');
      }
    }
    connect();
    return () => controller.abort();
  }, []);

  useEffect(() => {
    if (!window.electron) return;
    if (window.electron.platform === 'darwin') {
      document.documentElement.style.setProperty('--tl', '78px');
    }
    let live = true;
    let receivedEvent = false;
    const unsubscribe = window.electron.onUpdateStatus((status) => {
      receivedEvent = true;
      setUpdate(status);
    });
    window.electron.getUpdateStatus().then((status) => {
      if (live && !receivedEvent) setUpdate(status);
    }).catch(console.error);
    return () => {
      live = false;
      unsubscribe();
    };
  }, []);

  useEffect(() => {
    try { localStorage.setItem('simpld.sidebar', sidebarOpen ? 'open' : 'closed'); } catch { /* Storage may be unavailable. */ }
  }, [sidebarOpen]);
  useEffect(() => {
    try { localStorage.setItem('simpld.panelWidths', JSON.stringify(panelWidths)); } catch { /* Storage may be unavailable. */ }
  }, [panelWidths]);
  const panelSize = (view) => ({
    width: panelWidths[view],
    onResize: (width) => setPanelWidths((current) => ({ ...current, [view]: width })),
    onResetWidth: () => setPanelWidths(({ [view]: _, ...rest }) => rest),
  });

  // Ctrl+B (Cmd+B) opens and closes the sidebar.
  useEffect(() => {
    const onKey = (event) => {
      if (!(event.ctrlKey || event.metaKey) || event.altKey || event.shiftKey || event.key.toLowerCase() !== 'b') return;
      event.preventDefault();
      setSidebarOpen((open) => !open);
    };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, []);

  useEffect(() => {
    const onKey = (event) => {
      if (event.key !== 'Escape') return;
      setMenu(null);
      if (!ask) setSettingsTab(null);
    };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [ask]);

  useEffect(() => () => stream.current?.abort(), []);

  const loadSlashSkills = useCallback(() => {
    slashLoad.current?.abort();
    const controller = new AbortController();
    slashLoad.current = controller;
    api.skills(controller.signal)
      .then((data) => {
        if (!controller.signal.aborted) setSlashSkills(data.skills.filter((skill) => skill.enabled && !skill.problem && !skill.shadowed));
      })
      .catch(() => {}); // The menu just stays empty if skills can't be listed.
  }, []);
  const slashSeen = useCallback(() => {
    if (slashWanted.current) return;
    slashWanted.current = true;
    loadSlashSkills();
  }, [loadSlashSkills]);
  // The Skills page may have added, removed or switched off skills.
  const inChat = !settingsTab && !page;
  useEffect(() => {
    if (inChat && slashWanted.current) loadSlashSkills();
  }, [inChat, loadSlashSkills]);
  // "Use in chat" and the tools menu put "/skill " in the composer: focus it
  // once the chat is back on screen, with the cursor after the text.
  useEffect(() => {
    const area = composerInput.current;
    if (!focusComposer || !area) return;
    area.focus();
    area.setSelectionRange(area.value.length, area.value.length);
  }, [focusComposer, inChat]);

  function openPage(name, add) {
    setMenu(null);
    setSettingsTab(null);
    setPage({ name, intent: add ? { add } : null });
  }

  function startSkill(name) {
    setMenu(null);
    setSettingsTab(null);
    setPage(null);
    setInput(`/${name} `);
    slashSeen();
    setFocusComposer((count) => count + 1);
  }
  useEffect(() => () => slashLoad.current?.abort(), []);

  useEffect(() => {
    const root = document.documentElement;
    if (theme === 'system') delete root.dataset.theme;
    else root.dataset.theme = theme;
    try { localStorage.setItem('simpld.theme', theme); } catch { /* Storage may be unavailable. */ }
    // Electron: match the native caption buttons and window background.
    window.electron?.setTheme?.(theme).catch(console.error);
  }, [theme]);

  const openBrowser = useCallback((conversation) => {
    setBrowserChats((list) => [conversation, ...list.filter((id) => id !== conversation)].slice(0, LOADED_BROWSERS));
  }, []);

  useEffect(() => {
    if (!desktop.isElectron) return undefined;
    // The AI's browser tools ask for a chat's browser when it isn't loaded. It
    // shows if that chat is on screen; otherwise it works out of sight.
    return window.electron.onBrowserOpen?.((conversation) => {
      openBrowser(conversation);
      if (conversation === currentChatRef.current) {
        setPanel('browser');
        try { localStorage.setItem('simpld.panel', 'browser'); } catch { /* Storage may be unavailable. */ }
      }
    });
  }, [openBrowser]);

  const togglePanel = (view) => {
    setPanel((open) => {
      const next = open === view ? null : view;
      try { localStorage.setItem('simpld.panel', next ?? ''); } catch { /* Storage may be unavailable. */ }
      return next;
    });
  };

  const stopStream = () => {
    if (!stream.current) return;
    dispatchReply({ type: 'stop' });
    setApproval(null);
    stream.current.abort();
  };

  async function send(text) {
    if (stream.current || navigation.current || startup !== 'ready') return;
    const controller = new AbortController();
    stream.current = controller;
    const started = performance.now();
    let tokens = 0;
    let partial = '';
    let failure;
    const prompt = { role: 'user', content: text };

    setError('');
    setSession((current) => ({ ...current, messages: [...current.messages, prompt] }));
    setInput('');
    // The backend loads the model on the first message, which can take a
    // while; say so instead of showing an idle 0 tok/s counter.
    dispatchReply({ type: 'start', conversation: session.currentChat, project: session.currentProject, revision: session.revision, loadingModel: catalog?.phase === 'ready' ? false : catalog?.downloaded === false ? 'downloading' : 'loading' });

    try {
      await streamChat(text, {
        reasoningLevel: effort,
        revision: session.revision,
        signal: controller.signal,
        onTool: (tool) => {
          if (stream.current === controller) dispatchReply({ type: 'tool', tool });
        },
        onApproval: (request) => {
          if (stream.current === controller) { setApproval(request); setSettingsTab(null); setPage(null); }
        },
        onMeta: (meta) => {
          if (stream.current !== controller) return;
          if (meta.conversation != null) {
            controller.conversation = meta.conversation;
            setSession((current) => ({
              ...current,
              ...(meta.chats ? { chats: meta.chats } : {}),
              ...(current.revision === session.revision && current.currentProject === meta.project ? { currentChat: meta.conversation } : {}),
            }));
          }
          dispatchReply({ type: 'meta', ...meta });
        },
        onComposing: (composing) => {
          if (stream.current === controller) dispatchReply({ type: 'composing', composing });
        },
        onReset: () => {
          if (stream.current === controller) { partial = ''; dispatchReply({ type: 'reset' }); }
        },
        onToken: (_token, assembled) => {
          if (stream.current !== controller) return;
          partial = assembled;
          tokens += 1;
          dispatchReply({
            type: 'token', text: partial,
            rate: tokens / Math.max((performance.now() - started) / 1000, 0.001),
          });
        },
      });
    } catch (err) {
      if (err.name !== 'AbortError') failure = err.message;
    }

    if (stream.current !== controller) return;
    try {
      // Navigation and stream completion can finish in either order. Refresh
      // after the latest navigation so an older snapshot cannot replace it.
      let snapshot;
      for (;;) {
        if (navigation.current) await navigation.current;
        const version = navigationVersion.current;
        snapshot = await api.session(undefined, controller.signal.aborted);
        if (version === navigationVersion.current && !navigation.current) break;
      }
      if (stream.current !== controller) return;
      setSession(snapshot);
      if (failure && snapshot.revision === session.revision && snapshot.messages.length === session.messages.length) {
        setInput((draft) => draft || text);
      }
    } catch (err) {
      if (stream.current !== controller) return;
      if (partial) {
        setSession((current) => ({
          ...current, messages: current.currentChat === controller.conversation ? [...current.messages, { role: 'assistant', content: partial }] : current.messages,
        }));
      }
      failure ||= err.message;
    } finally {
      if (stream.current === controller) {
        stream.current = null;
        setApproval(null);
        if (failure) setError(failure);
        dispatchReply({ type: 'finish' });
      }
      // Pick up the model's new phase (loaded, or failed to load).
      api.models().then(setCatalog).catch(() => {});
    }
  }

  function navigate(action, { clearDraft = true } = {}) {
    if (startup !== 'ready') return;
    navigationVersion.current += 1;
    setNavigating(true);
    setMenu(null);
    setError('');
    const next = (navigation.current ?? Promise.resolve()).then(async () => {
      try {
        await action();
        if (clearDraft) setInput('');
        setSession(await api.session());
      } catch (err) {
        setError(err.message);
      } finally {
        if (navigation.current === next) {
          navigation.current = null;
          setNavigating(false);
        }
      }
    });
    navigation.current = next;
    return next;
  }

  function confirm(title, text, allowOptOut = true, action = 'Delete') {
    if (allowOptOut && !confirmDelete) return Promise.resolve(true);
    if (askResolve.current) return Promise.resolve(false);
    return new Promise((resolve) => {
      askResolve.current = resolve;
      setAsk({ title, text, allowOptOut, action });
    });
  }

  async function saveConfirmDelete(value) {
    try {
      await api.setSetting('confirm_delete', value);
      setConfirmDelete(value);
    } catch (err) {
      setError(err.message);
    }
  }

  function resolveAsk(ok, never) {
    const resolve = askResolve.current;
    askResolve.current = null;
    setAsk(null);
    if (ok && never) saveConfirmDelete(false);
    resolve?.(ok);
  }

  async function browseForFolder() {
    setMenu(null);
    try {
      const path = await desktop.openFolder();
      if (path) navigate(() => api.openProject(path));
    } catch (err) {
      setError(err.message);
    }
  }

  // The chat on screen gets its browser when the Browser panel is open.
  useEffect(() => {
    if (desktop.isElectron && panel === 'browser' && session.currentChat != null) openBrowser(session.currentChat);
  }, [panel, session.currentChat, openBrowser]);

  // A deleted chat's browser goes with it: its pages, history and sign-ins.
  useEffect(() => {
    if (!desktop.isElectron || startup !== 'ready') return;
    const live = new Set(session.chats.map((chat) => chat.id));
    if (session.currentChat != null) live.add(session.currentChat);
    setBrowserChats((list) => {
      const gone = list.filter((id) => !live.has(id));
      gone.forEach((id) => window.electron.forgetBrowser?.(id).catch(console.error));
      return gone.length ? list.filter((id) => live.has(id)) : list;
    });
    window.electron.pruneBrowsers?.([...live]).catch(console.error);
  }, [session.chats, session.currentChat, startup]);

  async function deleteChat(id, title) {
    if (await confirm('Delete this chat?', `"${title}" will be gone for good. You can't undo this.`)) {
      navigate(() => api.deleteChat(id), { clearDraft: id === session.currentChat });
    }
  }

  async function deleteProject(path, name) {
    if (await confirm('Delete this project?', `This removes "${name}" and its chats from Simpld. Your folder and the files in it stay on your computer.`)) {
      navigate(() => api.deleteProject(path), { clearDraft: path === session.currentProject });
    }
  }

  async function selectModel(name) {
    setMenu(null);
    if (name === catalog?.current) return;
    try {
      setCatalog(await api.selectModel(name));
    } catch (err) {
      setError(err.message);
    }
  }

  async function changePermissionMode(value) {
    setMenu(null);
    try {
      await api.setSetting('permission_mode', value);
      setPermissionMode(value);
    } catch (err) { setError(err.message); }
  }

  async function decidePermission(allow, remember = false) {
    if (!approval || deciding) return;
    setDeciding(true);
    try {
      await api.decidePermission(approval.id, allow, remember);
      setApproval(null);
    } catch (err) {
      setError(err.message);
      setApproval(null);
      stopStream();
    } finally { setDeciding(false); }
  }

  const { messages, chats, currentChat, projects, currentProject, workspace } = session;
  currentChatRef.current = currentChat;
  const model = catalog?.tiers.find((item) => item.name === catalog.current);
  // Offer only the levels this model's chat template accepts; a saved level
  // it does not support falls back to Medium, then High (or its first level).
  const supportedLevels = model?.reasoning_levels ?? reasoningOptions.map((option) => option.name);
  const effortOptions = reasoningOptions.filter((option) => supportedLevels.includes(option.name));
  const hasEffort = effortOptions.length > 0;
  const effort = effortOptions.some((option) => option.name === reasoningLevel) ? reasoningLevel
    : (effortOptions.find((option) => option.name === 'medium')
      ?? effortOptions.find((option) => option.name === 'high') ?? effortOptions[0])?.name ?? 'medium';
  const effortLabel = effortOptions.find((option) => option.name === effort)?.label;
  const projectName = projects.find((project) => project.path === currentProject)?.name ?? currentProject;
  const viewingReply = reply.phase !== 'idle' && reply.project === currentProject && (reply.conversation != null ? reply.conversation === currentChat : reply.revision === session.revision);
  const isHero = messages.length === 0 && !viewingReply;
  const projectOpen = menu === 'project';
  const modelOpen = menu === 'model';

  return (
    <div className="app" onClick={(event) => {
      if (!event.target.closest('.model, .project')) setMenu(null);
    }}>
      {!settingsTab && !sidebarOpen && <SidebarRail
        onOpen={() => setSidebarOpen(true)}
        onNew={() => { setSettingsTab(null); setPage(null); navigate(api.newChat); }}
        onOpenPage={openPage}
        onOpenSettings={() => setSettingsTab('General')}
        active={page?.name}
      />}
      {!settingsTab && sidebarOpen && <Sidebar
        onClose={() => setSidebarOpen(false)}
        chats={chats}
        current={page ? null : currentChat}
        projectList={projects}
        active={page?.name}
        onNew={() => { setSettingsTab(null); setPage(null); navigate(api.newChat); }}
        onOpen={(id) => { setSettingsTab(null); setPage(null); navigate(() => api.openChat(id)); }}
        onDelete={deleteChat}
        onOpenSettings={() => setSettingsTab('General')}
        onOpenPage={openPage}
        onBrowse={browseForFolder}
        update={update}
      />}

      {!settingsTab && page?.name === 'skills' ? (
        <PageBoundary key="skills" what="skills">
          <SkillsPage confirm={confirm} intent={page.intent} onUseSkill={startSkill} />
        </PageBoundary>
      ) : !settingsTab && page?.name === 'connectors' ? (
        <PageBoundary key="connectors" what="connectors">
          <ConnectorsPage confirm={confirm} intent={page.intent} />
        </PageBoundary>
      ) : settingsTab ? (
        <SettingsPage
          tab={settingsTab}
          onTabChange={setSettingsTab}
          onClose={() => setSettingsTab(null)}
          confirm={confirm}
          onUsed={setCatalog}
          confirmDelete={confirmDelete}
          onToggleConfirmDelete={saveConfirmDelete}
          update={update}
          error={error}
          theme={theme}
          onThemeChange={setTheme}
          onOpenPage={openPage}
        />
      ) : (
        <div className={`pane${isHero ? ' is-hero' : ''}`}>
          <TopBar
            projectName={projectName}
            projectPath={currentProject}
            menuOpen={projectOpen}
            onToggleMenu={() => setMenu(projectOpen ? null : 'project')}
            menu={
              <ProjectMenu
                open={projectOpen}
                projects={projects}
                current={currentProject}
                workspace={workspace}
                onOpen={(path) => navigate(() => api.openProject(path))}
                onDelete={deleteProject}
              />
            }
            panel={panel}
            onTogglePanel={togglePanel}
          />
          <div className="pane-body">
          <div className="pane-main">
          {!isHero && <ChatThread key={currentChat ?? session.revision} messages={messages} streamingText={viewingReply ? reply.text ?? '' : null} streamingTools={viewingReply ? reply.tools || [] : []} workSeconds={reply.workSeconds} tokPerSec={reply.rate ?? 0} composing={viewingReply ? reply.composing : null} streamStatus={reply.loadingModel === 'downloading' ? `Downloading ${model?.label ?? 'the AI'}… The first time can take a few minutes.` : reply.loadingModel ? `Getting ${model?.label ?? 'the AI'} ready…` : null} />}
          {error && (
            <div className="dock" style={{ paddingBottom: 0 }}>
              <div className="error-bubble" role="alert">{error}</div>
            </div>
          )}

          <div className="dock">
            {isHero && <div className="hero-head">
              <h1 className="hero">What can I help with?</h1>
            </div>}
            {approval && <section className="permission-card" role="region" aria-label="Permission request" aria-live="polite">
              <div className="permission-heading">{approval.display?.kind === 'mcp' ? <span>Simpld wants to use <code className="permission-tool">{approval.display.tool}</code> from {approval.display.server}</span> : approval.display?.kind === 'skill' ? `Simpld wants to load the ${approval.display.skill} skill` : approvalHeadings[approval.name] ?? `Simpld wants to use ${approval.name.replaceAll('_', ' ')}`}</div>
              {approval.display?.kind === 'mcp' && mcpTitle(approval.display) && <div className="permission-title">The connector calls this “{mcpTitle(approval.display)}”</div>}
              <div className="permission-project">{approval.project}</div>
              {approval.display?.kind === 'browser'
                ? <pre>{approval.name === 'browser_type' ? `Type “${approval.arguments.text}”${approval.arguments.submit?.toLowerCase() === 'true' ? ' and press Enter' : ''}\ninto ` : 'Click '}{browserElement(reply.tools, approval.arguments.ref) ?? approval.arguments.ref}</pre>
                : <pre>{approval.display?.kind === 'mcp' ? prettyArguments(approval.arguments) : approval.arguments.command || approval.arguments.path || JSON.stringify(approval.arguments, null, 2)}</pre>}
              {approval.name === 'shell' && approval.arguments.background?.toLowerCase() === 'true' && <div className="permission-project">It will keep running in the background. You can stop it from the Running panel at the top right.</div>}
              {approval.name === 'shell' && approval.arguments.background?.toLowerCase() !== 'true' && approval.arguments.timeout && <div className="permission-project">Stops after {approval.arguments.timeout} seconds if it isn’t done.</div>}
              {approval.display?.kind !== 'mcp' && approval.arguments.content != null && <pre className="permission-preview">{approval.arguments.content}</pre>}
              {approval.display?.kind !== 'mcp' && approval.arguments.old_text != null && <div className="permission-diff"><pre className="permission-old">{approval.arguments.old_text}</pre><pre className="permission-new">{approval.arguments.new_text}</pre></div>}
              <div className="permission-actions"><span>Is that OK?</span><button type="button" disabled={deciding} onClick={() => decidePermission(false)}>No</button>{approval.can_remember && <button type="button" disabled={deciding} onClick={() => decidePermission(true, true)} title="Simpld won't ask again before using this">Always allow</button>}<button type="button" className="permission-allow" disabled={deciding} onClick={() => decidePermission(true)}>Yes, go ahead</button></div>
            </section>}
            <Composer
              value={input}
              onChange={setInput}
              onSend={send}
              phase={reply.phase}
              disabled={startup !== 'ready' || navigating}
              onStop={stopStream}
              skills={slashSkills}
              onSlashSeen={slashSeen}
              inputRef={composerInput}
            />
            <div className="meta">
              <div className="model">
                <button type="button" className="model-trigger tools-trigger" aria-label="Skills and connectors" title="Skills and connectors the AI can use" aria-haspopup="menu" aria-expanded={menu === 'tools'} disabled={startup !== 'ready'} onClick={() => setMenu(menu === 'tools' ? null : 'tools')}>
                  {PLUG}<span>Tools</span>
                </button>
                <ToolsMenu open={menu === 'tools'} onPickSkill={startSkill} onOpenPage={openPage} onSkillsChanged={loadSlashSkills} />
              </div>
              <div className="model">
                <button type="button" className={`model-trigger${permissionMode === 'allow_all' ? ' is-risky' : ''}`} aria-label={`What Simpld can do: ${permissionOptions.find((option) => option.name === permissionMode)?.label}`} title="Choose what Simpld can do on its own" aria-haspopup="menu" aria-expanded={menu === 'permissions'} disabled={reply.phase !== 'idle' || startup !== 'ready'} onClick={() => setMenu(menu === 'permissions' ? null : 'permissions')}>
                  <span>{permissionOptions.find((option) => option.name === permissionMode)?.label}</span>
                </button>
                <ModelMenu open={menu === 'permissions'} tiers={permissionOptions} current={permissionMode} onSelect={changePermissionMode} label="What Simpld can do" />
              </div>
              <div className="model">
                <button
                  type="button"
                  className="model-trigger"
                  aria-label={`AI model: ${model?.label || 'none chosen'}`}
                  title="Choose which AI to use"
                  aria-haspopup="menu"
                  aria-expanded={modelOpen}
                  disabled={reply.phase !== 'idle'}
                  onClick={() => setMenu(modelOpen ? null : 'model')}
                >
                  <span>{model?.label || 'Choose AI'}</span>
                </button>
                {model && <ModelMenu open={modelOpen} tiers={catalog.tiers} current={model.name} onSelect={selectModel} label="AI model" />}
              </div>
              {hasEffort && <div className="model">
                <button
                  type="button"
                  className="model-trigger"
                  aria-label={`How hard it thinks: ${effortLabel}`}
                  title="How hard it thinks before answering"
                  aria-haspopup="dialog"
                  aria-expanded={menu === 'reasoning'}
                  disabled={reply.phase !== 'idle'}
                  onClick={() => setMenu(menu === 'reasoning' ? null : 'reasoning')}
                >
                  <span className="trigger-sub">{effortLabel}</span>
                </button>
                <EffortMenu open={menu === 'reasoning' && reply.phase === 'idle'} options={effortOptions} value={effort}
                  onChange={(level) => {
                    setReasoningLevel(level);
                    try { localStorage.setItem('simpld.reasoningLevel', level); } catch { /* Storage may be unavailable. */ }
                  }}
                />
              </div>}
            </div>
          </div>
          </div>
          {browserChats.map((id) => (
            <BrowserPanel key={id} hidden={panel !== 'browser' || id !== currentChat} partition={`persist:simpld-chat-${id}`} {...panelSize('browser')} />
          ))}
          {panel === 'browser' && currentChat == null && (
            <aside className="side-panel is-browser" aria-label="Browser" style={panelWidths.browser ? { width: panelWidths.browser } : undefined}>
              <PanelResizer label="Resize the Browser panel" onResize={panelSize('browser').onResize} onReset={panelSize('browser').onResetWidth} />
              <p className="browser-empty">Each chat has its own browser. Send a message, and this chat’s browser opens here.</p>
            </aside>
          )}
          {panel && panel !== 'browser' && <SidePanel view={panel} project={currentProject} conversation={currentChat} refreshKey={reply.phase === 'idle' ? messages.length : `busy-${reply.tools?.filter((tool) => tool.status === 'done').length ?? 0}`} onError={setError} {...panelSize(panel)} />}
          </div>
        </div>
      )}

      <ConfirmDialog ask={ask} onResolve={resolveAsk} />
    </div>
  );
}
