# Tech Stack Guide (FillCV-LightHuman)

## 1. Backend Stack (`backend/`)
- **Python 3.13 + Starlette 1.10 + Uvicorn 0.54**: Single-process API server (`api/server.py`) serving `frontend/dist` and `/api/*` routes (`api/routes/`). Auto-docs (`/docs`, `/openapi.json`) are disabled.
- **Pydantic 2.14 + Core Pipeline (`core/pipeline.py`, `core/pdf_status.py`)**: Validates CV JSON structure (`clean_cv`, `validate_structure`), enforces PDF download rules (`compute_status`), and orchestrates extraction, portrait, translation, and PDF generation.
- **Extraction & OCR (`services/extraction/`)**:
  - Rule-based parser (`rules/`) + PyMuPDF (`pymupdf==2.1`) for native PDF text.
  - `tesseract` CLI via `rules/ocr/tesseract.py` (OpenCV/Pillow preprocessing + TSV → `Line` objects) for scanned PDFs and images. Never use PyMuPDF's OCR layer.
  - LibreOffice headless (`soffice`) via `docx_convert.py` for `.docx` files.
- **Portrait (`services/portrait.py`)**: `opencv-python-headless==4.14.0.94` (**must stay `<5`** because Haar cascade was removed in 5.x) + Pillow (`12.3.0`) + NumPy (`2.5.4`) for `29:38` portrait cropping.
- **PDF Rendering (`services/pdf/`)**: Jinja2 (`3.1.6`) + MarkupSafe (`3.0.3`) + Playwright (`1.64.1`, Chromium) via `render_worker.py`. Layout must match `docs/SKILL.md` pixel-for-pixel.
- **Offline Translation (`services/translation/nmt.py`)**: `ctranslate2==4.9.1` + `sentencepiece==0.2.3` running local EnViT5 (`data/models/envit5`); opt-in AI translation via `ai_assist.call_model` (`TRANSLATE_ENGINE=ai`, local only). Commercial-license models only (never NLLB-200).
- **Infrastructure (`infra/`)**: `settings.py` (config + env vars), `tokens.py` (design token source of truth), `logging_setup.py` (`log_error` + `mask_filename`), `storage.py`.

## 2. Frontend Stack (`frontend/`)
- **React 19.3 + Vite 8.3 + pure JavaScript/JSX**: No TypeScript. Single route `/` in `BrowserRouter` (`main.jsx` + `App.jsx`), session state shared via `Outlet context`.
- **Tailwind CSS v4 (`@tailwindcss/vite`) + `tokens.css`**:
  - `frontend/src/tokens.css` is auto-generated from `backend/infra/tokens.py`.
  - `frontend/src/index.css` maps tokens into `@theme` and imports `frontend/src/styles/` (`base.css`, `panel.css`, `pipeline.css`, `profile.css`) under `layer(components)`.
  - Font: `@fontsource/be-vietnam-pro` (sole font family, self-hosted).
  - Icons: 1.5px stroke SVGs only (no emoji).
- **Client API (`frontend/src/api/client.js`)**: Sole HTTP/SSE client matching `docs/api.md`.

## 3. Anti-Patterns to Avoid
- Calling OpenAI, Google Translate, or any external AI/API service.
- Logging candidate names, CV text, or original filenames (`mask_filename()` is mandatory).
- Swallowing exceptions or using bare `log.exception` instead of `logging_setup.log_error(...)`.
- Scattering `fetch()` in React components or duplicating `compute_status()` in `frontend/`.
- Adding TypeScript, inline `style={{...}}`, hardcoded hex/rgba in CSS, or emoji in UI.
- Upgrading `opencv-python-headless` to `5.x` or using NLLB-200 models in production.
