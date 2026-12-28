# Simpld Desktop

Desktop chat app with a React frontend, a FastAPI backend, and a Tauri shell.
The backend runs Simpld Small, Medium and Large through mainline llama.cpp, and Simpld XL and XXL through the
Simpld runtime, which reads their experts from the SSD.

```
Simpld-Desktop/
  backend/          Python API: app.py (FastAPI), config.py, store.py,
                    model.py (server lifecycle), runtime.py (finds and starts
                    llama-server), hardware.py,
                    download.py, requirements.txt,
                    tool_chat.py + toolbox.py (agent loop and its tools),
                    skills.py (Agent Skills), mcp_servers.py (MCP connectors), mcp_auth.py (their sign-in)
    test_store.py   SQLite store tests (15 tests)
  backend_main.py   PyInstaller entry point (freezes backend/ to an exe)
  frontend/         React + Vite app (src/, public/fonts/, dist/ after build)
  src-tauri/        Rust shell: window, backend sidecar, folder dialog, keep awake
  runtime/llama/    llama-server and its libraries (npm run runtime:bundle, not in git)
  runtime/simpld-runtime/  the Simpld runtime's package, for Simpld XL and XXL (same command)
  dist-backend/     Frozen backend (build artifact, not in git)
  src-tauri/target/ Installers under release/bundle/ (build artifact, not in git)
```

## The desktop app (installer)

```
npm run dist
```

This freezes the Python backend, bundles mainline llama.cpp, builds the frontend, and packages
the app with Tauri into `src-tauri/target/release/bundle/` (an NSIS installer on Windows, a
DMG on macOS, an AppImage on Linux). Building needs Rust (stable) as well as Python and Node.
llama.cpp ships in `backend/llama` beside the frozen backend and uses
Vulkan on Windows and Linux, and Metal on macOS.

Install it and open Simpld. The backend starts `llama-server` on a private
127.0.0.1 port with a random API key, and stops it when the app quits (or if the
backend crashes). Launching again focuses the existing window.

