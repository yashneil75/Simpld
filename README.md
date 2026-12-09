# Simpld Desktop

Desktop chat app. React (Vite) frontend, Python (FastAPI) backend that runs models
through a managed llama.cpp server (`llama-server`), or BigMoeOnEdge's `bmoe-server`
for Simpld Large, whose experts stream from the SSD. Electron frameless shell.

```
Simpld-Desktop/
  backend/          Python API: app.py (FastAPI), config.py, store.py,
                    model.py (server lifecycle), runtime.py (finds and starts
                    llama-server or bmoe-server), hardware.py,
                    download.py, requirements.txt,
                    tool_chat.py + toolbox.py (agent loop and its tools),
                    skills.py (Agent Skills), mcp_servers.py (MCP connectors)
    test_store.py   SQLite store tests (15 tests)
  backend_main.py   PyInstaller entry point (freezes backend/ to an exe)
  frontend/         React + Vite app (src/, public/fonts/, dist/ after build)
  electron/         main.cjs (window + backend sidecar), preload.cjs (bridge)
  runtime/llama/    llama-server and its libraries (npm run runtime:bundle, not in git)
  runtime/bmoe/     bmoe-server, its UI and libraries (npm run runtime:bundle, not in git)
  dist-backend/     Frozen backend (build artifact, not in git)
  release/          Installer + portable exe (build artifact, not in git)
```

## The desktop app (installer / portable exe)

```
npm run dist
```

This builds the frontend, freezes the Python backend, downloads the pinned
llama.cpp and BigMoeOnEdge builds (`npm run runtime:bundle`), and packages the app
into `release/`. They ship beside the backend as `resources/backend/llama` and
`resources/backend/bmoe`.
Release builds use llama.cpp's own CUDA 12.4 (Windows), CUDA 12.8 (Linux),
Vulkan, or Metal (macOS) build; CUDA builds include llama.cpp's CUDA runtime.

- `Simpld-0.1.0-setup.exe` — installer (Start Menu shortcut, uninstaller)
- `Simpld-0.1.0-portable.exe` — single file, runs anywhere

Double-click either to open Simpld. The backend starts `llama-server` on a private
127.0.0.1 port with a random API key, and stops it when the app quits (or if the
backend crashes). Launching again focuses the existing window.

