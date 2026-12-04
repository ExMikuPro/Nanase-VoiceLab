# AGENTS.md — Nanase VoiceLab (`Mio-voice`)

Local Qwen3-TTS (VoiceDesign & Base Voice Cloning) and Breeze-TTS-2 workstation for Apple Silicon (`mlx-audio`) and Windows/Linux NVIDIA CUDA (`torch`, `qwen-tts`, `breeze-tts`), powered by FastAPI and zero-build native HTML/CSS/JS.

## 1. Repository Map

### Backend (`app/`)
- `app/web.py`: FastAPI entrypoint. Serves `/` (`index.html`), `/assets/*`, `/lab/config`, `/lab/takes`, `/lab/clone`, `/lab/profiles`, `/lab/history`, `/lab/unload`, and mounts sub-routers.
- `app/lab_schema.py`: Shared Pydantic request schemas (`Take`, `Script`, `BatchRequest`, etc.).
- `app/studio_projects.py`: Project CRUD, appearance (`icon`, `color`), role `templates`, and audition/line batch orchestration.
- `app/project_library.py`: File library & take-files management (`/lab/projects/{id}/files`, `/lab/take-files`).
- `app/journey.py` & `app/narrator.py`: `/journey` video script narration, timeline alignment, and Remotion export.
- `app/audio_generator.py`, `app/reference_models.py`, `app/config.py`: Model lifecycle (`get_model`, `unload_model`), platform selection (`USE_CUDA`), and pinned Hugging Face snapshots.
- `app/mlx_speech.py` & `app/cuda_speech.py`: Platform-specific speech API routers (`/v1/models`, `/v1/audio/speech`) for MLX and CUDA BF16 backends.
- `app/breeze_source.py` & `app/generation_control.py`: Pinned Breeze inference source fetcher (CUDA) and generation cancellation/control helpers.
- `app/mcp_server.py`: `stdio` MCP server (`FastMCP`) proxying the running FastAPI HTTP API.

### Frontend (`app/static/`)
- `index.html` & `studio.css`: Main workstation shell (collapsible ChatGPT-style sidebar, Composer card, History, File Library, and `<dialog>` modals).
- `studio.js`: Shared helpers (`$`, `api`, `syncList`, `renderTake`, `busy`, `message`), Free Studio form/JSON modes, and Voice Cloning (`cloneMode`).
- `studio-projects.js`: Sidebar navigation (`updateProjectsNav`, `selectWorkspace`, `openProject`), project batches, voice versions, and project/template dialogs.
- `project-library.js` & `batch-playback.js`: File library tab and sequential batch audio playback.
- `journey.html`, `journey.css`, `journey.js`, `natural-auditions.js`: Standalone video script narration page.

### Desktop & Services (`electron/`, `scripts/`)
- `electron/main.js`, `electron/bootstrap.html`, `electron/package.json`: Cross-platform Electron desktop shell and `electron-builder` packaging for macOS, Windows, and Linux.
- `scripts/service.py`, `scripts/windows_service.py`, `scripts/windows-cuda.ps1`: Local loopback server launchers and lifecycle scripts.
- `scripts/build_app.sh` & `scripts/macos_app/main.swift`: Lightweight native macOS `WKWebView` app bundle builder.

## 2. Hard Rules
1. **Zero frontend build step**: Keep `app/static/` as pure HTML + CSS + vanilla JS. Do not introduce React, Vue, Tailwind, Vite, or npm bundling.
2. **Design tokens**: Reuse CSS variables in `app/static/studio.css` `:root` (`--green`, `--panel`, `--surface`, `--line`, `--muted`, `--active-bg`, `--soft-bg`, `--danger`). Do not hardcode off-theme colors.
3. **Preserve DOM & audio playback**: Use `syncList()` from `studio.js` for dynamic lists so polling does not recreate active `<audio>` elements.
4. **Icons**: Use inline `<svg class="ui-icon" fill="currentColor"><use href="#icon-..."/></svg>` referencing Fluent UI System Icons symbols in `index.html` (MIT, see `app/static/fluent-icons.LICENSE`). Do not use emojis as UI icons.
5. **Single model process**: Never load `Qwen3-TTS` weights in a second process (CLI/MCP tools must call the running FastAPI HTTP API).

## 3. Extension Recipes (Where to Insert New Features)

### A. Add a New Field to Free Studio (`自由试音`)
1. `app/static/index.html`: Add the control inside `#form-input` or `#form-direction`.
2. `app/static/studio.js`: Wire default/reset behavior in `profileDirection()` / `resetDirection()`, and include it in `readDirection()` or `#studio` submit payload.
3. `app/lab_schema.py` & `app/web.py`: Add the field to `Take` and handle it in `save_take()`.

### B. Add a New Top-Level Sidebar Mode (Like `声音克隆`)
1. `app/static/index.html`: Add a `<button type="button" class="project-link" id="...">` in `#projects-sidebar` above `<h2>配音项目</h2>`, and add its dedicated input container inside `#studio .script`.
2. `app/static/studio.js`: Track its mode flag alongside `cloneMode`, toggle visibility in `updateInputMode()`, and handle submission in `$("#studio")` `submit`.
3. `app/static/studio-projects.js`: Update `updateProjectsNav()`, `selectWorkspace()`, `openProject()`, and `studioReady` URL state so switching between Free Studio, the new mode, and Projects stays clean.

### C. Add a New Tab Inside Project View (Alongside `配音` / `文件库`)
1. `app/static/index.html`: Add a tab button in `#project-views` and its container below `#studio-view`.
2. `app/static/<feature>.js`: Create a dedicated module following `project-library.js` (`setLibraryProject(id)` / `refreshOpenLibrary(id)`).
3. `app/static/studio-projects.js`: Reset/hide the tab in `openProject(id)` when `id` is empty (Free Studio / Clone).
4. `app/studio_projects.py`: Add project-scoped routes under `/lab/projects/{project_id}/...`.

### D. Add Actions to `⋯` Menus or Modals
1. `app/static/studio-projects.js`: Add menu items in `openFileMenu()` and reuse `<dialog id="project-operation">` (`openOperation()`). Never use `alert()` or `confirm()`.
2. `app/studio_projects.py`: Add the corresponding `PATCH`/`POST`/`DELETE` route.

### E. Add a Standalone Sub-Page (Like `/journey`)
1. Backend: Create `app/<page>.py` exposing an `APIRouter`, then register it in `app/web.py` via `app.include_router(...)`.
2. Frontend: Create `app/static/<page>.html`, `<page>.css`, and `<page>.js`. Always link `/assets/studio.css` before `<page>.css` to inherit the base paper-and-pine-green design system, and keep `<header>` navigation links consistent across pages.

## 4. Verification
- Python syntax & lint: `python3 -m py_compile app/*.py` and `ruff check app/ tests/`
- JS syntax: `node --check app/static/*.js`
- Tests: `uv run --locked python -m unittest discover -s tests`
