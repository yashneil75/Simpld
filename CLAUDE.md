# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

Simpld Desktop: a local-LLM chat app. Tauri shell (Rust) → Python FastAPI backend (sidecar) → one inference
server (mainline llama.cpp, or the Simpld runtime for models that name it).
The React (Vite) frontend talks only to the FastAPI backend.

## Commands

```powershell
python -m pip install -r backend/requirements.txt   # Python 3.11
npm ci; npm --prefix frontend ci
npm run runtime:bundle            # bundle the pinned llama-server and Simpld runtime into runtime/ (not in git)
npm run dev                       # tauri dev: Vite + the Rust shell, which starts the Python sidecar
npm run backend                   # backend alone on :8000 (pair with npm run frontend:dev)
npm run dist                      # PyInstaller backend + runtimes + tauri build → src-tauri/target/release/bundle/
```

Tests are `unittest` classes, run with pytest from the repo root:

```powershell
python -m pytest backend/tests -q
python -m pytest backend/tests/test_model.py -q
python -m pytest "backend/tests/test_model.py::ModelTest::test_qwen4_runs_on_llama_cpp_with_builtin_mtp"
cargo test --manifest-path src-tauri/Cargo.toml
```

There is no linter or formatter configured.

## Architecture

**Process chain.** `src-tauri/src/backend.rs` spawns the backend (frozen `simpld-backend` exe from the app's
resources in a release, `python -m backend.app` from the repo root in dev) on the first free port from
`SIMPLD_PORT` (default 8000) with a random `SIMPLD_BACKEND_TOKEN`, polls `/api/health`, then `lib.rs` opens the
window. It stops the backend by closing its stdin (`SIMPLD_WATCH_STDIN`), which also happens if the shell dies. The backend
(`backend/model.py` `ModelManager`) in turn starts the inference server for the selected model on a
random 127.0.0.1 port with a random API key, and kills it on shutdown (Windows job object / Linux
`PR_SET_PDEATHSIG` in `backend/runtime.py`).

**Model catalogue drives everything.** `backend/config.py` `MODELS` is the single source of truth: HF repo
and file(s) (a `files` list = split GGUF; the first shard is what's loaded; a `{"path", "save_as"}` entry
saves a repo file under another name),
`mmproj_repo` (when the projector lives in another HF repo),
`mtp` (the model supports MTP), `mtp_file` (an external MTP head), `engram` (an external
per-layer embedding table), context, sampling (and
`sampling_off` for thinking-off), native `reasoning_levels` the GGUF chat template accepts, memory
minimums shown in the UI, extra `server_args`, and the `resident_bytes` and
`kv_cache_bytes` estimates for batch tuning. Adding or
removing a model means updating `config.py`, `backend/tests/test_library.py` (asserts the exact catalogue order),
`docs/index.html`'s model table (and `docs/assets/site.js`), and the README. A removed id goes into
`config.RETIRED_MODELS` with its replacement (or None): `backend/app.py` moves a `last_model` on it to the
replacement, and `download.reap_retired()` (a thread started in `app.main()`, so never in tests) deletes the
`.gguf`/`.gguf.part` files in `~/.simpld/<retired id>/` and the folder once it is empty.

**llama.cpp.** `runtime.py` locates `llama-server` through `SIMPLD_LLAMA_SERVER`,
`resources/backend/llama`, `runtime/llama`, or PATH. `model.server_arguments`
passes the fixed context to llama-server and uses `hardware.settings` for batches and threads. It passes no
`-ngl`: llama-server's `--fit on` (which only adjusts unset arguments) puts as many layers on the GPU as leave
`FIT_TARGET_MIB` (2 GB) free and runs the rest on the CPU; never pin `-ngl`, or the fitter can't move layers.
`tokens()` yields raw text, which is the
contract `tool_chat.py` relies on: `<think>…</think>`, the answer, then Qwen-XML tool calls.
The server is driven through `POST /v1/chat/completions` (streamed, with `tools` and
`chat_template_kwargs`: `enable_thinking`, `reasoning_effort`), so the model's own chat template renders the
prompt and the server keeps the conversation's KV cache. `_chat_stream` turns the streamed
`reasoning_content` / `content` / `tool_calls` deltas back into the raw text above. Never put
`reasoning_effort: "off"` in template kwargs: thinking off is `enable_thinking: false` alone.

