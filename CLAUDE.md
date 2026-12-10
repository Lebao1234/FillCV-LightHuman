# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

Internal web app for Light Human (recruitment company): separated architecture with a thin custom Starlette backend API and a React + Vite frontend written in plain JavaScript/JSX (no TypeScript). Flow: upload candidate CV (PDF/image/DOCX) → rule-based extractor runs on server to build JSON profile → staff review/edit → export branded "Candidate Profile" PDF with candidate contact info removed. **No external AI/API calls — even for translation**: CV reading uses on-premise rule-based extractor; Vietnamese ↔ English translation uses **offline machine translation running on the server** (`services/translation/`, CTranslate2 + Opus-MT pairs `opus-mt-vi-en` / `opus-mt-en-vi`, models at `data/models/`), absolutely no network translation. NLLB-200 not used (CC-BY-NC 4.0 prohibits commercial use).

Key business & technical docs:
- `docs/SKILL.md` — **PDF standard** (layout, what to omit, filename `LH - CV <Position> - <FullName> - <ddmmyyyy>.pdf`, checklist). Template and checker implement this.
- `docs/api.md` — **independent API contract**, single source of truth for endpoints, methods, params, and response shapes between backend and frontend.
- `docs/design-system.md` — design token system (single source from `system/infra/tokens.py`, generates `web/src/tokens.css`).
- `docs/prompts/system_prompt.txt` — final OpenAI prompt (archived), detailed spec for rule-based extractor.
- `docs/de_xuat_bo_openai.md` — plan to replace OpenAI. `docs/data-privacy-policy.md` — data policy. `docs/proposals.md`, `docs/deployment-cloudflare-tunnel.md` — deployment.

Users communicate in Vietnamese. Identifiers in English (PEP 8: functions, variables, classes, dict keys, keys in `config/*.toml`, filenames); display strings, PDF text, comments/docstrings in Vietnamese. Every Python function/class and every JavaScript function/component has a one-line Vietnamese comment (`#` or `//`) right above — maintain this convention for new code.

## Working Principles & Code Optimization

1. **Think Before Coding**: State assumptions before writing code; if requirements are ambiguous or have multiple interpretations, present trade-offs explicitly and ask instead of silently choosing. If a simpler way exists, propose it directly.
2. **Simplicity First**: Write minimal code that correctly solves the problem; no extra features, config, or abstraction layers for one-off use; avoid cramming multiple responsibilities into one long file.
3. **Surgical Changes**: Only modify parts directly related to the request, preserve surrounding style and code; clean up imports/variables/functions made redundant by your own changes.
4. **Goal-Driven Execution**: Convert tasks into verifiable criteria (e.g., `ruff check`, `pytest`, `npm run test`, `docker compose up -d --build`) and run checks before and after changes until they pass.

## Repository Layout

- Root: `README.md`, `CLAUDE.md`, `docs/`, `.github/` (CI + dependabot), `data/` (never committed), and implementation:
  - `Dockerfile` + `.dockerignore` at root — (build context = repo root), multi-stage build: stage 1 uses Node 22 to build `web/` to `web/dist`, stage 2 installs Python 3.13 + Chromium, stage 3 runtime non-root `appuser`. Shared for Docker Compose, CI/CD, and PaaS.
  - `web/` — frontend React + Vite + Tailwind CSS + Vitest. Builds to `web/dist`. All network calls go through ONE module `web/src/api/client.js`; no scattered `fetch()` in components.
  - `system/` — backend Starlette API (`api/`) and all core logic (`core/`, `services/`, `infra/`, `config/`, `tests/`), `requirements*.txt`.
  - `docker-compose.yml` — builds from repo root (`build: .`), mounts `data/output`, `data/logs`, `data/models` (MT models, read-only) and `system/config`, `system/assets`; app only `expose`s 8000, `nginx` service opens port 80 (`nginx/conf.d/fillcv.conf`: disables buffering for SSE `/api/cv/extract`, `client_max_body_size` ↔ `MAX_UPLOAD_MB`).
- `system/` — working directory for all Python commands and backend CI jobs. Paths below (`infra/…`, `services/…`, `config/…`, `api/…`) are relative to `system/`; `docs/…` and `web/…` are relative to repo root.

