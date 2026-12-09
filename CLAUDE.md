# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

Simpld Desktop: a local-LLM chat app. Electron shell → Python FastAPI backend (sidecar) → one inference
server per loaded model (llama.cpp's `llama-server`, or BigMoeOnEdge's `bmoe-server` for streamed MoEs).
The React (Vite) frontend talks only to the FastAPI backend.

## Commands

```powershell
python -m pip install -r backend/requirements.txt   # Python 3.11
npm ci; npm --prefix frontend ci
npm run runtime:bundle            # fetch pinned llama-server + bmoe-server into runtime/ (not in git)
npm run dev                       # Vite + Electron; Electron starts the Python sidecar
npm run backend                   # backend alone on :8000 (pair with npm run frontend:dev)
npm run dist                      # frontend build + PyInstaller backend + runtimes + electron-builder → release/
```

Tests are `unittest` classes, run with pytest from the repo root:

```powershell
python -m pytest backend/tests -q
python -m pytest backend/tests/test_model.py -q
python -m pytest "backend/tests/test_model.py::ModelTest::test_qwen4_streams_experts_on_bmoe_server"
node --test electron/tests/github-release.test.cjs
```

There is no linter or formatter configured.

## Architecture

**Process chain.** `electron/main.cjs` spawns the backend (frozen `simpld-backend` exe in a release,
`python -m backend.app` in dev) on `SIMPLD_PORT` (default 8000) and polls its health. The backend
(`backend/model.py` `ModelManager`) in turn starts the inference server for the selected model on a
random 127.0.0.1 port with a random API key, and kills it on shutdown (Windows job object / Linux
`PR_SET_PDEATHSIG` in `backend/runtime.py`; bmoe-server also gets `--parent-pid`).

**Model catalogue drives everything.** `backend/config.py` `MODELS` is the single source of truth: HF repo
and file(s) (a `files` list = split GGUF; the first shard is what's loaded; a `{"path", "save_as"}` entry
saves a repo file under another name),
`mmproj_repo` (when the projector is in another HF repo than the weights), `mtp` (the GGUF has an MTP head: llama-server gets `model.MTP_ARGS`, `--spec-type draft-mtp`), context, sampling (and
`sampling_off` for thinking-off), native `reasoning_levels` the GGUF chat template accepts, memory
minimums shown in the UI, extra `server_args`, and `engine` (`"llama"` default, or `"bmoe"`). Adding or
removing a model means updating `config.py`, `backend/tests/test_library.py` (asserts the exact catalogue order),
`docs/index.html`'s model table (and `docs/assets/site.js`), and the README. A removed id goes into
`config.RETIRED_MODELS` with its replacement (or None): `backend/app.py` moves a `last_model` on it to the
replacement, and `download.reap_retired()` (a thread started in `app.main()`, so never in tests) deletes the
`.gguf`/`.gguf.part` files in `~/.simpld/<retired id>/` and the folder once it is empty.

**Two engines, one protocol.** `runtime.py` locates each engine's binary (`SIMPLD_LLAMA_SERVER` /
`SIMPLD_BMOE_SERVER`, then `resources/backend/<engine>` when frozen, then `runtime/<engine>`, then PATH).
`model.py` builds the command line per engine (`server_arguments` for llama-server, sized by
`hardware.settings`; `bmoe_arguments` for bmoe-server, which plans memory/devices itself via `--auto`
and takes its key via `--api-key-file`). `tokens()` yields the same raw text from either engine, which is the
contract `tool_chat.py` relies on: `<think>…</think>`, the answer, then Qwen-XML tool calls.
Both engines are driven through `POST /v1/chat/completions` (streamed, with `tools` and
`chat_template_kwargs`: `enable_thinking`, `reasoning_effort`), so the model's own chat template renders the
prompt and the server keeps the conversation's KV cache. `_chat_stream` turns the streamed
`reasoning_content` / `content` / `tool_calls` deltas back into the raw text above, and handles bmoe's
`"bmoe": {"reset": true}` chunks, which resend a field whole. llama-server no longer runs with `--special`.
Never put `reasoning_effort: "off"` in template kwargs: thinking off is `enable_thinking: false` alone.

**Vision.** A catalogue entry with an `mmproj` (its projector GGUF, downloaded beside the weights; Simpld Small has none, so it is text-only;
`download.projector_path`, and weights from before projectors fetch only the projector). Both engines get
`--mmproj` when the file is there; `hardware.settings` sizes memory with it (`extra_bytes`).
`ModelManager.sees_images` says whether the loaded model has one. `model.with_images` turns a message's
`images` (data URLs only) into OpenAI image parts; images a tool returned go in a user message after the tool
turn (bmoe rejects images in tool messages), and a model that can't see gets a note instead.
`backend/images.py` decodes, EXIF-rotates and downscales pictures to 720p (long side ≤ 1280, short side
≤ 720) as JPEG; `read_file` returns images through it. A provider's images survive `Toolbox` size caps only
when it sets `sends_images`.

