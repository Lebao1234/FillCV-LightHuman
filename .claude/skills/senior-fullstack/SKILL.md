---
name: senior-fullstack
description: Comprehensive fullstack development skill adapted for FillCV-LightHuman (Python 3.13, Starlette, Pydantic, Playwright/Chromium, PyMuPDF, OpenCV, Tesseract OCR, CTranslate2 offline translation, React 19, Vite 8, JavaScript/JSX, Tailwind CSS v4, Docker/Nginx). Covers end-to-end feature delivery, layered architecture, privacy/logging invariants, PDF fidelity, and verification workflows. Use when building new features, designing APIs or UI flows, refactoring modules, or auditing fullstack code quality.
---

# Senior Fullstack

Complete engineering guide for designing, implementing, and hardening fullstack features in `e:\FillCV-LightHuman` while preserving data privacy, zero external AI/API calls, structured error logging, resource semaphores, pixel-accurate PDF output, and Docker deployment reliability.

## Tech Stack (FillCV-LightHuman)

- **Backend (`backend/`)**: Python 3.13, Starlette 1.10.0, Uvicorn 0.54.0, Pydantic 2.14.1, Jinja2 3.1.6, MarkupSafe 3.0.3, Playwright 1.64.1 (Chromium), PyMuPDF 2.1, `opencv-python-headless==4.14.0.94` (pinned `<5` for Haar cascade), Pillow 12.3.0, NumPy 2.5.4, `ctranslate2==4.9.1` + `sentencepiece==0.2.3` (offline EnViT5 `vi↔en`), Tesseract OCR, LibreOffice headless (`soffice`), `tzdata` (`Asia/Ho_Chi_Minh`). Dev/test: `pytest`, `httpx2`, `coverage`, `python-docx`, `ruff`.
- **Frontend (`frontend/`)**: React 19.3.1, Vite 8.3.6, **pure JavaScript/JSX** (no TypeScript), Tailwind CSS v4 (`@tailwindcss/vite`), React Router DOM v7.18.6, `@fontsource/be-vietnam-pro`, `qrcode`. Dev/test: ESLint 10, Vitest 5 + Testing Library + jsdom.
- **Deployment**: Multi-stage `Dockerfile` (Node 22 → Python 3.13 + Chromium → non-root `appuser`), `docker-compose.yml` (`app` exposes 8000, `nginx` on port 80 with `nginx/conf.d/fillcv.conf`), GitHub Actions CI/CD (`.github/workflows/ci-cd-system.yml`).
- **Language Convention**: Identifiers in English; UI copy, PDF text, and 1-line `#` / `//` comments above every Python function/class and JS function/component in **Vietnamese**.

## Core Capabilities & Architecture

### 1. Layered Backend Design (`backend/`)

Keep responsibilities cleanly separated in this single-process Python monolith:

- **API Layer (`api/server.py`, `api/routes/`, `api/state.py`)**:
  - `server.py`: Starlette app, `SpaStaticFiles` serving `frontend/dist`, CORS middleware, lifespan cleanup of expired files, auto-docs (`/docs`, `/openapi.json`) disabled.
  - `routes/`: Split by domain (`system.py`, `cv.py`, `pdf.py`, `preview.py`, `photo.py`, `common.py`), aggregated via `__init__.py` matching `docs/api.md`. Routes stay thin and call `core/pipeline.py` — **never** embed business logic in routes.
  - `state.py`: `RunStore` bounded in-memory session storage (`RunData` for original images, PDF bytes, photo bytes) governed by `MAX_RUNS`, `RUN_TTL_MINUTES`, `RUN_STORE_MAX_MB`.
- **Core Business Layer (`core/pipeline.py`, `core/pdf_status.py`)**:
  - `pipeline.py`: `read_cv()`, `clean_cv()`, `validate_structure()`, `make_pdf()`, `save_copy()`, `content_fingerprint()`, `stage_labels()`.
  - `pdf_status.py`: `compute_status()` owns all rules for locking/unlocking the "Tải PDF" button and status labels.
- **Domain Services (`services/`)**:
  - `extraction/`: Rule-based extractor (`rules/`), manual blank template (`manual.py`), offline OCR (`rules/ocr/tesseract.py` via `tesseract`, never PyMuPDF OCR), DOCX conversion (`docx_convert.py` via `soffice`).
  - `portrait.py`: OpenCV Haar cascade face detection + `29:38` crop/normalize (`crop_portrait`, `normalize_portrait`, `extract_photo`).
  - `pdf/`: `render.py`, `header_footer.py` (masks contact info and adds Light Human header/footer), `render_worker.py` (Chromium Playwright), `pdf_utils.py`, `labels.py`, `template/` (`template.html`, `header_footer.html`, `template.css`).
  - `translation/nmt.py`: Offline `vi ↔ en` translation via `T5Engine` (EnViT5, offline) or opt-in `AiEngine` (`TRANSLATE_ENGINE=ai`, masked, EnViT5 fallback) in `data/models/`. Commercial-license models only (never NLLB-200).
  - `privacy/checks.py`: PII detection + PDF quality checklist.