## Commands

### Backend (Python & API)

```powershell
cd system                                         # run from system/
python -m pip install -r requirements-dev.txt     # app + dev/test libs
python -m playwright install chromium             # required: PDF rendered via Chromium
python -B -m api.server                              # run API server at http://127.0.0.1:8000

python -B -m pytest -q                               # all backend tests
python -B -m pytest -q -m "not slow"                 # skip tests that need real Chromium
python -B -m pytest -q tests/test_api_contract.py    # API contract tests per docs/api.md
python -B -m pytest -q tests/test_smoke_e2e.py       # E2E smoke test with Playwright on fake_candidate.json
python -B -m infra.tokens --write                    # generate web/src/tokens.css and print markdown table
```

### Frontend (React & Vite)

```powershell
cd web                                            # run from web/
npm install                                       # install dependencies
npm run dev                                       # Vite dev server at http://localhost:5173 (proxies to 8000)
npm run lint                                      # ESLint check
npm run test                                      # unit/component tests via Vitest
npm run build                                     # build static assets to web/dist
```

Run a single test file: `npx vitest run src/test/routes.test.jsx` (from PowerShell, not Git Bash).

### Docker

```powershell
# Run from repo root
docker compose up -d --build                      # access at http://localhost (port 80 via nginx)
```

- After adding features or finishing code changes, always run `docker compose up -d --build` from repo root to rebuild and launch latest containers.

- **Testing**:
  - Backend: `system/tests/test_api_contract.py` (full API contract vs `docs/api.md`, monkeypatches extractor and render), `system/tests/test_smoke_e2e.py` (E2E smoke test with Playwright on `fake_candidate.json`), `system/tests/test_export_language_logging.py`, `system/tests/test_rules_layout.py`.
  - Frontend: `web/src/test/` (Vitest + Testing Library: `ExtractionPanel`, `ProfileForm`, `StatusBar`, `routes`, `client.js`). Run Vitest from PowerShell (fails in Git Bash with `reading 'config'` error); single file: `npx vitest run src/test/routes.test.jsx`.
  - When modifying backend code, run `ruff check` from `system/` (config has `cache-dir = "../.ruff_cache"` in `system/ruff.toml`; if using `--isolated`, pass `--cache-dir ../.ruff_cache`) and always run Python with `-B` (`PYTHONDONTWRITEBYTECODE=1`) to avoid creating `__pycache__` in source; share `.pytest_cache` and `.ruff_cache` at repo root (no duplicates inside `system/`). `system/conftest.py` also disables `dont_write_bytecode` and points `cache_dir` to `../.pytest_cache`.
- On Windows, set `PYTHONIOENCODING=utf-8` when scripts print Vietnamese if console shows `UnicodeEncodeError`. Scripts running outside `system/` need `PYTHONPATH=.` (from `system/`).
- Config: all values have defaults in `infra/settings.py` (or `config/company.toml`) and can only be overridden via **environment variables** (`HOST`, `PORT`, `CORS_ORIGINS`, `TRUSTED_PROXY_HEADERS`, `CV_EXTRACTOR`, `CV_TRANSLATOR`, `TRANSLATE_MODEL_DIR`, `TRANSLATE_MODEL_DIR_EN_VI`, `TRANSLATE_MAX_CONCURRENT`, `TRANSLATE_QUEUE_TIMEOUT`, `TRANSLATE_THREADS`, `TRANSLATE_PRELOAD`, `EXTRACT_MAX_CONCURRENT`, `EXTRACT_QUEUE_TIMEOUT`, `EXTRACT_RATE_LIMIT_PER_MIN`, `RATE_LIMIT_PER_MIN`, `MAX_UPLOAD_MB`, `MAX_CV_PAGES`, `MAX_RUNS`, `RUN_TTL_MINUTES`, `RUN_STORE_MAX_MB`, `PREVIEW_CACHE_MAX`, `OCR_ENABLED`, `OCR_LANGS`, `OCR_TIMEOUT`, `OCR_MIN_CONFIDENCE`, `OUTPUT_DIR`, `LOG_DIR`, `LOG_MAX_BYTES`, `LOG_BACKUP_COUNT`, `OUTPUT_RETENTION_DAYS`, `RENDER_*`, `COMPANY_CONFIG`, `LOGO_PATH`, `LOGO_HEADER_PATH`, `CHROMIUM_NO_SANDBOX`). No `.env` / `python-dotenv`.