**Simpld runtime.** A catalogue entry with `"runtime": "simpld"` (Simpld XL, Qwen4; Simpld XXL, NemoChonk) runs on our InferSSD
fork (github.com/yashneil75/simpld-runtimes), which reads experts from the SSD. The bundler pins a release and its
SHA-256 (Vulkan or Metal package) into `runtime/simpld-runtime`; `runtime.streaming_package` finds it (`SIMPLD_RUNTIME`
overrides). `runtime.start_streaming` runs the package's own Python with the runtime's `launch` command, not
`inferssd serve`, which always keeps prompts on disk. The launcher measures the computer on its first run (minutes)
and picks threads and batches, so `model.streaming_arguments` passes only the context and
`hardware.expert_cache_arguments`: the memory the expert cache leaves free (4 GB when the GPU shares system memory,
Macs included; else 2 GB of RAM and 2 GB of VRAM).
Those are the Standard SSD streaming mode; Settings → Models also offers Eco (twice as much free) and Performance
(half), in `hardware.STREAMING_MODES` and the `streaming_mode` setting. Changing it unloads a streaming model. Eco and Performance also shift the launcher's chosen threads by 2
and every engine leaves 2 CPU threads free
(`hardware.THREAD_OFFSETS`, applied by `runtime._STREAMING_ENTRY` wrapping the package's `typed.threadpools`;
check it when the pinned runtime changes). It starts its server in separate processes, so stop it only with
`runtime.stop_streaming` (a stop file, then the process tree). Its lock, settings and logs are in
`~/.simpld/simpld-runtime`; its measurements are in its own data folder (`%LOCALAPPDATA%\inferssd` on Windows).
With `"llama_fallback": True` (XL, the default model) a failed start goes to llama.cpp instead, and the failed log
is kept as `simpld-runtime-failed.log`.

**Added models and engines.** `backend/custom_models.py` puts models people add (Hugging Face or a local `.gguf`) into
`config.MODELS` with `custom: True` (and `local: <path>` for their own file, which must never be moved or deleted), saved
in `~/.simpld/custom-models.json`. Their fields come from the GGUF header (`backend/gguf.py`, size-capped: the file is
untrusted). `custom_models.engines(spec)` says which engines can run a model and `ModelManager.engine()` which one it
uses (`model_engines` choice, else the first); XXL has `llama_optional`, and a custom MoE model needs its arch in
`runtime.streaming_architectures()`. Code that asks "is this on the Simpld runtime?" must use `engine()`, not
`spec["runtime"]`. The Simpld runtime serves one request at a time (`one_at_a_time`).
`store.model_speed` keeps measured speeds; `CompareModels.jsx`/`modelFacts.js` word the comparison, and `scores` in
`config.py` need a source for each number.

**API server.** `backend/api_server.py` is a separate Starlette app on its own port (default 8420), never the app's own
backend port, whose routes can run commands. Keys are `sk-simpld-…`, stored as SHA-256 (`api_keys` table). `Gate` applies the
server's and each key's concurrency; llama-server gets one more slot than the server's limit (`set_slots`,
`--kv-unified`) so the person's own chat never waits. `build_request` rebuilds each request from a whitelist: never
pass a body through (remote image URLs, slot and grammar fields), and responses lose paths and timings.
`backend/tailscale.py` uses the person's installed Tailscale: `serve` for `access: "tailnet"` (never `funnel`), `funnel` for a
public link with `provider: "tailscale"` (the default; else Cloudflare). It runs in the foreground, never `--bg`, so Tailscale
drops the address when the process dies, and takes a port the person's own serve config doesn't use.
The Simpld runtime has no token-count route, so `ModelManager.count` asks it for one token. `backend/tunnel.py` runs a pinned,
SHA-checked `cloudflared` for the public link, only when the person turns it on; its token goes through the
environment and is kept in `tunnel-token.json`, which `mcp_auth.is_private` hides from the model's file tools.

**Vision.** A catalogue entry with an `mmproj` (its projector GGUF, downloaded beside the weights;
`download.projector_path`, and weights from before projectors fetch only the projector). llama-server gets
`--mmproj` when the file is there; `hardware.settings` sizes memory with it (`extra_bytes`).
`ModelManager.sees_images` says whether the loaded model has one. `model.with_images` turns a message's
`images` (data URLs only) into OpenAI image parts; images a tool returned go in a user message after the tool
turn (an image does not go in a tool message), and a model that can't see gets a note instead.
`backend/images.py` decodes, EXIF-rotates and downscales pictures to 720p (long side ≤ 1280, short side
≤ 720) as JPEG; `read_file` returns images through it. A provider's images survive `Toolbox` size caps only
when it sets `sends_images`.

