# Defense-in-Depth Validation

## Overview

When fixing a bug caused by invalid CV input, OCR/PDF failure, or PII leakage, adding a check in only one place can be bypassed by another route, caller, or edited profile state.

**Core principle:** Validate at every layer data passes through so the bug becomes structurally impossible.

## The Four Layers in FillCV-LightHuman

### Layer 1: Boundary / Upload & API Validation
- **Frontend (`frontend/src/api/client.js`):** Enforce file size/type bounds and send requests strictly through `client.js` matching `docs/api.md`.
- **Nginx & Starlette (`nginx/conf.d/fillcv.conf`, `backend/api/routes/`):** Enforce `client_max_body_size` ↔ `MAX_UPLOAD_MB`, `MAX_CV_PAGES`, rate limiters (`RATE_LIMIT_PER_MIN`, `EXTRACT_RATE_LIMIT_PER_MIN`), and semaphore timeouts.

### Layer 2: Core Pipeline & Schema Validation
- Validate and normalize CV payloads via `core/pipeline.py` (`clean_cv`, `validate_structure`) and Pydantic schemas.
- Enforce PDF download lock/status rules solely in `core/pdf_status.py` (`compute_status()`).

### Layer 3: Domain Services & Environment Guards
- Keep `opencv-python-headless<5` pinned for Haar cascade portrait detection (`services/portrait.py`).
- Enforce `nmt._machine_ok` and terminology glossary checks in `services/translation/nmt.py` so PDFs never silently mix two languages.
- Run `services/privacy/checks.py` for PII detection and `docs/SKILL.md` checklist verification.

### Layer 4: Privacy & Structured Error Forensics
- Mask filenames with `mask_filename()` (`pdf#<sha8>`) and never log CV content or candidate names.
- Log every `except` via `logging_setup.log_error(log, "MÃ_LỖI", "câu mô tả", ...)` (`exc_info=False` when PII/paths possible) and return `{ error_code, error_id }` without `str(e)`.