## Architecture

Layered monolith, single Python process, preserves semaphore for resource coordination:

- `system/api/` — thin hand-written API layer:
  - `server.py`: Starlette app, mounts static `web/dist`, CORS middleware, startup/lifespan cleans expired files. Auto-docs fully disabled (`/docs`, `/openapi.json`).
  - `routes/`: endpoints grouped by function (`system.py`, `cv.py`, `pdf.py`, `preview.py`, `photo.py`, `common.py`), aggregated via `__init__.py` matching `docs/api.md` contract. Calls `core/pipeline.py`, **NO business logic**. Error messages are pre-written Vietnamese strings.
  - `state.py`: `RunStore` in-memory temp storage (`RunData`) for processing sessions (original images, PDF bytes, photo bytes).
  - Endpoint map (see `docs/api.md` sections 1–6): health, config, extract (SSE), header-footer, validate, translate, pdf/build, pdf/status, preview/original, preview/pdf, pdf/download, photo/crop, photo/preview, photo/delete.
- `web/` — frontend React + Vite + Tailwind CSS v4:
  - `src/api/client.js`: **sole** API caller for client (no `fetch()` scattered in components).
  - `src/App.jsx`: holds all session state (CV, PDF, dirty/saved, translation) and shares via `Outlet context`; `BrowserRouter` in `main.jsx`, only route `/` (all other paths redirect to `/`). Backend serves SPA via `SpaStaticFiles` (`api/server.py`).
  - `src/pages/HomePage.jsx`: left column loads CV (`ExtractionPanel`), on success shows edit form (`ProfileForm` as `children`) with checklist; right column 2 tabs (`TABS` in `constants.js`): PDF Preview, Original CV. Successful save → rebuild PDF and auto-switch to PDF tab.
  - `src/components/`: UI components (`Header`, `OriginalCvPreview`, `PdfPanel`, `StatusBar`, `StageScreen`, `Field`).
  - `src/components/profile/`: profile edit form (`ProfileForm`, `TranslatePanel`, `GeneralInfoEditor`, `PortraitEditor`, `StatsEditor`, `SectionEditors`, `PortraitCropModal`, `parts.jsx`).
  - `src/styles/`: component CSS grouped (`base.css`, `panel.css`, `pipeline.css`, `profile.css`), loaded in correct order in `src/index.css` under `@layer components`. Tailwind v4 theme mapping in `src/index.css` (`@theme` maps tokens from `tokens.css`).
- `core/pipeline.py` — core business flow: `read_cv()` (validate file → extract → validate schema → portrait), `clean_cv()` + `validate_structure()` (clean & normalize user-edited profile; `/api/pdf/build` always builds from this), `make_pdf()` (build + checklist), `save_copy()` (write PDF + `.json` on download), `content_fingerprint()`, `stage_labels()`.
- `core/pdf_status.py` — `compute_status()`: logic for enabling/disabling "Download PDF" button and status labels lives in backend. Frontend only displays result, does not reimplement logic.
- `services/extraction/` — rule-based extractor (`rules/`: `extractor.py` orchestrates, `content_base.py`/`content_tables.py`/`content_experience.py`/`content_education.py` build content, plus `ocr.py`, `pdf_text.py`, `personal.py`, `sections.py`, `rulebook.py`, `text_patterns.py`, `dates.py`, `analysis.py`, `translation.py`, `measure.py`) or manual empty shell (`manual.py`). Image CVs (PNG/JPG) and scanned/bad-font PDFs read via offline OCR `rules/ocr.py` (calls `tesseract` installed in Docker, reads TSV, OpenCV/Pillow preprocessing, merges into `Line` then uses shared `pdf_text.layout_page`/`finalize_lines`); does NOT use PyMuPDF's OCR class (loses whitespace after accented chars). `.docx` files converted to PDF via `docx_convert.py` (LibreOffice headless `soffice`) to reuse read, preview, and header/footer pipeline.
- `services/portrait.py` — Haar cascade face detection (OpenCV), crops 29:38 frame (`crop_portrait`, `normalize_portrait`) and extracts portrait from PDF/DOCX/original image (`extract_photo`).
- `services/pdf/` — separated by responsibility: `render.py` (logo, filename, builds HTML → Chromium PDF per standard template), `header_footer.py` (header/footer-only mode on original CV: redacts contact info, inserts Light Human Header & Footer), `render_worker.py` (independent Chromium Playwright), `pdf_utils.py` (measures last page layout), `labels.py`, `template/` (`template.html`, `header_footer.html`, `template.css`).
- `services/translation/nmt.py` — offline vi ↔ en profile translation: `Ct2Engine` (Opus-MT, one model per direction) combined via `PairEngine` (`TRANSLATE_MODEL_DIR` = vi→en, `TRANSLATE_MODEL_DIR_EN_VI` = en→vi); `Ct2MbartEngine` (VinAI, AGPL) and `Ct2NllbEngine` (NLLB, CC-BY-NC) for experiments only; `translate_cv(cv, target)`, `supported_targets()` (see `docs/dich-may-offline.md`); model conversion/benchmark scripts in `system/scripts/`.
- `services/privacy/checks.py` — PII detection + PDF quality checklist.
- `infra/` — `settings.py`, `tokens.py`, `logging_setup.py`, `storage.py`.