**Expert streaming (Simpld Large).** The catalogue is two models, labelled Simpld Small (id `MiniCPM5-15B-A2.5B-Q3_K_XL`, MiniCPM5 15B-A2.5B from maternion, bmoe-server, `--auto`) and
Simpld Large (id `Qwen4-35B-A3B-IQ3_XXS`, Qwen 4 35B-A3B, ISTA-DASLab GSQ-RCO IQ3_XXS), whose ids name their weight folders.
Both use `engine: "bmoe"`; llama-server stays for models in the catalogue that say `"llama"` (none now). `backend/tests/extra_models.py` holds retired specs (Ornith 1.5 9B, Qwen 3.5 4B, Bonsai 27B) that the tests
patch into `config.MODELS` to cover split downloads and a second llama model. Large uses `--auto` only: bmoe's planner decides whether to stream experts (`--moe-stream`), row-stream the engram
table (`--row-stream`) and draft with the MTP head (`spec mtp`, timed one load at a time) from the machine.
Don't pass `--moe-stream` or `--row-stream` by hand: they clash with the planner's
in-memory placements and bmoe-server then starts without a model (`/health` 503 `code: "no_model"`, which
`_open_runtime` treats as a failed load). `bmoe_arguments` passes no `--cache-ceil-mb`: the plan sizes the expert cache from free memory;
the dense weights and context come on top, and bmoe has no whole-process memory cap. Preview a plan with
`runtime/bmoe/bmoe-cli -m <first shard> -c 16384 --auto --plan`. `test_library.py` guards against lossy
flags (`--drop-cold-experts`, `--expert-substitute`, `--n-expert-used`, `--route-ahead`). bmoe state lives in `~/.simpld/bmoe`
(`--data-dir`), its log in `~/.simpld/bmoe-server.log`. The pinned versions are `release` (llama.cpp) and
`bmoeRelease` (BigMoeOnEdge) in `scripts/bundle-runtime.mjs`; raise them for new architectures.

**Tool use.** `backend/tool_chat.py` runs the agent loop: parses Qwen-Coder-XML tool calls
(`<tool_call><function=…><parameter=…>`) from the streamed text, executes them (`web_tools.py`:
`search_web`/`web_fetch`; `local_tools.py` + `processes.py`: project file/shell tools gated by the
permission mode and approvals), and feeds results back with no round limit. Tool definitions go through
the model's native chat template; no extra call-format prompt is injected.

**Toolbox, skills, MCP, memory.** `tool_chat.events` never calls `local_tools` directly: each chat turn gets a
`backend/toolbox.py` `Toolbox` (built in `app.py` `_begin_chat` from `_tool_providers`) that merges the
built-in tools with per-turn provider snapshots, so the tool list cannot change mid-answer. A provider is
duck-typed: `tools()`, `instructions()` (appended to the system message), `prepare()` (the model's
arguments are all strings; providers convert and validate them), `auto()` (may it run without asking),
`execute()`, `display()` (UI metadata on tool events), and optionally `invoked()` (a `/name` message runs
a tool before the model answers, written into `tool_history` like a model call) and `remember()`
("always allow"). Built-in names win a clash. Everything a provider sends the model is size-capped.
- `backend/memory.py`: long-term memory. The model keeps short notes about the person with the native tools
  `add_memory`, `update_memory` and `delete_memory` (never ask first; one tool call each, ids shown as `[3] note`);
  the notes live in the `memories` table of `conversations.db` and the person manages them in Settings → Memory
  (`/api/memory`, `MemoryPage.jsx`; the `memory_enabled` setting turns it all off). Every note is loaded into
  context, no retrieval: the provider's `preamble()` (an optional provider hook, collected as `Toolbox.preamble`)
  is put at the very start of the system message by `tool_chat.events`, before the date and project lines, so the
  prompt prefix and its KV cache hold for the whole chat. The block is frozen per conversation: the notes at the
  chat's first turn are kept in the `conversation_memory` table (`start`; `known` is what the model has been told),
  and `memory.provider(store, conversation)` renders `start`. Notes the model changes are already in the chat as its
  tool calls (`_finish_chat` then runs `memory.mark_known`); notes changed another way (Settings) come back from
  `memory.begin_turn` as a `<memory_update>` note that `_begin_chat` stores on the user's message as `memory_note`
  and `tool_chat.events` merges into that message's content (defused), so replays are identical and nothing before
  the newest message is rewritten. A new chat starts from the current notes. Past `SOFT_LIMIT_TOKENS` (4000, counted as chars/4) the notes still load but the
  model is told, in the prompt and in each tool result, to merge repeats and drop stale ones. A note is one line of
  at most `MAX_NOTE_CHARS` (300); the prompt tells the model to keep notes as short as possible and to save when
  asked. Notes only come from what the person said, never from web pages, files or tool results.
