# Root Cause Tracing

## Overview

Bugs often manifest deep in the call stack (e.g., Playwright PDF layout mismatch, missing portrait crop, mixed-language translated PDF, `500` with `error_id` in `app_errors.jsonl`). Fixing only where the error surfaces treats a symptom.

**Core principle:** Trace backward through the call chain until you find the original trigger, then fix at the source.

## The Tracing Process

1. **Observe the Symptom:** Capture full error message, stack trace, HTTP status, `[MÃ_LỖI#error_id]` from `data/logs/app.log` / `data/logs/app_errors.jsonl`, and `pytest`/`vitest` output.
2. **Find Immediate Cause:** Locate the exact line and inputs reaching it.
3. **Ask: What Called This?** Walk upstream through `services/` → `core/pipeline.py` → `api/routes/` → `frontend/src/api/client.js` / `App.jsx`.
4. **Keep Tracing Up:** Check where the malformed CV field, OCR line, missing label key, or proxy header originated.
5. **Fix at Original Source:** Fix the upstream producer and add layered guards (`references/defense-in-depth.md`).

## FillCV-LightHuman-Specific Trace Checkpoints

- **SSE `/api/cv/extract` stalls or fails:** Trace `frontend/src/api/client.js` → `nginx/conf.d/fillcv.conf` (`proxy_buffering off`, `client_max_body_size`) → `api/routes/cv.py` → `core/pipeline.read_cv()` → `services/extraction/` (`rules/ocr/tesseract.py`, `docx_convert.py`).
- **PDF build/layout mismatch:** Trace `core/pipeline.make_pdf()` → `services/pdf/render.py` → `template.html` / `pdf_labels.toml` → `render_worker.py` (Chromium) → `services/privacy/checks.py` (`SKILL.md` checklist).
- **Translation leaves source text or mixes languages:** Trace `services/translation/nmt.py` (`collect_slots`, glossary lookup, `nmt._machine_ok`, `translate_company`) and `data/models/`.
- **UI styling or token test failure:** Trace `backend/infra/tokens.py` → `frontend/src/tokens.css` → `frontend/src/index.css` → `frontend/src/test/styles.test.js`.

## Temporary Instrumentation

Log non-PII diagnostic context before the failing operation (never log CV text, candidate names, or raw filenames):

```python
# Ghi log chẩn đoán tạm thời (tuyệt đối không ghi nội dung CV hoặc họ tên)
log.debug("DEBUG trace: run_id=%s stage=%s", run_id, stage)
```

Remove all temporary debug instrumentation before finalizing Phase 4.
