---
name: software-architecture
description: Guide for quality-focused software architecture and Clean Architecture/DDD design in FillCV-LightHuman. Use when designing new modules, refactoring large extraction/PDF/UI files, isolating domain logic, or auditing separation of concerns.
---

# Software Architecture Development Skill

This skill provides guidance for quality-focused software development and architecture in `e:\FillCV-LightHuman`. It is based on Clean Architecture, Domain-Driven Design (DDD), and pragmatic modular design.

## Code Style Rules

### General Principles

- **Early return pattern**: Always use guard clauses / early returns over deep nesting for readability.
- Avoid code duplication through focused, reusable functions, classes, and domain modules.
- Decompose long functions/components cleanly; split monolithic files into cohesive, domain-named modules (just as `services/extraction/rules/` is split into `common/`, `reading/`, `language/`, `ocr/`, `structure/`, `content/`, with the import direction locked by `tests/test_rules_layout.py`).
- Add a **1-line Vietnamese `#` or `//` comment** directly above every Python function/class and every JS function/component.

### Best Practices

#### Library-First Approach

- **ALWAYS reuse existing project dependencies before writing custom code**:
  - Backend (`backend/requirements.txt`): `starlette`, `uvicorn`, `pydantic`, `jinja2`, `markupsafe`, `playwright`, `pillow`, `pymupdf`, `opencv-python-headless<5`, `numpy`, `ctranslate2`, `sentencepiece`, `tzdata`.
  - Frontend (`frontend/package.json`): `react`, `react-router-dom`, `tailwindcss`, `@fontsource/be-vietnam-pro`, `qrcode`.
- **When custom domain code IS justified:**
  - Rule-based CV extraction (`services/extraction/rules/`), portrait 29:38 cropping (`services/portrait.py`), PDF contact masking & Light Human branding (`services/pdf/`), offline translation rules (`services/translation/nmt.py`), PII & SKILL.md checklist (`services/privacy/checks.py`), and `compute_status()` (`core/pdf_status.py`).

#### Architecture and Design

- **Clean Architecture & DDD Principles:**
  - Follow FillCV-LightHuman's ubiquitous language (Hồ sơ ứng viên / Candidate Profile, Trích xuất / Extraction, Bản PDF / Rendered PDF, CV gốc / Original CV, Dịch nháp / Draft Translation, Danh sách kiểm tra / Checklist, PII).
  - Keep boundaries explicit: `api/routes/` (thin HTTP) → `core/pipeline.py` (orchestration) → `services/` (domain engines) → `infra/` (settings, tokens, logging, storage).
  - Keep `frontend/` presentation and state strictly separated from backend business rules: `frontend/src/api/client.js` handles HTTP/SSE, `App.jsx` holds session state, `HomePage.jsx` & `components/` render UI and forward user edits.
- **Naming Conventions:**
  - **AVOID** generic dumping-ground files: `utils.py`, `misc.py`, `helpers.js`, `shared.js`.
  - **USE** domain-specific names: `pdf_status.py`, `portrait.py`, `header_footer.py`, `docx_convert.py`, `OriginalCvPreview.jsx`, `TranslatePanel.jsx`.
- **Single Sources of Truth:**
  - API Contract: `docs/api.md` ↔ `backend/api/routes/` ↔ `frontend/src/api/client.js`
  - Design Tokens: `backend/infra/tokens.py` ↔ `frontend/src/tokens.css` ↔ `docs/design-system.md`
  - PDF Standard: `docs/SKILL.md` ↔ `backend/services/pdf/template/template.html` ↔ `pdf_labels.toml`
  - Upload Limits: `MAX_UPLOAD_MB` (`infra/settings.py`) ↔ `client_max_body_size` (`nginx/conf.d/fillcv.conf`)

#### Anti-Patterns to Avoid

- **NIH / Over-Engineering**: Don't introduce ORMs, Redis, TypeScript, TanStack Query, or external AI/translation APIs into this single-process architecture.
- **Boundary Violations**:
  - Putting business logic in `backend/api/routes/` instead of `core/` or `services/`.
  - Duplicating `compute_status()` lock/status rules in `frontend/src/`.
  - Scattering `fetch()` calls in React components instead of using `frontend/src/api/client.js`.
  - Swallowing exceptions or using bare `log.exception` instead of `logging_setup.log_error(...)`.

## Project Guardrails & Verification (FillCV-LightHuman)

- **Zero External AI/API & Strict Privacy**: Never send CV data off-server; never log CV content, names, or raw filenames (`mask_filename()`).
- **Safe Verification**:
  - `cd backend && ruff check && python -B -m pytest -q`
  - `cd frontend && npm run lint && npm run test && npm run build`
  - `docker compose up -d --build` (from repo root after completing changes)
