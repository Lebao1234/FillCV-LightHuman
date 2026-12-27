---
name: clean-code
description: Pragmatic coding standards for FillCV-LightHuman (Python 3.13 + Starlette + Pydantic + Playwright + React 19 + Vite 8 + JavaScript/JSX + Tailwind CSS v4) — concise, direct, clean layering, no over-engineering, and strict privacy/logging/resource guardrails.
metadata:
  version: "3.0"
  priority: CRITICAL
---

# Clean Code - Pragmatic AI Coding Standards

> **CRITICAL SKILL** - Be **concise, direct, and solution-focused**.

---

## Core Principles

| Principle | Rule |
|-----------|------|
| **SRP** | Single Responsibility - each function/class does ONE thing |
| **DRY** | Don't Repeat Yourself - extract duplicates, reuse |
| **KISS** | Keep It Simple - simplest solution that works |
| **YAGNI** | You Aren't Gonna Need It - don't build unused features |
| **Boy Scout** | Leave code cleaner than you found it |

---

## Naming Rules

| Element | Convention |
|---------|------------|
| **Python (PEP 8)** | `snake_case` functions/variables/files, `PascalCase` classes, `SCREAMING_SNAKE` constants |
| **JS/JSX** | `camelCase` functions/variables, `PascalCase` components, `SCREAMING_SNAKE` constants |
| **Variables** | Reveal intent: `candidate_count` / `pageCount` not `n` |
| **Functions** | Verb + noun: `extract_cv_text()` / `buildPdfPayload()` |
| **Booleans** | Question form: `is_valid`, `has_photo`, `canDownload` |

> **Rule:** Identifiers are in English; UI copy, PDF text, and comments are in **Vietnamese**.

---

## Function Rules

| Rule | Description |
|------|-------------|
| **Small** | Keep functions focused and concise (ideally 5-25 lines) |
| **One Thing** | Does one thing, does it well |
| **One Level** | One level of abstraction per function |
| **Few Args** | Prefer 0-3 arguments; group cohesive options into a dataclass/Pydantic model |
| **No Side Effects** | Don't mutate inputs unexpectedly |

---

## Code Structure

| Pattern | Apply |
|---------|-------|
| **Guard Clauses** | Early returns for edge cases |
| **Flat > Nested** | Avoid deep nesting (max 2-3 levels) |
| **Composition** | Small functions composed together |
| **Colocation** | Keep related code close |

---

## AI Coding Style

| Situation | Action |
|-----------|--------|
| User asks for feature | Write it directly |
| User reports bug | Fix it, don't explain |
| No clear requirement | Ask, don't assume |

---

## Anti-Patterns (DON'T)

| ❌ Pattern | ✅ Fix |
|-----------|-------|
| Missing `#` / `//` header comment | Put a 1-line Vietnamese `#` or `//` comment above every Python function/class and JS function/component |
| Obvious *what* comments inside body | Keep only meaningful *why* comments in Vietnamese |
| Helper for one-liner | Inline the code |
| `utils.py` / `misc.js` dumping ground | Put in domain-named module (`portrait.py`, `pdf_status.py`) |
| TypeScript syntax in `frontend/` | `frontend/` is pure JavaScript/JSX — never add `.ts`/`.tsx` or type annotations |
| Inline `style={{...}}` or hex in CSS | Use Tailwind v4 utilities + tokens from `infra/tokens.py` (`frontend/src/tokens.css`) |
| Deep nesting | Guard clauses |
| Magic numbers | Named constants or `infra/settings.py` / `config/*.toml` |

---

## 🔴 Project Guardrails (FillCV-LightHuman — Privacy, Logging & Architecture)

> Never sacrifice privacy, error traceability, or resource limits in the name of brevity:

- **Language & Comments (`CLAUDE.md`)**:
  - Identifiers in English; UI labels, validation/error messages, PDF text, and comments in **Vietnamese**.
  - **Every** Python function/class and **every** JS function/component must have a 1-line Vietnamese `#` or `//` comment directly above it.
  - Never delete existing domain *why* comments (e.g., `opencv-python-headless<5`, `mask_filename`, OCR rules, `nmt._machine_ok`).
