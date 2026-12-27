# Bug Patterns Reference (FillCV-LightHuman Stack)

Concrete failure patterns to inspect across `backend/` (Python 3.13, Starlette, Pydantic, Playwright/Chromium, PyMuPDF, OpenCV `<5`, Tesseract, LibreOffice, CTranslate2) and `frontend/` (React 19, Vite 8, pure JavaScript/JSX, Tailwind CSS v4, Vitest).

## 1. Privacy, External Calls & Error Logging
- **External AI/API call**: Introducing OpenAI, Google Translate (`deep-translator`), Google Fonts, or any outbound network call — CV data must never leave the server. Exception: `services/extraction/ai_assist.py`, the single opt-in gateway for the `hybrid` extractor and `TRANSLATE_ENGINE=ai` (masked text only, off by default, local trial only, never logs prompts/replies) — any other outbound call is still a violation.
- **PII leakage in logs or responses**: Logging candidate names, CV text, or original filenames instead of `mask_filename()` (`pdf#<sha8>`), or returning `str(e)` to the client instead of `server_error()` in `api/routes/common.py` (`error_code` + `error_id`).
- **Missing or unsafe `log_error`**: Swallowing exceptions (`except Exception: pass`) or using bare `log.exception` instead of `logging_setup.log_error(log, "MÃ_LỖI", "câu mô tả", ...)`, or forgetting `exc_info=False` on exceptions that may embed CV text or file paths (`ValidationError`, `OSError`).

## 2. API, PDF & Token Contract Drift
- **API drift**: Changing an endpoint, query/body field, or JSON error shape in `backend/api/routes/` without updating `docs/api.md`, `frontend/src/api/client.js`, and `backend/tests/test_api_contract.py`.
- **PDF template & label drift**: Updating `backend/services/pdf/template/template.html` without matching kwargs in `render.render_html()`, missing `{name}` in `footer_intro` ↔ `render_worker.footer_html()`, or mismatching `[text.vi]`/`[text.en]` keys in `pdf_labels.toml` ↔ `t.*`.
- **Design token drift**: Editing `frontend/src/tokens.css` by hand instead of updating `backend/infra/tokens.py` and running `python -B -m infra.tokens --write`, or breaking WCAG AA contrast (`tokens.TEXT_BG_PAIRS`).

## 3. Extraction, OCR, Portrait & Offline Translation
- **PyMuPDF OCR bug**: Using PyMuPDF's built-in OCR layer instead of `services/extraction/rules/ocr/tesseract.py` (`tesseract`), which drops spaces after Vietnamese diacritics.
- **OpenCV 5.x upgrade**: Bumping `opencv-python-headless` to `>=5` removes the Haar cascade used in `services/portrait.py`.
- **Mixed-language PDF or over-translation**: Translating candidate names, schools, contact info, or tech tool names; failing to check `nmt._machine_ok`; or using non-commercial NLLB-200 models in production.

## 4. Concurrency, Resources & Nginx/Docker
- **Resource exhaustion**: Bypassing `EXTRACT_MAX_CONCURRENT`, `TRANSLATE_MAX_CONCURRENT`, `MAX_CV_PAGES`, `OCR_TIMEOUT`, or `RunStore` bounds (`MAX_RUNS`, `RUN_TTL_MINUTES`, `RUN_STORE_MAX_MB`).
- **Upload / SSE mismatch**: Changing `MAX_UPLOAD_MB` without updating `client_max_body_size` in `nginx/conf.d/fillcv.conf`, or enabling proxy buffering on `/api/cv/extract` (breaks SSE progress).
- **Playwright / temp file leaks**: Failing to close Chromium pages/contexts or clean up temporary DOCX/PDF conversion files.

## 5. React 19, Vite & Styling (`frontend/`)
- **TypeScript or scattered `fetch()`**: Adding `.ts`/`.tsx` syntax in `frontend/` or calling `fetch()` directly in components instead of `frontend/src/api/client.js`.
- **Inline styles or hardcoded colors**: Adding `style={{...}}` in JSX or hex/rgba values in CSS (fails `frontend/src/test/styles.test.js`).
- **Business logic in JSX**: Reimplementing `compute_status()` lock/status rules in React instead of reading backend status.
- **Accessibility & emoji**: Adding emoji instead of 1.5px stroke SVGs, missing `aria-label` on icon buttons, or bypassing `<Field label="…">`.
