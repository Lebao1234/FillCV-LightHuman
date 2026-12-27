# Architecture Patterns (FillCV-LightHuman)

## 1. Request Lifecycle & Deployment Layers

```text
Browser (frontend/src/api/client.js)
  │  HTTP / multipart upload / SSE (/api/cv/extract)
  ▼
Nginx Reverse Proxy (nginx/conf.d/fillcv.conf, port 80)
  ├── client_max_body_size ↔ MAX_UPLOAD_MB (20 MB)
  ├── proxy_buffering off for SSE /api/cv/extract
  ▼
Starlette Single-Process Server (backend/api/server.py, port 8000)
  ├── CORS middleware + SpaStaticFiles (frontend/dist) + lifespan cleanup
  ├── api/routes/ (system.py, cv.py, pdf.py, preview.py, photo.py, common.py)
  │     └── Rate limiters + docs/api.md contract + common.server_error()
  └── core/pipeline.py & core/pdf_status.py
        ├── services/extraction/ (rules + tesseract OCR + LibreOffice DOCX)
        ├── services/portrait.py (OpenCV Haar cascade <5, 29:38 crop)
        ├── services/translation/nmt.py (EnViT5 T5Engine offline; opt-in AiEngine)
        ├── services/pdf/ (Jinja2 + Playwright Chromium + header/footer mask)
        └── services/privacy/checks.py (PII scan + SKILL.md checklist)
```

## 2. CV Extraction, OCR & DOCX Flow
- **PDF / Image**: Native PDF text via PyMuPDF (`rules/reading/pdf_text.py`); scanned PDFs or PNG/JPG images go through `services/extraction/rules/ocr/tesseract.py` (`tesseract` TSV + OpenCV/Pillow preprocessing → `Line` objects → `layout_page` / `finalize_lines`). Never use PyMuPDF's built-in OCR layer (drops spaces after Vietnamese diacritics).
- **DOCX**: Converted to PDF via `docx_convert.py` (LibreOffice headless `soffice`) so it shares the exact extraction, original CV preview, and contact-masking pipeline.
- **Concurrency**: Protected by `EXTRACT_MAX_CONCURRENT`, `EXTRACT_QUEUE_TIMEOUT`, `EXTRACT_RATE_LIMIT_PER_MIN`, `OCR_TIMEOUT`, and `MAX_CV_PAGES`.

## 3. Offline Translation Flow (`services/translation/nmt.py`)
- **Engines**: `T5Engine` (EnViT5, `TRANSLATE_T5_MODEL_DIR`, both directions, offline) by default; `AiEngine` when `TRANSLATE_ENGINE=ai` (local trial only) sends masked segments through `ai_assist.call_model` and falls back to EnViT5 on `AIError`. Opus-MT was removed.
- **Selective Translation**:
  - `kind="text"` segments go to CTranslate2; skill tags, metrics, info lines, gender, and section headings check the terminology glossary first, falling back to `nmt._machine_ok` only if still in source language.
  - Dates only swap `"Nay" ↔ "Present"`. Company names use `translate_company()` (`"Công ty Cổ phần X" ↔ "X Joint Stock Company"`), keeping proper name `X` untouched.
  - Candidate names, schools, contact info, and technical tool names are never translated.
  - Failed checks keep original text and record in `model_notes` (draft warning; never mix two languages silently in PDF).

## 4. Privacy, Error Logging & In-Memory State
- **RunStore (`api/state.py`)**: Stores `RunData` (original pages, PDF bytes, photo bytes) in memory with `MAX_RUNS`, `RUN_TTL_MINUTES`, and `RUN_STORE_MAX_MB` eviction.
- **Error Handling**: Every `except` in `backend/` calls `logging_setup.log_error(log, "MÃ_LỖI", "câu mô tả", ...)` writing `[MÃ_LỖI#error_id]` to `data/logs/app.log` and JSON to `data/logs/app_errors.jsonl`. API returns `{ error_code, error_id, ... }` in Vietnamese without `str(e)` or PII.