- **Zero External AI/API**: Never call OpenAI, Google Translate, or any external network service. All CV extraction, OCR (`tesseract`), DOCX conversion (`soffice`), and translation (`ctranslate2` EnViT5) run locally on the server. Exception: `services/extraction/ai_assist.py`, the single opt-in gateway for the `hybrid` extractor and `TRANSLATE_ENGINE=ai` (masked text only, off by default, local trial only, never logs prompts/replies).
- **Privacy & Structured Error Logging (`backend/`)**:
  - Never log CV content, candidate names, or original filenames; always use `mask_filename()` (`pdf#<sha8>`).
  - Every `except` block in `backend/` must log via `logging_setup.log_error(log, "MÃ_LỖI", "câu mô tả", ...)` — never swallow exceptions silently or use bare `log.exception`. Set `exc_info=False` when the exception may contain CV text or file paths. Never return `str(e)` to users.
- **Layered Separation & Single Sources of Truth**:
  - `backend/api/routes/` stays thin and delegates to `core/pipeline.py` (never embed business logic in routes).
  - `core/pdf_status.py` (`compute_status()`) is the sole authority for PDF download lock/status; `frontend/` only renders it.
  - `frontend/src/api/client.js` is the sole client API module; never scatter `fetch()` in components.
  - Sync `docs/api.md` ↔ `backend/api/routes/` ↔ `frontend/src/api/client.js` and `backend/infra/tokens.py` ↔ `frontend/src/tokens.css`.
- **Clean Python Execution**: Always run Python with `-B` (`PYTHONDONTWRITEBYTECODE=1`) so `__pycache__` is not created inside `backend/`.

---

## 🔴 Before Editing ANY File (THINK FIRST!)

**Before changing a file, ask yourself:**

| Question | Why |
|----------|-----|
| **What imports/calls this?** | Dependent callers or routes might break |
| **What contract does this touch?** | `docs/api.md`, `docs/SKILL.md`, `tokens.py`, `pdf_labels.toml`, `nginx` limits |
| **Does this touch PII or logs?** | Must use `mask_filename()` and `log_error()` |
| **Is `frontend/` CSS/JSX affected?** | `styles.test.js` forbids inline `style={{}}` and hardcoded colors |

**Quick Check (example in FillCV-LightHuman):**
```text
File to edit: backend/infra/tokens.py
└── Who depends on this? → frontend/src/tokens.css, docs/design-system.md, PDF template css_vars("pdf")
└── Action → Run `python -B -m infra.tokens --write` and update docs/design-system.md table
```

> 🔴 **Rule:** Edit the file + all dependent files in the SAME task.

---

## 🔴 Self-Check Before Completing (MANDATORY)

| Check | Question |
|-------|----------|
| ✅ **Goal met?** | Did I do exactly what user asked? |
| ✅ **Contracts synced?** | `docs/api.md`, `tokens.py` → `tokens.css`, `pdf_labels.toml`, `nginx` aligned? |
| ✅ **Privacy & Logging intact?** | No PII in logs/responses; `log_error()` used in every `except`? |
| ✅ **No errors?** | `ruff check`, `pytest`, `npm run lint`, `npm run test`, `npm run build` pass? |
| ✅ **Docker updated?** | `docker compose up -d --build` run from repo root after feature/fix? |

---

## Project Verification Commands (FillCV-LightHuman)

| Scope | Check | Command |
|-------|-------|---------|
| **Backend Lint** | Ruff lint check (uses `../.ruff_cache`) | `cd backend && ruff check` |
| **Backend Tests** | Full pytest suite | `cd backend && python -B -m pytest -q` |
| **Backend Fast** | Skip slow Chromium PDF tests | `cd backend && python -B -m pytest -q -m "not slow"` |
| **Tokens** | Regenerate `frontend/src/tokens.css` | `cd backend && python -B -m infra.tokens --write` |
| **Frontend** | ESLint + Vitest + Vite build | `cd frontend && npm run lint && npm run test && npm run build` |
| **Docker** | Rebuild and restart containers | `docker compose up -d --build` (from repo root) |

---

### 🔴 Verification Output Handling (READ → SUMMARIZE → FIX)

1. **Run the relevant command(s)** and capture ALL output (`ruff`, `pytest`, `eslint`, `vitest`, `vite build`).
2. **Parse the output** — identify exact `File:Line` errors, warnings, and passing checks.
3. **Fix failures** within scope and **re-run the failing check** until clean before claiming completion.

> 🔴 **VIOLATION:** Running a check and ignoring failures or claiming pass without re-running after the final edit = FAILED task.
