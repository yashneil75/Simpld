import { native } from './native.js';

// Backend access.
// Desktop app: the Tauri shell hands the page the backend's port and token
// (native.js). Dev in a plain browser: same-origin /api, proxied to Python by
// Vite. Otherwise a build-time VITE_BACKEND_URL.
function baseUrl() {
  if (typeof window !== 'undefined') {
    const port = native?.backendPort;
    if (port) return `http://127.0.0.1:${port}`;
  }
  return (import.meta.env.VITE_BACKEND_URL || '').replace(/\/$/, '');
}

const url = (path) => `${baseUrl()}${path}`;

function jsonHeaders() {
  const token = native?.backendToken;
  return { 'Content-Type': 'application/json', ...(token ? { 'X-Simpld-Token': token } : {}) };
}

async function responseError(response) {
  const body = await response.json().catch(() => null);
  return new Error(typeof body?.detail === 'string' ? body.detail : `Request failed (${response.status}).`);
}

async function req(path, options = {}) {
  const res = await fetch(url(path), {
    headers: jsonHeaders(),
    ...options,
  });
  if (!res.ok) throw await responseError(res);
  if (res.status === 204) return null;
  return res.json();
}

// Keep request encoding in one place for endpoints that send JSON bodies.
const post = (path, body) => req(path, {
  method: 'POST',
  ...(body === undefined ? {} : { body: JSON.stringify(body) }),
});
const remove = (path) => req(path, { method: 'DELETE' });
const put = (path, body) => req(path, { method: 'PUT', body: JSON.stringify(body) });
const seg = encodeURIComponent;

export const api = {
  decidePermission: (id, allow, remember = false) => post(`/api/permissions/${id}`, { allow, remember }),
  skills: (signal) => req('/api/skills', { signal }),
  skill: (id, signal) => req(`/api/skills/${seg(id)}`, { signal }),
  setSkillEnabled: (id, value) => put(`/api/skills/${seg(id)}/enabled`, { value }),
  setSkillsEnabled: (ids, value) => put('/api/skills/enabled', { ids, value }),
  removeSkill: (id) => remove(`/api/skills/${seg(id)}`),
  searchSkills: (q, signal) => req(`/api/skills/search?q=${encodeURIComponent(q)}`, { signal }),
  inspectSkills: (source, signal) => req('/api/skills/inspect', { method: 'POST', body: JSON.stringify({ source }), signal }),
  installSkills: (source, skills, scope) => post('/api/skills/install', { source, skills, scope }),
  updateSkills: () => post('/api/skills/update', {}),
  createSkill: (skill) => post('/api/skills/create', skill),
  mcp: (signal) => req('/api/mcp', { signal }),
  addMcpServer: (name, config) => post('/api/mcp/servers', { name, config }),
  updateMcpServer: (name, config) => put(`/api/mcp/servers/${seg(name)}`, { config }),
  removeMcpServer: (name) => remove(`/api/mcp/servers/${seg(name)}`),
  setMcpEnabled: (name, value) => put(`/api/mcp/servers/${seg(name)}/enabled`, { value }),
  setMcpAutoApprove: (name, value) => put(`/api/mcp/servers/${seg(name)}/auto_approve`, { value }),
  setMcpTool: (name, tool, change) => put(`/api/mcp/servers/${seg(name)}/tools/${seg(tool)}`, change),
  reconnectMcpServer: (name) => post(`/api/mcp/servers/${seg(name)}/reconnect`),
  // Resolves once the browser page is known (auth.url), or with auth.error.
  signInMcp: (name) => post(`/api/mcp/servers/${seg(name)}/sign_in`),
  cancelMcpSignIn: (name) => remove(`/api/mcp/servers/${seg(name)}/sign_in`),
  signOutMcp: (name) => post(`/api/mcp/servers/${seg(name)}/sign_out`),
  importMcp: (json, overwrite = false) => post('/api/mcp/import', { json, overwrite }),
  models: (signal) => req('/api/models', { signal }),
  modelStats: (signal) => req('/api/models/stats', { signal }),
  usage: (signal) => req('/api/usage', { signal }),
  selectModel: (name) => post('/api/models/select', { name }),
  openProject: (path, draftRevision) => post('/api/projects/open', { path, draft_revision: draftRevision }),
  deleteProject: (path) => post('/api/projects/delete', { path }),
  session: (signal, settled = false) => req(settled ? '/api/session?settled=true' : '/api/session', { signal }),
  newChat: () => post('/api/conversations/new'),
  openChat: (id) => post(`/api/conversations/${id}/open`),
  deleteChat: (id) => remove(`/api/conversations/${id}`),
  settings: (signal) => req('/api/settings', { signal }),
  memory: (signal) => req('/api/memory', { signal }),
  addMemory: (text) => post('/api/memory', { text }),
  editMemory: (id, text) => put(`/api/memory/${id}`, { text }),
  removeMemory: (id) => remove(`/api/memory/${id}`),
  clearMemory: () => remove('/api/memory'),
  setSetting: (key, value) =>
    req(`/api/settings/${key}`, { method: 'PUT', body: JSON.stringify({ value }) }),
  library: (signal) => req('/api/models/library', { signal }),
  system: (signal) => req('/api/system', { signal }),
  startDownload: (name) => post('/api/models/download', { name }),
  cancelDownload: (name) => post('/api/models/download/cancel', { name }),
  deleteModel: (id) => remove(`/api/models/library/${encodeURIComponent(id)}`),
  loadModel: () => post('/api/models/load'),
  findCustomModel: (source) => post('/api/models/custom/find', { source }),
  addCustomModel: (model) => post('/api/models/custom', model),
  forgetCustomModel: (id) => remove(`/api/models/custom/${seg(id)}`),
  setModelEngine: (id, engine) => put(`/api/models/engine/${seg(id)}`, { engine }),
  server: (signal) => req('/api/server', { signal }),
  setServer: (change) => put('/api/server', change),
  setTunnel: (tunnel) => put('/api/server/tunnel', tunnel),
  createApiKey: (key) => post('/api/server/keys', key),
  updateApiKey: (id, key) => put(`/api/server/keys/${id}`, key),
  deleteApiKey: (id) => remove(`/api/server/keys/${id}`),
  processes: (signal) => req('/api/processes', { signal }),
  stopProcess: (id) => post(`/api/processes/${id}/stop`),
  removeProcess: (id) => remove(`/api/processes/${id}`),
  files: (path, signal) => req(`/api/files?path=${encodeURIComponent(path)}`, { signal }),
  changes: (conversation, signal) => req(`/api/conversations/${conversation}/changes`, { signal }),
};

