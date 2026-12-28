import { useCallback, useEffect, useReducer, useRef, useState } from 'react';
import AppMenu from './components/AppMenu.jsx';
import ChatsPopup from './components/ChatsPopup.jsx';
import WorkspacePopup from './components/Workspace.jsx';
import Wordmark from './components/Wordmark.jsx';
import ProjectMenu from './components/ProjectMenu.jsx';
import ModelMenu from './components/ModelMenu.jsx';
import ChatThread from './components/ChatThread.jsx';
import { activityOf } from './components/avatarMood.js';
import Composer from './components/Composer.jsx';
import ConfirmDialog from './components/ConfirmDialog.jsx';
import SettingsPopup from './components/SettingsPage.jsx';
import PermissionCard from './components/PermissionCard.jsx';
import { CARET, FOLDER, PLUS } from './components/icons.jsx';
import { compose, readFiles } from './attachments.js';
import { api, desktop, streamChat } from './api.js';
import { native } from './native.js';
import { applyTheme, savedTheme } from './theme.js';
import TitleControls from './components/TitleControls.jsx';
import WhatsNewPopup, { latestEntry, unseenEntries } from './components/Changelog.jsx';

const idle = { phase: 'idle' };
// Mirrors AUTO in backend/local_tools.py: what runs without asking first.
const permissionOptions = [
  { name: 'read_only', label: 'Ask before changes' },
  { name: 'accept_edits', label: 'Allow edits' },
  { name: 'allow_all', label: 'Full control', risky: true },
];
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
  const [usageNotice, setUsageNotice] = useState(false);
  const [update, setUpdate] = useState({ phase: 'idle' });
  const [ask, setAsk] = useState(null);
  const [menu, setMenu] = useState(null);
  // The popup over the chat: { kind: 'chats' } | { kind: 'workspace', tab } |
  // { kind: 'settings', tab, intent } where intent can ask Skills or
  // Connectors to open its add dialog.
  // After an update with new notes, { kind: 'whatsnew', list } opens by itself.
  const [popup, setPopup] = useState(() => {
    const list = unseenEntries();
    return list.length ? { kind: 'whatsnew', list } : null;
  });
  const [workspaceTab, setWorkspaceTab] = useState(() => {
    try {
      const saved = localStorage.getItem('simpld.panel');
      return ['programs', 'files', 'changes', 'stats'].includes(saved) ? saved : 'files';
    } catch { return 'files'; }
  });
  const composerInput = useRef(null);
  const [focusComposer, setFocusComposer] = useState(0);
  const [input, setInput] = useState('');
  // Files to send with the next message (attachments.js).
  const [attachments, setAttachments] = useState([]);
  const attachmentsRef = useRef(attachments);
  attachmentsRef.current = attachments;
  async function attach(files) {
    const { added, errors } = await readFiles(files, attachmentsRef.current);
    if (added.length) setAttachments((list) => [...list, ...added]);
    setError(errors.join(' '));
  }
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
  const [theme, setTheme] = useState(savedTheme);
  const [reply, dispatchReply] = useReducer(replyReducer, idle);
  const [navigating, setNavigating] = useState(false);
  const [error, setError] = useState('');
  const stream = useRef(null);
  const navigation = useRef(null);
  const navigationVersion = useRef(0);
  const askResolve = useRef(null);
  const pickRef = useRef(() => {});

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
          // Nothing is counted until this has been seen, so it opens by itself once.
          if (settings.usage_counts && !settings.usage_notice) {
            setUsageNotice(true);
            setPopup((open) => open ?? { kind: 'whatsnew', list: latestEntry() });
          }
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
    if (!native) return;
    let live = true;
    let receivedEvent = false;
    const unsubscribe = native.onUpdateStatus((status) => {
      receivedEvent = true;
      setUpdate(status);
    });
    native.getUpdateStatus().then((status) => {
      if (live && !receivedEvent) setUpdate(status);
    }).catch(console.error);
    return () => {
      live = false;
      unsubscribe();
    };
  }, []);

  // Ctrl/Cmd + N: new chat, K: chats, comma: settings.
  useEffect(() => {
    const onKey = (event) => {
      if (!(event.ctrlKey || event.metaKey) || event.altKey || event.shiftKey) return;
      if (document.querySelector('dialog[open]')) return;
      const key = event.key.toLowerCase();
      if (key === 'n') { event.preventDefault(); pickRef.current('new'); }
      else if (key === 'k') { event.preventDefault(); pickRef.current('chats'); }
      else if (key === ',') { event.preventDefault(); pickRef.current('settings'); }
    };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, []);

  useEffect(() => {
    const onKey = (event) => {
      if (event.key === 'Escape') setMenu(null);
    };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, []);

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
  // Settings may have added, removed or switched off skills.
  const inChat = popup?.kind !== 'settings';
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

  function openSettings(tab = 'General', add) {
    setMenu(null);
    setPopup({ kind: 'settings', tab, intent: add ? { add } : null });
  }

  function openWorkspace(tab) {
    setMenu(null);
    setWorkspaceTab(tab);
    try { localStorage.setItem('simpld.panel', tab); } catch { /* Storage may be unavailable. */ }
    setPopup({ kind: 'workspace' });
  }

  function startSkill(name, words = '') {
    startPrompt(`/${name} ${words}`);
    slashSeen();
  }
  // Puts words in the message box for the person to send.
  function startPrompt(text) {
    setMenu(null);
    setPopup(null);
    setInput(text);
    setFocusComposer((count) => count + 1);
  }
  useEffect(() => () => slashLoad.current?.abort(), []);

  useEffect(() => {
    applyTheme(theme);
    // Desktop app: match the window's own title bar and background.
    native?.setTheme(theme).catch(console.error);
  }, [theme]);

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
    const attached = attachments;
    const { content, images } = compose(text, attached);
    const prompt = { role: 'user', content, ...(images.length ? { images } : {}) };

    setError('');
    setSession((current) => ({ ...current, messages: [...current.messages, prompt] }));
    setInput('');
    setAttachments([]);
    // The backend loads the model on the first message, which can take a
    // while; say so instead of showing an idle 0 tok/s counter.
    dispatchReply({ type: 'start', conversation: session.currentChat, project: session.currentProject, revision: session.revision, loadingModel: catalog?.phase === 'ready' ? false : catalog?.downloaded === false ? 'downloading' : 'loading' });

    try {
      await streamChat(content, {
        images,
        reasoningLevel: effort,
        revision: session.revision,
        signal: controller.signal,
        onTool: (tool) => {
          if (stream.current === controller) dispatchReply({ type: 'tool', tool });
        },
        onApproval: (request) => {
          if (stream.current === controller) { setApproval(request); setPopup(null); }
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
        setAttachments((now) => (now.length ? now : attached));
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

  function chooseChatFolder(path) {
    if (folderLocked || stream.current || navigation.current || path === session.currentProject) return;
    return navigate(() => api.openProject(path, session.revision), { clearDraft: false });
  }

  async function browseForFolder(forDraft = false) {
    setMenu(null);
    try {
      const path = await desktop.openFolder();
      if (path) {
        if (forDraft) chooseChatFolder(path);
        else navigate(() => api.openProject(path));
      }
    } catch (err) {
      setError(err.message);
    }
  }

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

  function selectEffort(level) {
    setMenu(null);
    setReasoningLevel(level);
    try { localStorage.setItem('simpld.reasoningLevel', level); } catch { /* Storage may be unavailable. */ }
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
  const folderLocked = currentChat != null || !isHero;
  const projectOpen = menu === 'project' && !folderLocked;
  const modelOpen = menu === 'model';
  const permissionsOpen = menu === 'permissions';
  const permissionLabel = permissionOptions.find((option) => option.name === permissionMode)?.label;
  const selectorsDisabled = reply.phase !== 'idle' || startup !== 'ready' || navigating;

  const title = isHero ? 'New chat' : chats.find((chat) => chat.id === currentChat)?.title || 'Chat';
  const modelName = model?.label ?? 'the AI';
  const loadingStatus = reply.loadingModel === 'downloading' ? `Downloading ${modelName}… The first time can take a few minutes.`
    : reply.loadingModel ? `Getting ${modelName} ready…${model?.slow_first_start ? ' The first time takes a few minutes, to measure this computer.' : ''}` : null;
  const refreshKey = reply.phase === 'idle' ? messages.length : `busy-${reply.tools?.filter((tool) => tool.status === 'done').length ?? 0}`;

  function pick(key) {
    setMenu(null);
    if (key === 'new') { setPopup(null); Promise.resolve(navigate(api.newChat)).then(() => setFocusComposer((count) => count + 1)); }
    else if (key === 'chats') setPopup((open) => (open?.kind === 'chats' ? null : { kind: 'chats' }));
    else if (key === 'settings') openSettings('General');
    else if (key === 'updates') openSettings('General');
    else openWorkspace(key);
  }
  pickRef.current = pick;

  return (
    <div className="app" onClick={(event) => {
      if (!event.target.closest('.menu-anchor')) setMenu(null);
    }}>
      <header className="bar">
        <TitleControls side="start" />
        <AppMenu open={menu === 'app'} onToggle={() => setMenu(menu === 'app' ? null : 'app')} onPick={pick} update={update} />
        {projectName && (
          <div className="menu-anchor">
            <button type="button" className="folder-trigger" disabled={folderLocked || navigating}
              aria-label={`Chat folder: ${projectName}${folderLocked ? ' (locked)' : ''}`}
              aria-haspopup={folderLocked ? undefined : 'menu'} aria-expanded={folderLocked ? undefined : projectOpen}
              title={folderLocked ? `${currentProject}\nFolder is locked for this chat` : currentProject}
              onClick={() => setMenu(projectOpen ? null : 'project')}>
              {FOLDER}<span>{projectName}</span>{!folderLocked && CARET}
            </button>
            <ProjectMenu open={projectOpen} projects={projects} current={currentProject} workspace={workspace}
              onOpen={(path) => { setMenu(null); chooseChatFolder(path); }} onDelete={deleteProject}
              onBrowse={() => browseForFolder(true)} />
          </div>
        )}
        <div className="bar-title" title={title}>{title}</div>
        <button type="button" className="icon-btn" aria-label="New chat" title="New chat" onClick={() => pick('new')}>{PLUS}</button>
        <div className="bar-drag" data-tauri-drag-region />
        <TitleControls side="end" />
      </header>

      <div className="panel">
        {!isHero && (
          <ChatThread key={currentChat ?? session.revision} messages={messages}
            streamingText={viewingReply ? reply.text ?? '' : null}
            streamingTools={viewingReply ? reply.tools || [] : []}
            workSeconds={reply.workSeconds} tokPerSec={reply.rate ?? 0}
            composing={viewingReply ? reply.composing : null} streamStatus={loadingStatus} />
        )}
        <div className={`dock${isHero ? ' is-hero' : ''}`}>
          {isHero && <Wordmark />}
          {error && <div className="notice is-bad" role="alert">{error}</div>}
          {approval && <PermissionCard approval={approval} busy={deciding} onDecide={decidePermission} />}
          <Composer
            value={input}
            onChange={setInput}
            onSend={send}
            phase={reply.phase}
            activity={activityOf(reply, { approval, error, startup })}
            disabled={startup !== 'ready' || navigating}
            onStop={stopStream}
            skills={slashSkills}
            onSlashSeen={slashSeen}
            inputRef={composerInput}
            attachments={attachments}
            onAttach={attach}
            onDetach={(index) => setAttachments((list) => list.filter((_, at) => at !== index))}
            toolbar={(
              <div className="composer-settings">
                <div className="menu-anchor">
                  <button type="button" className="picker" title="Choose model and reasoning effort" aria-haspopup="menu" aria-expanded={modelOpen}
                    aria-label={`AI model: ${model?.label || 'none chosen'}${hasEffort && model ? `, effort: ${effortLabel}` : ''}`}
                    disabled={selectorsDisabled || !model} onClick={() => setMenu(modelOpen ? null : 'model')}>
                    <span>{model?.label || 'Choose a model'}</span>
                    {hasEffort && model && <span>{effortLabel}</span>}{CARET}
                  </button>
                  {model && <ModelMenu open={modelOpen} label="Model and effort" groups={[
                    { label: 'Model', options: catalog.tiers, current: model.name, onSelect: selectModel },
                    { label: 'Effort', options: effortOptions, current: effort, onSelect: selectEffort },
                  ]} />}
                </div>
                <div className="menu-anchor">
                  <button type="button" className={`picker${permissionMode === 'allow_all' ? ' is-risky' : ''}`}
                    aria-label={`What Simpld can do: ${permissionLabel}`} title="Choose what Simpld can do on its own"
                    aria-haspopup="menu" aria-expanded={permissionsOpen} disabled={selectorsDisabled} onClick={() => setMenu(permissionsOpen ? null : 'permissions')}>
                    <span>{permissionLabel}</span>{CARET}
                  </button>
                  <ModelMenu open={permissionsOpen} label="What Simpld can do" groups={[
                    { label: 'What Simpld can do', options: permissionOptions, current: permissionMode, onSelect: changePermissionMode },
                  ]} />
                </div>
              </div>
            )}
          />
        </div>
      </div>

      {popup?.kind === 'whatsnew' && <WhatsNewPopup list={popup.list} usageNotice={usageNotice} onClose={() => {
        setPopup(null);
        if (usageNotice) api.setSetting('usage_notice', true).then(() => setUsageNotice(false), () => {});
      }} />}
      {popup?.kind === 'chats' && (
        <ChatsPopup chats={chats} projects={projects} current={currentChat} onClose={() => setPopup(null)}
          onOpen={(id) => { setPopup(null); Promise.resolve(id === currentChat ? null : navigate(() => api.openChat(id))).then(() => setFocusComposer((count) => count + 1)); }}
          onDelete={deleteChat}
          onBrowse={() => { setPopup(null); browseForFolder(); }} />
      )}
      {popup?.kind === 'workspace' && (
        <WorkspacePopup view={workspaceTab} onView={openWorkspace} onClose={() => setPopup(null)}
          project={currentProject} conversation={currentChat} refreshKey={refreshKey} />
      )}
      {popup?.kind === 'settings' && (
        <SettingsPopup
          tab={popup.tab}
          intent={popup.intent}
          onTabChange={(tab) => setPopup({ kind: 'settings', tab, intent: null })}
          onClose={() => setPopup(null)}
          confirm={confirm}
          onUsed={setCatalog}
          confirmDelete={confirmDelete}
          onToggleConfirmDelete={saveConfirmDelete}
          update={update}
          theme={theme}
          onThemeChange={setTheme}
          onUseSkill={startSkill}
          onPrompt={startPrompt}
        />
      )}

      <ConfirmDialog ask={ask} onResolve={resolveAsk} />
    </div>
  );
}
