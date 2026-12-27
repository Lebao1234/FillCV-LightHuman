---
description: Mandatory Spec-Driven Development (SDD) rule — define and verify a clear specification before coding any feature, API, schema, or non-trivial change in FillCV-LightHuman.
---

# Spec-Driven Development (SDD) — Mandatory Pre-Coding Rule

> Transforming ad-hoc coding into a structured, iterative workflow where the specification is the core artifact.

## Core Philosophy

Spec-Driven Development (SDD) prioritizes precise, structured specifications over immediate coding. Its value lies in eliminating the **"ambiguity tax"** — costly cycles of hallucination, privacy drift, and rework caused by vague requirements. The specification is the primary source of truth from which code, checks, and documentation are derived, pairing AI execution speed with engineering rigor and human orchestration.

---

## Mandatory Workflow (Before Writing Code)

Before writing implementation code for any feature, endpoint, extraction/PDF/translation rule, UI flow, or non-trivial refactor/fix in `e:\FillCV-LightHuman`, follow these three steps:

### 1. Inspect & Clarify First (No Guessing)
- Read the existing code and authoritative docs across affected boundaries first:
  - `CLAUDE.md`, `docs/api.md`, `docs/design-system.md`, `docs/SKILL.md`
  - `backend/api/routes/`, `backend/core/pipeline.py`, `backend/core/pdf_status.py`, `backend/infra/settings.py`, `backend/infra/tokens.py`
  - `frontend/src/api/client.js`, `frontend/src/App.jsx`, `frontend/src/pages/HomePage.jsx`, `frontend/src/components/`
- Surface ambiguities (API contract, PDF layout/SKILL.md rules, extraction/translation edge cases, UI behavior, accessibility) and ask the user to clarify whenever material intent is uncertain rather than assuming.

### 2. Define the Specification Before Coding
State a clear, machine-readable/structured **Spec** (as an implementation plan artifact for multi-file/complex work, or a concise structured spec block in chat for smaller scoped tasks) covering:

1. **Goal & Atomic Scope**: What changes, which layers/files are touched (`backend/` / `frontend/` / `docs/` / `nginx/`), and what stays untouched.
2. **Contracts & Data Flow**:
   - **API Contract**: Keep `docs/api.md` ↔ `backend/api/routes/` ↔ `frontend/src/api/client.js` synchronized.
   - **PDF & Labels Contract**: Keep `docs/SKILL.md`, `backend/services/pdf/template/template.html` ↔ `render.render_html()`, `pdf_labels.toml` (`[text.vi]`/`[text.en]`) ↔ `t.*`, `{name}` in `footer_intro` ↔ `render_worker.footer_html()`, checklist `{code, item, ok, detail}`, and PII `{field, kind, value}` aligned.
   - **Design Tokens**: Keep `backend/infra/tokens.py` ↔ `frontend/src/tokens.css` ↔ `docs/design-system.md` synchronized (`python -B -m infra.tokens --write`).
3. **Privacy, Security & Resource Guardrails (Non-Negotiable)**:
   - **Zero External AI/API**: Never call OpenAI, Google Translate, or any external API — CV data must never leave the server. Offline translation uses local CTranslate2 (EnViT5, `data/models/envit5`) only. Exception: `services/extraction/ai_assist.py`, the single opt-in gateway for the `hybrid` extractor and `TRANSLATE_ENGINE=ai` (masked text only, off by default, local trial only, never logs prompts/replies) — any other outbound call is still a violation.
   - **PII & Logging**: Never log CV content, candidate names, or original filenames (`mask_filename()` → `pdf#<sha8>`). Every `except` in `backend/` must log via `logging_setup.log_error(log, "MÃ_LỖI", "câu mô tả", ...)` with `exc_info=False` when exception messages may contain PII/paths; never return `str(e)` to users.
   - **Semaphores & Limits**: Preserve `EXTRACT_MAX_CONCURRENT`, `EXTRACT_RATE_LIMIT_PER_MIN`, `RATE_LIMIT_PER_MIN`, `TRANSLATE_MAX_CONCURRENT`, `MAX_UPLOAD_MB` (20 MB synced with `nginx/conf.d/fillcv.conf` `client_max_body_size`), `MAX_CV_PAGES`, `RunStore` bounds (`MAX_RUNS`, `RUN_TTL_MINUTES`, `RUN_STORE_MAX_MB`), and `opencv-python-headless<5`.
   - **Single Process & Thin Routes**: Keep `api/routes/` thin (calling `core/pipeline.py`), `compute_status()` in `core/pdf_status.py` as the sole lock/status authority, and `frontend/src/api/client.js` as the sole frontend API client.
4. **UI & Language Spec**:
   - User-facing UI copy, validation/error messages, and PDF text in **Vietnamese** (or English when translated).
   - Identifiers in English (PEP 8 for Python, `camelCase`/`PascalCase` for JS/JSX); **one-line Vietnamese `#` or `//` comment** directly above every new Python function/class and JS function/component.
   - Pure JavaScript/JSX in `frontend/` (no TypeScript), `@fontsource/be-vietnam-pro` font, Navy (`--navy`) sole accent + Gold (`--gold` / `--gold-text`) decorative, no inline `style={{...}}` in JSX, no hardcoded hex/rgba in CSS, no emoji (1.5px SVG icons), WAI-ARIA accessibility.
5. **Atomic Task Decomposition & Acceptance Criteria**:
   - Ordered checklist of small, verifiable implementation tasks.
   - Explicit verification commands (`ruff check`, `pytest`, `npm run lint`, `npm run test`, `npm run build`, `docker compose up -d --build`) and edge-case checks that prove completion.

### 3. Implement Strictly Against the Spec & Verify
- Execute each atomic task cleanly according to the spec and active `.claude/skills/*` (`clean-code`, `software-architecture`, `frontend-design`, `react-vite-best-practices`, `senior-fullstack`, `web-performance-optimization`, `systematic-debugging`, `code-reviewer`).
- If requirements or technical findings diverge from the spec during implementation, update the spec first instead of silently drifting.
- Verify safely after final edits:
  - Backend: `cd backend && ruff check && python -B -m pytest -q` (or `-m "not slow"` when skipping real Chromium PDF tests)
  - Frontend: `cd frontend && npm run lint && npm run test && npm run build`
  - Docker (from repo root, after completing feature/fix): `docker compose up -d --build`

## Duyệt spec với người dùng (bắt buộc)

- Sửa nhỏ (thêm từ khoá vào `backend/config/extraction_rules.toml`, một điều kiện, một test) thì làm luôn.
- Trước khi **tạo `.py` mới, file rules mới, thư mục mới**, hoặc khi định nhồi thêm nhánh đặc biệt vào một hàm đã nhiều nhánh: dừng lại, gửi spec ngắn bằng tiếng Việt và chờ người dùng duyệt. Spec gồm: vấn đề, vì sao không sửa tại chỗ được, file/hàm đụng tới, đầu vào/đầu ra, test, và code cũ nào được thay.
- Agent con (`.claude/agents/*`) cũng theo luật này: nếu cần thay đổi lớn thì trả spec về cho phiên chính, không tự tạo file mới.