## Names Must Stay In Sync Across Files

- **API Contract**: `docs/api.md` ↔ `system/api/routes/` ↔ `web/src/api/client.js`.
- **Design Tokens**: `system/infra/tokens.py` ↔ `web/src/tokens.css` ↔ `docs/design-system.md`.
- Variables in `template.html` ↔ kwargs of `render.render_html()`.
- Placeholder `{name}` in `footer_intro` ↔ `render_worker.footer_html()`.
- Keys `[text.vi]`/`[text.en]` in `pdf_labels.toml` ↔ `t.*` in template and `labels.texts()`.
- Checklist dict `{code, item, ok, detail}` and PII dict `{field, kind, value}`.
- 20 MB upload limit must match at `MAX_UPLOAD_MB` and nginx `client_max_body_size`.

## Constraints

- **No external AI/API calls**: no OpenAI, no network translation (no deep-translator / Google Translate), all CV data stays on server. Offline MT (`/api/cv/translate`) allowed because it runs locally; `kind="text"` slots from `collect_slots` go to MT; skill tags, numeric values, info lines, gender, section titles check terminology table first, only MT if missing and still in source language (`nmt._machine_ok`) so PDF doesn't mix languages; time only swaps "Nay" ↔ "Present"; company names only translate entity type per fixed rule `translate_company()` — "Công ty Cổ phần X" ↔ "X Joint Stock Company" — proper name X unchanged; full names, schools, contact info, technical tool names never translated. Translation is **draft only** (segments failing checks keep original, noted in `model_notes`), user must review; translated segment content never logged. Must never silently produce PDF mixing two languages: if translation fails, keep source language or ask user. New models must have commercial-friendly license.
- **Privacy protection**: Never log CV content, names, or original filenames. Use `mask_filename()` (`pdf#<sha8>`).
- **Error logging**: every `except` block in `system/` must leave a trace via `logging_setup.log_error(log, "ERR_CODE", "description", ...)` — no silent swallowing, no bare `log.exception`. This writes `[ERR_CODE#error_id]` to `app.log` and a JSON line to `data/logs/app_errors.jsonl`; API returns `error_code` + `error_id` in error JSON (`routes._server_error`, section 1.3 `docs/api.md`). Never return `str(e)` to user; use `exc_info=False` when exception message may contain CV content or filenames (pydantic `ValidationError`, `OSError` with paths).
- **Pixel-perfect output**: Generated PDF must match SKILL.md reference pixel-for-pixel.
- **Single process**: App runs as one process only (Starlette + uvicorn on 127.0.0.1:8000; container binds 0.0.0.0:8000 but not published directly outside host).
- Pin `opencv-python-headless<5` — v5.x drops Haar cascade used for portrait cropping.
- Test data only uses fake data in `system/tests/fixtures/fake_candidate.json`.