- **Infrastructure (`infra/`)**: `settings.py` (defaults + env overrides; no `.env` / `python-dotenv`), `tokens.py` (single design token source), `logging_setup.py`, `storage.py`.

### 2. Privacy, Security & Resource Invariants (Non-Negotiable)

- **Zero External AI/API**: Never call OpenAI, Google Translate, or any external network API. CV data must stay on the server. Exception: `services/extraction/ai_assist.py`, the single opt-in gateway for the `hybrid` extractor and `TRANSLATE_ENGINE=ai` (masked text only, off by default, local trial only, never logs prompts/replies).
- **No PII in Logs or Responses**: Never log CV content, candidate names, or original filenames — always use `mask_filename()` (`pdf#<sha8>`). Never return `str(e)` to users.
- **Mandatory Error Logging**: Every `except` block in `backend/` must call `logging_setup.log_error(log, "MÃ_LỖI", "câu mô tả", ...)` (writes `[MÃ_LỖI#error_id]` to `app.log` and JSON to `data/logs/app_errors.jsonl`; API returns `error_code` + `error_id`). Set `exc_info=False` when the exception may include CV text or file paths.
- **Semaphores, Rate Limits & Bounds**: Preserve `EXTRACT_MAX_CONCURRENT`, `TRANSLATE_MAX_CONCURRENT`, `EXTRACT_RATE_LIMIT_PER_MIN`, `RATE_LIMIT_PER_MIN`, `MAX_UPLOAD_MB` (20 MB synced with `nginx/conf.d/fillcv.conf` `client_max_body_size`), `MAX_CV_PAGES`, `RunStore` bounds, and `opencv-python-headless<5`.
- **Pixel-Accurate PDF (`docs/SKILL.md`)**: Output PDFs must match the `SKILL.md` brand template pixel-for-pixel.

### 3. Frontend Architecture (`frontend/src/`)

- **Single Client (`api/client.js`)**: All REST and SSE calls go through `frontend/src/api/client.js`.
- **State & Components**: `App.jsx` manages session state via `Outlet context`; `HomePage.jsx` coordinates `ExtractionPanel`, `ProfileForm`, `OriginalCvPreview`, `PdfPanel`, `StatusBar`, `StageScreen`.
- **Tokens & Styling**: `backend/infra/tokens.py` → `frontend/src/tokens.css`, Tailwind v4, `@fontsource/be-vietnam-pro`, no `style={{...}}`, no hardcoded colors, no emoji, WAI-ARIA accessibility.

## Reference Documentation

Read the detailed project guides in `references/` when designing or auditing work:

- `references/tech_stack_guide.md` — Stack patterns, Python/Starlette/Pydantic/Playwright/CTranslate2 rules, token generation, and anti-patterns.
- `references/architecture_patterns.md` — Request lifecycle, SSE extraction, PDF pipeline, offline translation, privacy/logging, and Docker/Nginx topology.
- `references/development_workflows.md` — End-to-end feature workflow, local dev setup, pytest/ruff/vitest/eslint/Docker verification, and troubleshooting.

## Development Workflow

### 1. Inspect Existing Contracts First
- Check `CLAUDE.md`, `docs/api.md`, `docs/design-system.md`, `docs/SKILL.md`, `backend/api/routes/`, `backend/core/pipeline.py`, and `frontend/src/api/client.js`.

### 2. Implement with Safety & Verification
- Backend: update `docs/api.md` if contract changes → implement in `core/`/`services/` → expose via thin `api/routes/` with `log_error()` handling → add/update `backend/tests/`.
- Frontend: update `frontend/src/api/client.js` → update `App.jsx`/`HomePage.jsx`/`components/` using `tokens.css` & Tailwind v4 → add/update `frontend/src/test/`.

### 3. Run Verification & Rebuild Docker
```powershell
# Backend lint + tests (use -B to avoid __pycache__)
cd backend
ruff check
python -B -m pytest -q

# Frontend lint + tests + build
cd ..\frontend
npm run lint
npm run test
npm run build

# Rebuild & restart Docker from repo root
cd ..
docker compose up -d --build
```