The installer includes llama.cpp and BigMoeOnEdge. New installs start on **Simpld Small**
([Ornith 1.5 9B](https://huggingface.co/ornith-ai/Ornith-1.5-9B-GGUF), Q5_K_M, ~7.6 GB with its vision projector), which downloads on the first message. After that, Simpld starts
on whichever model was chosen last. Open **Settings → Models** to download
**Simpld Large** ([Qwen 4 35B-A3B, ISTA-DASLab's GSQ-RCO IQ3_XXS](https://huggingface.co/ISTA-DASLab/Qwen4-35B-A3B-GSQ-RCO-GGUF), ~57 GB),
or run this command. Simpld Large comes as two GGUF shards, which download into the same
folder: the 15.5 GB model and the 41 GB BF16 n-gram table, which the repo keeps once
in `ngram/` for every build and Simpld saves as the build's second shard.
Simpld Small carries a multi-token-prediction (MTP) head, so llama-server drafts
a few tokens with it and checks them in one pass (`--spec-type draft-mtp`): decoding
is faster and the answer does not change.

Simpld Large runs on [BigMoeOnEdge](https://github.com/Helldez/BigMoeOnEdge)'s
`bmoe-server` instead of llama-server, started with `--auto`: it measures the machine
and, where the model does not fit in memory, streams only the experts each token is
routed to from the SSD and keeps the most-used ones cached in RAM (and VRAM where it
measures that this helps). Its n-gram (engram) table, the second shard, is then
served row by row from the SSD. On a machine with room for the whole model the plan
declines streaming and holds it in memory. The first one to five loads time these
options, so they can be slower. Only lossless settings are
used: the answers are the ones the whole model in memory would give. The plan also
decides whether drafting with the model's own MTP head is faster on your machine. Its
expert cache is capped at 7 GiB (`--cache-ceil-mb`), on top of which come the
dense weights and the context. About 16 GB of RAM (or a 12 GB graphics card) is enough. bmoe-server's own state (settings,
routing records, measured plans, backend packs such as CUDA) lives in
`.simpld/bmoe`, and its log is `bmoe-server.log`. Simpld Small stays on llama-server.

```
python -m backend.download Ornith-1.5-9B
```

Simpld uses up to a 256K context for text chat with Q4 KV caching (Simpld Large's
KV cache is q8_0 and shares RAM with its expert cache). On smaller
GPUs it shortens the context to fit (never below 120K) before using the CPU.
Reasoning streams into the **Show thinking** dropdown and is saved with the reply.
The **Reasoning** selector beside the model offers only the levels that model's
chat template accepts, and remembers your choice. It passes the model's native
`reasoning_effort` into the GGUF's own chat template: `medium` and `xhigh` for
Simpld Small, and `low`, `high` (default) and `xhigh` for Simpld Large, which can also turn
thinking off (`enable_thinking: false`, with Qwen 4's non-thinking sampling).
Weights and chats live in
`%USERPROFILE%\.simpld` on Windows and `~/.simpld` on macOS and Linux. When a model
leaves the catalogue, Simpld deletes its downloaded weights at the next start (only
the `.gguf` files in that model's own folder) and moves you to its replacement.

## Memory

The AI keeps short notes about you across chats, and decides itself when something is worth
saving (`add_memory`, `update_memory`, `delete_memory`); asking it to "remember" something
always saves it. Every note is loaded at the start of each chat, with no search step (changes
made later reach that chat as a short note on your next message), and
the notes are kept in the same file as your chats, on this computer. **Settings → Memory**
lists them: edit or delete any note, add your own, delete them all, or switch memory off.
Around 4,000 tokens of notes is the soft limit: past it, the AI merges repeats and drops
stale notes as it goes.

## Skills and connectors

**Skills** and **Connectors** each have their own page in the sidebar, and a tools
menu under the message box.

A skill is a folder with a `SKILL.md` ([Agent Skills](https://agentskills.io) format):
instructions the AI loads when a job calls for them, plus any files they mention.
Simpld finds skills in `<project>/.agents/skills`, `<project>/.claude/skills`,
`~/.agents/skills` and `~/.claude/skills`, so skills installed for other agents work
too. The model sees a short list of the enabled ones and a single `skill` tool that
returns a skill's instructions; typing `/skill-name` in a message loads one directly.
Adding, updating and removing skills goes through the npm
[`skills`](https://github.com/vercel-labs/skills) CLI, which ships inside the app and
runs on Electron's own Node, so no Node.js install is needed. Its telemetry is turned
off (`DISABLE_TELEMETRY`), which also turns off the CLI's skills.sh audit: only add
skills from sources you trust. Most GitHub sources need Git installed.

A connector is an [MCP](https://modelcontextprotocol.io) server: a program on this
computer (`command` + `args`) or a web address (streamable HTTP, or SSE for older
servers) whose tools the AI can call. They are saved in `~/.simpld/mcp.json` in the
same `{"mcpServers": {...}}` shape other MCP apps use, so a config from a server's
documentation can be pasted in. Simpld asks before each connector tool runs unless
you choose **Always allow** for that tool or connector, or use the allow-everything
mode. Remote servers authenticate with headers (an API key or token); OAuth sign-in
is not supported yet. Connectors started with `npx` or `uvx` need Node.js or uv on
the computer. Each server's log is in `~/.simpld/mcp-logs/`.

## Dev

Use Python 3.11 and Node.js 22.12 or newer. Install the Python dependencies, then download llama.cpp:

```powershell
python -m pip install -r backend/requirements.txt
npm run runtime:bundle
```

`runtime:bundle` fetches the builds pinned in `scripts/bundle-runtime.mjs` into
`runtime/llama` (Vulkan on Windows and Linux, Metal on macOS) and `runtime/bmoe`
(BigMoeOnEdge's command-line archive: CPU and Vulkan on Windows and Linux, Metal
on Apple silicon; its CUDA pack is not bundled). Pass a target for another build,
for example `node scripts/bundle-runtime.mjs windows-cuda`. To use a server you
built yourself, set `SIMPLD_LLAMA_SERVER` or `SIMPLD_BMOE_SERVER` to its path.
To support a new model architecture, raise `release` (llama.cpp) or `bmoeRelease`
(BigMoeOnEdge) in that script to a build that has it. Install `pyinstaller` to build the desktop bundle.

Run `npm ci` and `npm --prefix frontend ci` to install the Node dependencies,
then run `npm run dev` to open Electron. Electron starts its Python sidecar.
Each model runs in its own server process: `llama-server` with flash attention, Q4
KV caching, and `--fit` placing as many layers on the GPU as fit, or `bmoe-server`
for a model whose spec in `backend/config.py` says `"engine": "bmoe"`. On llama-server,
each reply renders the model's chat template with `/apply-template` and streams raw
text from `/completion`, so tool calls and reasoning reach the backend as the model
wrote them. On bmoe-server, replies stream from `/v1/chat/completions`, which keeps
the conversation's KV cache between turns (its `/completion` starts from an empty
context each time), and the backend rebuilds the same raw text from its reasoning,
answer and tool-call deltas. Either way only a new message is prefilled, not the
whole conversation.
The server's log is `llama-server.log` (or `bmoe-server.log`) in the model folder.

For browser-only development, run `npm run backend` and
`npm run frontend:dev` in separate terminals.

## API

Chat can call `search_web` (DDGS search) and `web_fetch` (public webpage text).
Tool definitions go through the model's native chat template; calls are parsed
using Qwen Coder XML (`tool_call`, `function=`, `parameter=`). No additional
call-format prompt is injected. Results feed back into generation, and the
collapsible web activity list is saved with the assistant's reply. Each turn
has no limit on tool rounds (stop it any time), with up to four calls per round.
Replies have no output token limit beyond the model's context size.

- `GET /api/health`, `GET /api/models`, `POST /api/models/select`
- `GET /api/projects`, `POST /api/projects/open`, `POST /api/projects/delete`
- `GET /api/session`, `GET /api/history`, `GET /api/conversations`, `POST /api/conversations/new`
- `POST /api/conversations/{id}/open`, `DELETE /api/conversations/{id}`
- `GET /api/settings`, `PUT /api/settings/{key}`
- `POST /api/chat` (full JSON reply), `POST /api/chat/stream` (SSE tokens + `[DONE]`)

- `GET /api/skills`, `GET /api/skills/search?q=`, `POST /api/skills/install`, `…/inspect`, `…/update`, `…/create`,
  `GET|DELETE /api/skills/{id}`, `PUT /api/skills/{id}/enabled`
- `GET /api/mcp`, `POST /api/mcp/servers`, `PUT|DELETE /api/mcp/servers/{name}`, `…/enabled`, `…/auto_approve`,
  `…/tools/{tool}`, `…/reconnect`, `POST /api/mcp/import`

Electron provides the folder picker and update controls. The title bar uses
native window controls and a draggable header.

# TODO migrate to Atlassian Design System