/**
 * POST to /api/chat/stream and invoke onToken for each SSE token.
 * Returns the full assembled reply. Abort via AbortController signal.
 */
export async function streamChat(content, { images = [], onToken, onTool, onReset, onMeta, onApproval, onComposing, signal, revision, reasoningLevel = 'medium' } = {}) {
  const now = new Date();
  const currentDate = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}-${String(now.getDate()).padStart(2, '0')}`;
  const res = await fetch(url('/api/chat/stream'), {
    method: 'POST',
    headers: { ...jsonHeaders(), Accept: 'text/event-stream' },
    body: JSON.stringify({ content, images, revision, reasoning_level: reasoningLevel, current_date: currentDate }),
    signal,
  });
  if (!res.ok) throw await responseError(res);
  if (!res.body) throw new Error('Streaming is unavailable.');

  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';
  let full = '';

  const handleLine = (line) => {
    if (!line.startsWith('data:')) return false;
    const payload = line.slice(5).trim();
    if (payload === '[DONE]') return true;
    const { token, error, tool, reset, activity_message, work_seconds, approval, conversation, project, chats, model_status, composing } = JSON.parse(payload);
    if (conversation != null) onMeta?.({ conversation, project, chats });
    if (model_status) onMeta?.({ model_status });
    if (approval) onApproval?.(approval);
    if (composing) onComposing?.(composing);
    if (tool) onTool?.(tool);
    if (activity_message) onTool?.(activity_message);
    if (work_seconds != null) onMeta?.({ work_seconds });
    if (reset) { full = ''; onReset?.(); }
    if (error) throw new Error(error);
    if (token) {
      full += token;
      onToken?.(token, full);
    }
    return false;
  };

  try {
    for (;;) {
      const { done, value } = await reader.read();
      buffer += decoder.decode(value, { stream: !done });
      const lines = buffer.split('\n');
      buffer = lines.pop();
      for (const line of lines) {
        if (handleLine(line)) return full;
      }
      if (done) {
        if (handleLine(buffer)) return full;
        throw new Error('The response ended before it finished.');
      }
    }
  } finally {
    await reader.cancel().catch(() => {});
    reader.releaseLock();
  }
}

// Use the system folder dialog in the desktop app.
export const desktop = {
  isApp: !!native,
  // Open a web page in the person's own browser. Takes a promise for the address,
  // because a plain browser only allows a new tab during the click itself.
  openPage: async (address) => {
    if (native) {
      const target = await address;
      if (target) await native.openUrl(target);
      return;
    }
    const tab = window.open('about:blank', '_blank');
    try {
      const target = await address;
      if (!tab) return; // blocked: the page also shows a link
      if (target) { tab.opener = null; tab.location.replace(target); } else tab.close();
    } catch (err) {
      tab?.close();
      throw err;
    }
  },
  openFolder: async () => {
    if (native) return native.openFolder();
    // Browser fallback: a real, native folder-browse dialog via
    // <input webkitdirectory>. Browsers only expose the picked folder's name
    // (never absolute paths), which is all the backend needs to register the
    // project and group chats under it.
    return new Promise((resolve) => {
      const input = document.createElement('input');
      input.type = 'file';
      input.webkitdirectory = true;
      input.style.display = 'none';
      const cleanup = () => input.remove();
      input.addEventListener('change', () => {
        cleanup();
        const file = input.files && input.files[0];
        if (!file) return resolve(null); // dialog dismissed
        // webkitRelativePath is "FolderName/sub/file..." — first segment wins.
        const name = file.webkitRelativePath.split(/[\\/]/)[0] || file.name;
        resolve(name);
      });
      input.addEventListener('cancel', () => {
        cleanup();
        resolve(null);
      });
      document.body.appendChild(input);
      input.click();
    });
  },
};