Simpld runs **Simpld XL**
([Qwen 4 35B-A3B, Ora 2.6bpw](https://huggingface.co/oracomputing/Qwen4-35B-A3B-Ora-GGUF), ~24.3 GB
including Unsloth’s bundled IQ4_NL engram table, built-in MTP head, and BF16 vision projector).
In **Settings → Models**, there is no speed option: MTP runs whenever the model ships a
prediction head, and Simpld XL's head is built into shard 1.

XL runs on the [Simpld runtime](https://github.com/yashneil75/simpld-runtimes), which reads its experts from
the SSD through a cache (see Simpld XXL below). On a laptop with an Arc 140T and 32 GB of memory it writes
17-21 tokens a second, where llama.cpp usually writes 12-13, and leaves several GB free where llama.cpp used
nearly all of it.
Where the runtime can't start, XL falls back to mainline llama.cpp's server (`llama-server`, pinned to
ggml-org/llama.cpp `b13522`), with the engram table in system RAM via `-ot` and the rest of the weights on
the GPU. The failed start's log is `simpld-runtime-failed.log`, beside the weights' folders.

```
python -m backend.download Qwen4-35B-A3B-Ora-2.6bpw
```

Simpld Small ([Spark-X2.6-4B uncensored, mradermacher i1-Q4_K_M](https://huggingface.co/mradermacher/Spark-X2.6-4B-uncensored-i1-GGUF),
~2.6 GB, text only) is the lighter option: 128K context with Q4_0 KV caching and a
1.5 GiB KV budget. Its chat template accepts thinking `low` and `high` (default), plus off.
Download it with `python -m backend.download Spark-X2.6-4B-uncensored-i1-Q4_K_M`.

Simpld Medium ([Gemma 4 12B it QAT Q4_0, Heretic v3 decensored, OS-Software](https://huggingface.co/OS-Software/gemma-4-12B-it-qat-q4_0-uncensored-heretic-v3-GGUF),
~6.9 GB with its Q8_0 vision projector) sits between them and needs about 8 GB of graphics memory:
200K of its 256K context with Q4_0 KV caching (only 8 of its 48 layers are full attention, so
the cache is about 1 GB). Gemma 4 thinks or doesn't, with no effort levels.
Download it with `python -m backend.download gemma-4-12B-it-qat-heretic-v3-Q4_0`.

Simpld Large ([Muse Glimmer 1.5 30B, Unsloth UD-IQ2_XXS](https://huggingface.co/unsloth/Muse-Glimmer-1.5-30B-GGUF),
~12.4 GB with its Q4_K_M vision projector) sits between Medium and XL and needs about 12 GB free:
256K of its 1M context with Q4_0 KV caching (only 13 of its 52 layers are full attention, so
the cache is about 1 GB). Its template offers `low`, `medium`, `high` and `xhigh` (its default),
with no thinking-off switch.
Download it with `python -m backend.download Muse-Glimmer-1.5-30B-UD-IQ2_XXS`.

Simpld XXL ([NemoChonk Nano 95B-A7B, ISTA-DASLab GSQ-RCO IQ3_XXS](https://huggingface.co/ISTA-DASLab/NemoChonk-Nano-95B-A7B-Preview-GSQ-RCO-GGUF),
~37 GB, text only) is the biggest and slowest: about 6 tokens a second on a laptop with an Arc 140T and 32 GB
of memory. It has a 256K context, and its template offers `low` and `high` (its default) thinking.
It runs on the [Simpld runtime](https://github.com/yashneil75/simpld-runtimes), pinned to `261226.854`:
4 GB of it stays in memory, and its experts are read from the SSD through a cache. The cache takes the
memory to spare, leaving 4 GB free where the GPU shares the computer's memory (integrated GPUs and Macs),
or 2 GB of system memory and 2 GB of graphics memory with a graphics card. It shrinks when other programs need
room. The first start on a computer takes a few minutes, to measure it.
Download it with `python -m backend.download NemoChonk-Nano-95B-A7B-GSQ-RCO-IQ3_XXS`.

### Your own models, and the engine

**Settings → Models → Add a model** takes a Hugging Face GGUF repo (split files and vision projectors included) or a
`.gguf` already on the computer, which is used where it is and never moved or deleted. Simpld reads the file's header
for its context, memory needs and thinking levels. The list is `~/.simpld/custom-models.json`.

A model's **Details** choose its engine where both can run it: the Simpld runtime or llama.cpp. That is Simpld XL,
Simpld XXL (on llama.cpp all 37 GB has to fit in memory, so about 40 GB), and any added mixture-of-experts model whose
architecture the Simpld runtime reads from the SSD. The Simpld runtime answers one request at a time.
**Compare** puts two models side by side, with the speed measured on this computer once each has been used.

Simpld XL uses a fixed 230,000-token context. On llama.cpp its KV cache is Q4_0, and the backend
budgets 3 GiB for it when choosing prompt batch sizes.
Reasoning streams into the **Show thinking** dropdown and is saved with the reply.
The **Reasoning** selector beside the model offers only the levels that model's
chat template accepts, and remembers your choice. It passes the model's native
`reasoning_effort` into the GGUF's own chat template. Simpld XL offers `low`,
`high` (default), `xhigh`, and an option to turn thinking off
(`enable_thinking: false`, with Qwen 4's non-thinking sampling).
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

**Skills** and **Connectors** each have their own page in Settings.

A skill is a folder with a `SKILL.md` ([Agent Skills](https://agentskills.io) format):
instructions the AI loads when a job calls for them, plus any files they mention.
Simpld finds skills in `<project>/.agents/skills`, `<project>/.claude/skills`,
`~/.agents/skills` and `~/.claude/skills`, so skills installed for other agents work
too. The model sees a short list of the enabled ones and a single `skill` tool that
returns a skill's instructions; typing `/skill-name` in a message loads one directly.
Adding, updating and removing skills goes through the npm
[`skills`](https://github.com/vercel-labs/skills) CLI, run with the computer's own
Node.js 22 or newer (through `npx`), so adding skills needs Node.js installed. Its telemetry is turned
off (`DISABLE_TELEMETRY`), which also turns off the CLI's skills.sh audit: only add
skills from sources you trust. Most GitHub sources need Git installed.

A connector is an [MCP](https://modelcontextprotocol.io) server: a program on this
computer (`command` + `args`) or a web address (streamable HTTP, or SSE for older
servers) whose tools the AI can call. They are saved in `~/.simpld/mcp.json` in the
same `{"mcpServers": {...}}` shape other MCP apps use, so a config from a server's
documentation can be pasted in. Simpld asks before each connector tool runs unless
you choose **Always allow** for that tool or connector, or use the allow-everything
mode.

A web connector that needs an account shows a **Sign in** button. It opens the service's
own page in your browser (OAuth with PKCE), and Simpld renews the sign-in until you press
**Sign out**. The sign-in is kept in `~/.simpld/mcp-auth.json`, apart from the settings:
encrypted for your Windows account on Windows, and readable only by your user on macOS and
Linux. A service that gives out keys instead takes one in the connector's **Key** field. One
that makes you register an app first takes its client ID under **More options**.

Connectors started with `npx` or `uvx` need Node.js or uv on
the computer. Each server's log is in `~/.simpld/mcp-logs/`.

## Dev

Use Python 3.11 and Node.js 22.12 or newer. Install the Python dependencies, then bundle llama.cpp:

```powershell
python -m pip install -r backend/requirements.txt
npm run runtime:bundle
```

`runtime:bundle` installs the llama.cpp build pinned in `scripts/bundle-runtime.mjs`
into `runtime/llama`, and the Simpld runtime into `runtime/simpld-runtime`. Set `SIMPLD_LLAMA_SERVER` to use
a different llama-server executable, or `SIMPLD_RUNTIME` a different Simpld runtime package folder.
Install `pyinstaller` to build the desktop bundle.

Run `npm ci` and `npm --prefix frontend ci` to install the Node dependencies,
then run `npm run dev` to open the app (Rust stable is needed for the Tauri shell).
The shell starts its Python sidecar; with `SIMPLD_PORT` set to a backend that is already
running (`npm run backend`), it uses that one instead.
llama-server runs with flash attention and Q4_0 KV caching. It keeps each model's context and
puts as many layers on the GPU as leave 2 GB of graphics memory free (`--fit`); the rest run on
the CPU, so a model larger than the card still loads, just slower. Each reply streams
from `/v1/chat/completions`, which renders the model's own chat template and keeps the
conversation's KV cache between turns, so only a new message is prefilled. The backend
rebuilds the raw text tool calls and reasoning need (`<think>`, the answer, Qwen-XML
tool calls) from the reasoning, answer and tool-call deltas.
The server's log is `llama-server.log` in the model folder.

For browser-only development, run `npm run backend` and
`npm run frontend:dev` in separate terminals.

## API server for other apps

**Settings → API** serves the selected model at `http://127.0.0.1:8420/v1` in OpenAI's format
(`GET /models`, `POST /chat/completions` with streaming, tools and images). It is off until you turn it on, and
every request needs a key (`sk-simpld-…`, shown once and stored only as a hash).

- **Limits.** Requests at once and tokens per request (prompt and answer), for the server and for each key. Requests past
  the server's limit wait their turn; past a key's own limit they get a 429.
- **Who can reach it.**
  - *This computer*, or *My network* (unencrypted, for networks you trust).
  - *My devices*: devices in your own [Tailscale](https://tailscale.com/download) network, from anywhere, encrypted
    (`tailscale serve`).
  - *Public link*, through Tailscale (`tailscale funnel`: a lasting address, streaming, decrypted only on your computer;
    needs Tailscale installed and a free account) or Cloudflare. Cloudflare's quick link needs no account (`cloudflared` is
    downloaded the first time), but its address changes at each start and it doesn't support streaming; a tunnel on your
    own domain, connected with its token, does both.
  - Tailscale's HTTPS addresses carry your computer's Tailscale name, which certificate logs make public. Rename the
    computer in Tailscale first if its name is private.
- The model runs on this computer, so the computer has to be on with Simpld open.

```python
from openai import OpenAI
client = OpenAI(base_url="http://127.0.0.1:8420/v1", api_key="sk-simpld-...")
```

## Anonymous usage counts

GitHub keeps the counts. The `usage-counts` pre-release has tiny files named after what they count, and the installed app
fetches one to add 1 to its public download count (`backend/usage_counts.py`): once ever for the install, then at most once a
day for being in use that day, week and month, and for the tokens processed, in thousands. It sends no ID, version, chats, files or
model names, so nothing ties two counts to one copy. GitHub sees an IP address with each request, as with the update check.

`usage-stats.yml` adds them up every day into the `usage-stats` branch. The totals are estimates: an install is a computer, not a
person, copies with counts turned off are missing, GitHub merges close repeats from one internet connection (so people sharing
one can be missed), and anyone can raise a public counter.

Nothing is counted before the notice in the app has been seen. Turn it off in **Settings → General → Privacy**, or set
`DO_NOT_TRACK=1`. Copies run from source never count.

## Mac signing

The release workflow signs the Mac app ad hoc and checks every signature in the DMG. People still have to allow it once in
System Settings → Privacy & Security. To have it open normally, add these repository secrets from a paid Apple Developer
account, and the workflow signs with it and notarizes: `APPLE_CERTIFICATE` (base64 .p12),
`APPLE_CERTIFICATE_PASSWORD`, `APPLE_SIGNING_IDENTITY`, `APPLE_ID`, `APPLE_PASSWORD` (an app-specific password) and
`APPLE_TEAM_ID`. Running the workflow by hand on another branch builds the installers without publishing a release.

## Backend API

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

- `GET|PUT /api/server`, `/api/server/keys` (the API server), `POST /api/models/custom`, `…/custom/find`,
  `PUT /api/models/engine/{id}`
- `GET /api/skills`, `GET /api/skills/search?q=`, `POST /api/skills/install`, `…/inspect`, `…/update`, `…/create`,
  `GET|DELETE /api/skills/{id}`, `PUT /api/skills/{id}/enabled`
- `GET /api/mcp`, `POST /api/mcp/servers`, `PUT|DELETE /api/mcp/servers/{name}`, `…/enabled`, `…/auto_approve`,
  `…/tools/{tool}`, `…/reconnect`, `POST|DELETE …/sign_in`, `POST …/sign_out`, `POST /api/mcp/import`

The Tauri shell provides the folder picker, opening files, keep awake and the update check
(it tells you about a newer GitHub release; downloading it is up to you). The window draws its
own title bar, with each OS's window buttons from
[tauri-controls](https://github.com/agmmnn/tauri-controls).