**Simpld XL.** Simpld XL (`Qwen4-35B-A3B-Ora-2.6bpw`, still `DEFAULT_MODEL`) uses
Ora Computing's 2.6bpw split GGUF; its second shard is Unsloth's IQ4_NL engram table,
shard 1 carries the built-in MTP head, and the repo also supplies the BF16 vision projector.
Both engines find the second shard beside the first. The rest of its settings (`server_args`, `kv_cache_bytes`,
`resident_bytes`, `mtp`) are for the llama.cpp fallback. `server_args` keeps the engram table
in system RAM with `-ot per_layer_token_embd=CPU` (token embeddings stay on the GPU; llama-server keeps only
the last `-ot`, so further patterns go comma-separated in one).
The context is fixed at 230,000 tokens. `hardware.settings` budgets 3 GiB for the
Q4_0 KV cache when choosing prompt batch sizes.
Simpld Large is Muse Glimmer 1.5 30B (`Muse-Glimmer-1.5-30B-UD-IQ2_XXS`, Unsloth): one GGUF plus a Q4_K_M
projector, effort levels low–xhigh and no thinking-off; b13522 has its arch, chat parser and 1.5 vision.
The model always drafts with MTP when it ships a head (`--spec-type draft-mtp`); there is no
setting to turn it off.
`backend/tests/extra_models.py` holds retired specs (Ornith 1.5 9B, Qwen 3.5 4B,
Bonsai 27B) that the tests patch into `config.MODELS` to cover multiple catalogue
entries and chat templates. llama.cpp is pinned to `b13522`. The bundler downloads the
upstream Windows Vulkan, macOS arm64 and Linux Vulkan packages from that tag.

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
  is put in the system message by `tool_chat.events` right after the fixed system prompt (`backend/prompt.py`: identity and operating rules, naming the loaded model) and before the date and project lines, so the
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
  `-a universal --copy` (never through a shell string), run by the computer's own `node` >= 22: the pinned
  CLI from the checkout's `node_modules` in dev, `npx skills@<pinned>` otherwise. Telemetry is off in `_env()`, which also disables the CLI's audit.
  Search calls skills.sh's API directly.
- `backend/mcp_servers.py`: MCP client on the official `mcp` SDK (2.x; HTTP goes through `httpx2`).
  `McpManager` owns one task per server (every SDK context manager is entered and exited in that task),
  started in `app.py`'s lifespan. Config is `~/.simpld/mcp.json` (`mcpServers`, plus Simpld's `enabled`,
  `autoApprove`, `disabledTools`, `timeout` keys). Tools reach the model as `mcp__<server>__<tool>`
  within `MCP_TOOL_BUDGET` characters of schemas. Approval reads only the person's config, never
  anything a server sent. Tools only: no resources, prompts or sampling. An edit (`replace`) swaps only
  `CONNECTION_KEYS`, so other hand-written keys in an entry survive.
- `backend/mcp_auth.py`: signing in to remote servers (OAuth), over the SDK's `OAuthClientProvider`. A connection
  never opens a browser: `ConnectionAuth` only adds and renews the saved token, and a refusal puts the server in
  `needs_auth`. `SignIn` runs when the person presses Sign in (`POST …/sign_in` answers once `auth.url` is known; the
  page opens it; a one-page listener on 127.0.0.1 takes the answer, matched by `state`). Tokens are in
  `~/.simpld/mcp-auth.json` (DPAPI on Windows, mode 0600 elsewhere), bound to the connector's address, and must never
  reach mcp.json, `status_of`, logs or the model: `local_tools.file_path` refuses that file. An `Authorization` header in
  the entry wins over signing in. An `oauth` key (`clientId`, `clientSecret`, `callbackPort`, `scopes`) is for services
  without client registration. `backend/tests/testdata/mcp_oauth_server.py PORT` is a test server to try it by hand.
- Skills carry a `group` (`skills._group`: their lock-file source, or the package a linked skill lives in);
  `PUT /api/skills/enabled` switches many at once. `frontend/src/components/skillGroups.js` groups two or
  more for the Skills page and the Tools menu.

**Desktop shell (Tauri).** `src-tauri/src/lib.rs` opens one window and sets `window.__SIMPLD__`
(`backendPort`, `backendToken`, `platform` as `win32`/`darwin`/`linux`) with an initialization script, so the
page knows the backend before its first fetch. `frontend/src/native.js` is the page's only way in: it calls the
shell's commands (`open_folder`, `open_path`, `reveal_path`, `open_url`, `set_theme`, `get_keep_awake`,
`set_keep_awake`), checks GitHub's latest release for updates (a newer one only offers the website's download page: there
is no auto-install), and sends web links to the system browser (`on_navigation` blocks any other page in the
window). The window has no system title bar (`decorations(false)`): `TitleControls.jsx` renders
tauri-controls' `WindowControls` for the OS (Windows/GNOME buttons at the top bar's right end, macOS traffic
lights at its left; the platform is always passed, as its own detection calls a removed OS-plugin command), and
`.bar-drag` is the `data-tauri-drag-region`. `capabilities/default.json` grants the window permissions it needs. There is no AI browser: the browser tools and panel were removed.