- `backend/skills.py`: Agent Skills. Discovery is pure Python over `<project>/.agents/skills`,
  `<project>/.claude/skills`, `~/.agents/skills`, `~/.claude/skills`; one `skill` tool returns a skill's
  `SKILL.md` body and folder. Install/update/remove/inspect shell out to the pinned npm `skills` CLI with
  `-a universal --copy` (never through a shell string), run by, in order: Electron as Node
  (`SIMPLD_NODE` + `SIMPLD_SKILLS_CLI` from `electron/main.cjs`, `ELECTRON_RUN_AS_NODE=1`), a system
  `node` >= 22, then `npx`. Telemetry is off in `_env()`, which also disables the CLI's audit.
  Search calls skills.sh's API directly.
- `backend/mcp_servers.py`: MCP client on the official `mcp` SDK (2.x; HTTP goes through `httpx2`).
  `McpManager` owns one task per server (every SDK context manager is entered and exited in that task),
  started in `app.py`'s lifespan. Config is `~/.simpld/mcp.json` (`mcpServers`, plus Simpld's `enabled`,
  `autoApprove`, `disabledTools`, `timeout` keys). Tools reach the model as `mcp__<server>__<tool>`
  within `MCP_TOOL_BUDGET` characters of schemas. Approval reads only the person's config, never
  anything a server sent. Tools only: no resources, prompts, sampling or OAuth.
- `backend/browser.py`: the built-in browser tools (`browser_navigate`, `browser_snapshot`, `browser_click`,
  `browser_type`, `browser_scroll`, `browser_screenshot`), only for a chat that exists and only in the
  desktop app. Reading runs on its own; clicking and typing ask unless allow-all or "always allow". Each call
  POSTs `{action, arguments, conversation}` to Electron's endpoint (`SIMPLD_BROWSER_URL`, Bearer
  `SIMPLD_BROWSER_TOKEN`).
- Skills carry a `group` (`skills._group`: their lock-file source, or the package a linked skill lives in);
  `PUT /api/skills/enabled` switches many at once. `frontend/src/components/skillGroups.js` groups two or
  more for the Skills page and the Tools menu.

**Browser (Electron).** `electron/browser.cjs` gives each chat its own `<webview>` (`BrowserPanel.jsx`, rendered by `App.jsx` outside
the workspace popup and laid over its body by CSS so the webview never moves in the DOM) in
partition `persist:simpld-chat-<id>`; `will-attach-webview` rejects any other partition and locks
webPreferences down. Actions run in the main process: page text in an isolated world with `data-simpld-ref`
refs, real input events (with DOM fallbacks), and `capturePage` resized to 720p. A hidden chat's webview
stays mounted behind the app (`.is-offstage`, in the viewport, so it still paints for screenshots).
History is saved to `userData/browser-history/<id>.json` and restored with `navigationHistory.restore`,
which only works on a webview that has loaded nothing, so a chat with saved history attaches without its
`about:blank` src. Session cookies get a 30-day expiry so sign-ins survive restarts. Deleting a chat calls
`browser:forget`; at start `browser:prune` drops the history and partitions of chats that are gone.

**Persistence.** Everything lives under `SIMPLD_MODEL_DIR` (default `~/.simpld`): model weights (one folder
per model id), `conversations.db` (SQLite via `backend/store.py`: projects, conversations, messages,
settings), `workspace/`, `mcp.json`, `mcp-logs/`, and the server logs. Skills live outside it, in the
`.agents/skills` folders above. Downloads (`backend/download.py`) resume per shard and keep
finished shards when a later one fails.

**Frontend.** `frontend/src/api.js` wraps the backend's `/api/*` routes; `App.jsx` owns state. There is no
sidebar: the window is one chat pane with a top bar whose right-hand menu (`AppMenu.jsx`) opens popups
(`Popup.jsx`, a div overlay, not a native `<dialog>`): `ChatsPopup` (search, Ctrl+K), `Workspace.jsx` (Running,
Files, Changes, Browser tabs) and `SettingsPage.jsx` (General, Updates, Models, Skills, Connectors; Ctrl+,).
`SkillsPage`/`ConnectorsPage` render inside Settings over `/api/skills` and `/api/mcp`. The composer card holds
the tools (+), model and effort pickers; the folder and permission pickers sit under it. `EffortMenu.jsx`
renders the per-model reasoning levels from `/api/models` `tiers`; model fit labels come from
`min_vram_gb`/`min_ram_gb`. `docs/` is the static marketing site (GitHub Pages), not documentation of the code.

**Release.** `.github/workflows/release.yml` builds per target (`windows-cuda`, `windows-vulkan`,
`macos-metal`, `linux-*`) by passing the target to `bundle-runtime.mjs`; electron-builder copies
`dist-backend/simpld-backend/`, `runtime/llama/` and `runtime/bmoe/` into `resources/backend/`.
The `skills` CLI is a root dependency unpacked from the asar (`build.asarUnpack`, which must list its
whole dependency set) and needs Electron's RunAsNode fuse left on. Electron >= 39 is required for it
(Node 22+); CI builds on Node 24.
