# Simpld Desktop

Desktop chat app. React (Vite) frontend, Python (FastAPI) backend that runs models
through a managed llama.cpp server (`llama-server`), Electron frameless shell.

```
Simpld-Desktop/
  backend/          Python API: app.py (FastAPI), config.py, store.py,
                    model.py (llama-server lifecycle), runtime.py, hardware.py,
                    download.py, requirements.txt
    test_store.py   SQLite store tests (15 tests)
  backend_main.py   PyInstaller entry point (freezes backend/ to an exe)
  frontend/         React + Vite app (src/, public/fonts/, dist/ after build)
  electron/         main.cjs (window + backend sidecar), preload.cjs (bridge)
  runtime/llama/    llama-server and its libraries (npm run runtime:bundle, not in git)
  dist-backend/     Frozen backend (build artifact, not in git)
  release/          Installer + portable exe (build artifact, not in git)
```

## The desktop app (installer / portable exe)

```
npm run dist
```

This builds the frontend, freezes the Python backend, downloads the pinned
llama.cpp build (`npm run runtime:bundle`), and packages the app into `release/`.
The llama.cpp build ships beside the backend as `resources/backend/llama`.
Release builds use llama.cpp's own CUDA 12.4 (Windows), CUDA 12.8 (Linux),
Vulkan, or Metal (macOS) build; CUDA builds include llama.cpp's CUDA runtime.

- `Simpld-0.1.0-setup.exe` — installer (Start Menu shortcut, uninstaller)
- `Simpld-0.1.0-portable.exe` — single file, runs anywhere

Double-click either to open Simpld. The backend starts `llama-server` on a private
127.0.0.1 port with a random API key, and stops it when the app quits (or if the
backend crashes). Launching again focuses the existing window.

The installer includes llama.cpp. New installs start on **Qwen 3.5 4B**
(Q6_K, ~3.5 GB), which downloads on the first message. After that, Simpld starts
on whichever model was chosen last. Open **Settings → AI models** to download
**Ornith 1.5 9B**, **Bonsai 2.5 27B**, or **Qwen 4 35B** in three sizes
(Q2 ~28 GB, Q4 ~35 GB, Q6 ~51 GB), or run this command. Qwen 4 comes as two
GGUF shards, which download into the same folder; llama.cpp loads them as one model.
The second shard is only Qwen 4's n-gram (engram) table. Simpld keeps it
memory-mapped from disk on the CPU side (`--load-mode mmap --lazy-mode on
--override-tensor per_layer_token_embd=CPU`), so only the rows it needs are read
from the SSD. Only the first shard has to fit in memory: about 16 GB (Q2),
24 GB (Q4) or 29 GB (Q6), plus room for the context.

```
python -m backend.download Qwen3.5-4B
```

Simpld uses up to a 256K context for text chat with Q4 KV caching. On smaller
GPUs it shortens the context to fit (never below 120K) before using the CPU.
Reasoning streams into the **Show thinking** dropdown and is saved with the reply.
The **Reasoning** selector beside the model offers only the levels that model's
chat template accepts, and remembers your choice. It passes the model's native
`reasoning_effort` into the GGUF's own chat template: `medium` and `xhigh` for
Bonsai ([model documentation](https://huggingface.co/prism-ml/Ternary-Bonsai-2.5-27B-GGUF)),
and `low`, `high` (default) and `xhigh` for Qwen 4, which can also turn thinking
off (`enable_thinking: false`, with Qwen 4's non-thinking sampling).
Weights and chats live in
`%USERPROFILE%\.simpld` on Windows and `~/.simpld` on macOS and Linux. Existing
model files remain on disk when you upgrade.

## Dev

Use Python 3.11 and install the Python dependencies, then download llama.cpp:

```powershell
python -m pip install -r backend/requirements.txt
npm run runtime:bundle
```

`runtime:bundle` fetches the build pinned in `scripts/bundle-runtime.mjs` into
`runtime/llama`: Vulkan on Windows and Linux, Metal on macOS. Pass a target for
another build, for example `node scripts/bundle-runtime.mjs windows-cuda`. To use a
`llama-server` you built yourself, set `SIMPLD_LLAMA_SERVER` to its path.
To support a new model architecture, raise `release` in that script to a llama.cpp
build that has it. Install `pyinstaller` to build the desktop bundle.

Run `npm ci` and `npm --prefix frontend ci` to install the Node dependencies,
then run `npm run dev` to open Electron. Electron starts its Python sidecar.
Each model runs in its own `llama-server` process with flash attention, Q4 KV
caching, and `--fit` placing as many layers on the GPU as fit. Each reply renders
the model's chat template with `/apply-template` and streams raw text from
`/completion`, so tool calls and reasoning reach the backend as the model wrote them.
The server's log is `llama-server.log` in the model folder.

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

Electron provides the folder picker and update controls. The title bar uses
native window controls and a draggable header.

# TODO migrate to Atlassian Design System