**Persistence.** Everything lives under `SIMPLD_MODEL_DIR` (default `~/.simpld`): model weights (one folder
per model id), `conversations.db` (SQLite via `backend/store.py`: projects, conversations, messages,
settings, and `daily_usage`: tokens per local day for the Stats heatmap), `workspace/`, `mcp.json`, `mcp-auth.json`, `mcp-logs/`, and the server logs. Skills live outside it, in the
`.agents/skills` folders above. Downloads (`backend/download.py`) resume per shard and keep
finished shards when a later one fails.

**Frontend.** `frontend/src/api.js` wraps the backend's `/api/*` routes; `App.jsx` owns state. There is no
sidebar: the window is one chat panel with a top bar whose left-hand menu (`AppMenu.jsx`) opens popups
(`Popup.jsx`, a div overlay, not a native `<dialog>`): `ChatsPopup` (search, Ctrl+K), `Workspace.jsx` (Running,
Files, Changes, Stats tabs) and `SettingsPage.jsx` (General with the version and updates, Models, Memory, Skills, Connectors, API; Ctrl+,). Every settings page is built from `SettingsBits.jsx`: flat `Section`s of `set-row` rows, page actions put in the header with `HeaderActions` (the primary button, plus a `MoreMenu` for the rest).
`SkillsPage`/`ConnectorsPage` render inside Settings over `/api/skills` and `/api/mcp`. The composer card holds
the tools (+), model and effort pickers; the folder and permission pickers sit under it. `ModelMenu.jsx`
renders both pickers' menus, the model's with the per-model reasoning levels from `/api/models` `tiers`; model fit labels come from
`min_vram_gb`/`min_ram_gb` against the computer's total memory less what the system uses (`modelFacts.js`), never what is
free now; `llama_min_gb` replaces both when a model runs on llama.cpp instead of the Simpld runtime. `PermissionCard.jsx` is the approval request.
The avatar on the message box: `avatarMood.js` picks an act from the reply state, the answer's newest words and the
draft; `AvatarArt.jsx` draws every act (`ACTS`); `ComposerAvatar.jsx` handles dragging, poking and the easter eggs.
A new tool needs an entry in `TOOL_ACTS`.
Styles live in `frontend/src/styles/`, one file per area (`index.css` says which): colours and sizes only as tokens
from `tokens.css`, and the shared classes in `controls.css` (`.btn`, `.icon-btn`, `.link-btn`, `.switch`, `.tab`,
`.menu`/`.menu-item`, `.notice`, `.code-block`, `.diff`) before a new one. `theme.js` resolves "system", so
`data-theme` on `<html>` is always `light` or `dark`. tauri-controls brings a global Tailwind reset: rendered
Markdown goes in a `.md` element, which restores bullets and headings. `docs/` is the static marketing site (GitHub Pages), not documentation of the code.

**Usage counts.** `backend/usage_counts.py` counts installs, activity and tokens by fetching tiny files of the `usage-counts`
pre-release, whose public download counts are the numbers: no ID, no server. Only installed copies, only after the notice in the
What's new popup (`usage_notice`), and not when `usage_counts` is off. `usage-stats.yml` makes missing files and adds them up into
the `usage-stats` branch (`scripts/usage_stats.py`); never re-upload a counter, which restarts it. A new counter means updating the
notice, the setting's text, the README and the website first: they list everything that is counted.

**Changelog.** `CHANGELOG.md` is built into the frontend (`Changelog.jsx`): add a `## x.y.z (date)` entry at the top
for changes people should hear about. It shows in Settings → Changelog, and entries newer than the last one seen
open in a popup. A release takes its number from the root
`package.json` (keep `frontend/package.json`, both lock files and `src-tauri/Cargo.toml`/`Cargo.lock` the same); a push to `main` whose version is
already released builds but publishes nothing.

**Release.** `.github/workflows/release.yml` builds per target (`windows-cuda`, `windows-vulkan`,
`macos-metal`, `linux-*`) by passing the target to `bundle-runtime.mjs`; `tauri build` copies
`dist-backend/simpld-backend/`, `runtime/llama/` and `runtime/simpld-runtime/` into the app's `backend/` resources (`tauri.conf.json`
`bundle.resources`) and makes an NSIS installer, a DMG or an AppImage. The Mac app is signed ad hoc, or with a Developer ID
and notarized when the `APPLE_*` secrets exist (`scripts/sign-macos.sh`; an unsigned arm64 app shows as "damaged"), and
`scripts/verify-macos.sh` checks the DMG's signatures and starts the backend and both engines from it. Only `main` publishes: a manual run on another branch just builds. CI builds on Node 24 and stable Rust.
