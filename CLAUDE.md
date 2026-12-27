# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

Internal web app for Light Human (a recruitment company). Staff upload a candidate CV (PDF, image, or DOCX); a rule-based extractor on the server builds a JSON profile; staff review and edit it; the app exports a branded "Candidate Profile" PDF with the candidate's contact details removed. A second mode keeps the original CV and only adds the Light Human header/footer while redacting contacts.

Backend: thin hand-written Starlette API (Python 3.13). Frontend: React 19 + Vite + Tailwind CSS v4 in plain JavaScript/JSX (no TypeScript).

**No external AI or network APIs — with one opt-in exception.** CV reading is rule-based (`services/extraction/rules/`). The only allowed outbound call is the experimental `hybrid` extractor (`services/extraction/ai_assist.py`, off by default, local trial only, not on the VPS): it runs the rules extractor, then an AI review step sends the masked source text plus the rules result (name/contacts/ID/birth year masked; no name found → no call) to an OpenAI-compatible API (Cloudflare Workers AI or OpenRouter, `AI_*` settings); the AI answers `{"ok": true}`, small `set`/`join`/`move` patches (each checked against the source and applied one by one, `apply_patches`; a `set` that swaps in a different word or takes another job's company/role/period is dropped; `move` may also empty an unlabelled job meta line; the rules' own warnings go into the prompt as "CHỖ BỘ ĐỌC NGHI SAI", masked) and/or `rebuild` entries that rearrange one existing section by line references, including skill `cards` (`services/extraction/ai_rewrite.py`: AI can reference source lines (including non-contiguous increasing refs), write text copied from source lines (with light accent/1-word differences snapped back to the exact source substring), or move lines between sections/unused header lines via `take`/`remove` (validated atomically per connected section group); forgotten lines are reattached in original order with a review warning, only symbol-only lines may be dropped, else that section group keeps the rules result); the prompt groups source lines by the rules' sections (`ai_source["sections"]`, set in `RulesExtractor._assemble`); any failure keeps the rules result; prompts and AI replies are never logged (`docs/data-privacy-policy.md` §3a). The same gateway (`ai_assist.call_model`, which takes a system prompt) also serves the opt-in AI translation (`TRANSLATE_ENGINE=ai`, default `mt`, local trial only, not on the VPS): `nmt.AiEngine` sends only the segments that need MT as a JSON `{"n": text}` batch, with the candidate's full name and contacts replaced by `[[n]]` placeholders that are restored afterwards (a lost placeholder keeps the source). Otherwise Vietnamese ↔ English translation is offline machine translation on the server (`services/translation/nmt.py`, CTranslate2 + EnViT5 `data/models/envit5`, one model for both directions, `T5Engine`), which is also the fallback when the AI call fails; Opus-MT was removed. Models live in `data/models/` and are never committed. NLLB-200 is not used (CC-BY-NC 4.0 forbids commercial use); any new model must have a commercial-friendly license.

Users communicate in Vietnamese. Identifiers are English (PEP 8: functions, variables, classes, dict keys, keys in `config/*.toml`, filenames); UI strings, PDF text, comments and docstrings are Vietnamese. Every Python function/class and every JS function/component has a one-line Vietnamese comment (`#` or `//`) directly above it — keep this for new code.

Key docs: `docs/SKILL.md` (PDF standard: layout, what to omit, filename `LH - CV <Position> - <FullName> - <ddmmyyyy>.pdf`, checklist), `docs/api.md` (API contract, single source of truth), `docs/design-system.md` (tokens), `docs/dich-may-offline.md` (offline MT), `docs/prompts/system_prompt.txt` (archived OpenAI prompt, still the detailed spec the rule-based extractor follows), `docs/deploy_vps.md` and `docs/deployment-cloudflare-tunnel.md` (deployment), `docs/data-privacy-policy.md`.

## Working Principles

1. **Think before coding**: state assumptions; if a request is ambiguous, lay out the trade-offs and ask instead of choosing silently. Propose a simpler approach when one exists.
2. **Simplicity first**: minimal code that solves the problem; no extra features, config or abstractions for one-off use; don't pile unrelated responsibilities into one long file.
3. **Surgical changes**: touch only what the request needs, keep surrounding style; remove imports/variables/functions your own change made redundant.
4. **Goal-driven execution**: turn the task into checks (`ruff check`, `pytest`, `npm run test`, `docker compose up -d --build`) and run them before and after the change.

Claude Code setup in `.claude/`: `rules/spec-driven-development.md` (spec first; a new `.py`/rules file/folder needs the user's approval), project skills in `skills/` (`code-reviewer`, `systematic-debugging`, `clean-code`, `software-architecture`, `senior-fullstack`, `react-vite-best-practices`, `frontend-design`, `web-performance-optimization`, `cv-qa`), and agents in `agents/`: `code-reviewer` (review a diff, read-only), `debugger` (root cause + fix + checks), `log-checker` (summarize `data/logs` by `error_code`, read-only), `cv-inspector` / `cv-fixer` (CV QA loop).

## Commands

All Python commands run from `backend/` (it is the working directory for the backend and its CI jobs). Always run Python with `-B` so no `__pycache__` lands in the source tree; `backend/conftest.py` also sets this and points pytest's cache to the repo-root `.pytest_cache`. On Windows set `PYTHONIOENCODING=utf-8` if Vietnamese output raises `UnicodeEncodeError`; ad-hoc scripts outside `backend/` need `PYTHONPATH=.` (run from `backend/`).

```powershell
# Backend (from backend/)
python -m pip install -r requirements-dev.txt
python -m playwright install chromium               # required: PDFs are rendered by Chromium
python -B -m api.server                             # API at http://127.0.0.1:8000 (health: GET /health)

python -B -m pytest -q                              # all backend tests (includes real-Chromium tests)
python -B -m pytest -q -m "not slow"                # skip tests marked `slow` (real Chromium)
python -B -m pytest -q tests/test_cv_formats_regression.py -k label_column   # one file / one test
ruff check                                          # config: backend/ruff.toml (py313, line 120)
python -B -m infra.tokens --write                   # regenerate frontend/src/tokens.css from infra/tokens.py

# Measure extractor quality on a CV while printing ONLY numbers (safe for real CVs kept outside the repo)
python -B -m services.extraction.rules.measure "D:\cv\some_cv.pdf"
python -B -m services.extraction.rules.measure "fake_cv.pdf" --expect "expected.json"

# Frontend (from frontend/) — run Vitest from PowerShell; in Git Bash it fails with "reading 'config'"
npm install
npm run dev                                         # Vite at http://localhost:5173, proxies /api to :8000
npm run lint
npm run test
npx vitest run src/test/routes.test.jsx             # single test file
npm run build                                       # -> frontend/dist

# Docker (from repo root) — rebuild after finishing a change
docker compose up -d --build                        # nginx on 127.0.0.1:80 -> app :8000 (Docker network only)
```

CI (`.github/workflows/ci-cd-system.yml`) runs on PRs and pushes to `main`: repo hygiene (no `.env`, `data/`, keys or stray PDFs committed), `ruff check` with ruff pinned to `0.17.4` (`ruff format --check` runs but is non-blocking), fast tests as `pytest -m "not slow" -W error::ResourceWarning` (a leaked file/socket fails CI), slow Chromium tests, frontend lint/test/build, dependency audit, Docker build + smoke test. On a push to `main` (when `vars.DEPLOY_ENABLED == 'true'`) it deploys to the VPS: SSH in, `git reset --hard origin/main` in `/opt/fillcv-lighthuman`, `docker compose up -d --build`, poll `/health`, roll back on failure.

## Architecture

Request flow: browser → `frontend/` SPA → `frontend/src/api/client.js` → Starlette routes → `core/pipeline.py` → `services/*`. In production: Cloudflare Access → Cloudflare Tunnel (`cloudflared` systemd service on the VPS) → nginx container → app container.

- **`api/server.py`** declares every route (the endpoint map mirrors `docs/api.md` sections 1–6) and serves the built SPA from `frontend/dist` with an index.html fallback. **`api/routes/`** holds the handlers grouped by area (`cv.py`, `pdf.py`, `preview.py`, `photo.py`, `system.py`, shared helpers in `common.py`). Handlers contain no business logic; error messages are pre-written Vietnamese strings. **`api/state.py`** is `RunStore`, the in-memory per-session store (original file/page images, built PDF bytes, portrait bytes) keyed by `run_id`, with TTL and size caps.
- **Single process**: uvicorn runs with `workers=1` on purpose. `RunStore`, the preview cache and the concurrency limits (`threading.BoundedSemaphore` for extraction and rendering in `core/pipeline.py`, translation in `nmt.py`) live in process memory, so a second worker or a second host would break sessions — a PDF built on one would be "not found" on the other. Chromium does run out of process: `services/pdf/render.py` launches `python -m services.pdf.render_worker` as a subprocess per batch.
- **`core/pipeline.py`** is the business flow: `read_cv()` (validate file → extract → validate schema → portrait), `clean_cv()` + `validate_structure()` (normalize the user-edited profile; `/api/pdf/build` always builds from this), `make_pdf()` (render + checklist; font size is auto-picked to fit pages), `save_copy()` (writes PDF + `.json` to `data/output` on download), `content_fingerprint()` (detects a PDF that is stale against the edited content), `stage_labels()`.
- **`core/pdf_status.py`** `compute_status()` decides whether "Download PDF" is enabled and what status text to show. The frontend only renders that result; never re-implement it client-side.
- **Extraction** (`services/extraction/`): `base.py` defines `SourceDoc`/`ExtractionResult`/stages and validates output against `CVData`. `rules/extractor.py` (`RulesExtractor`) runs five reported stages: read text → split sections and find name/title → strip personal data → build content → stats and recruiting flags (`rules/analysis.py`). `rules/` is split by job (namespace packages, no `__init__.py`; only `extractor.py`, `analysis.py`, `measure.py` stay at the root):
  - `common/`: `rulebook.py` (loads the TOML), `dates.py`, `patterns.py` (shared regexes, `label_of`).
  - `reading/`: `lines.py` (`Line`/`Span` model, `strip_bullet`, `split_tabs`, `marked_text`), `pdf_text.py` (PyMuPDF lines with size/bold, column/gutter detection, reading order, `layout_page`/`finalize_lines`), `timeline.py` (left year column → job periods).
  - `language/bilingual.py`: drops the duplicated English half of bilingual CVs (`has_vi`); this is not machine translation (that is `services/translation/nmt.py`).
  - `ocr/`: `tesseract.py` for images and scanned/bad-font PDFs (Tesseract TSV plus OpenCV/Pillow preprocessing, merged into the same `Line` model — deliberately not PyMuPDF's OCR, which drops spaces after accented characters), `line_ocr.py` (VietOCR re-read of weak lines), `color.py` (heading words by ink colour).
  - `structure/`: `sections.py` (headings), `personal.py` (name, title, PII removal).
  - `content/`: `dispatch.py` picks the builder per section type → `experience.py`, `education.py`, `tables.py` (two-column tables/grids), shared `items.py`.
  - Import direction (locked by `tests/test_rules_layout.py`): `common` ← `reading` ← `language` ← `ocr`; `reading` ← `structure` ← `content`; subpackages never import the root modules. Where to fix: job company/role/period → `content/experience.py`; education → `content/education.py`; name/title/leaked contacts → `structure/personal.py`; missed headings → `structure/sections.py`; glued lines, wrong columns or reading order → `reading/pdf_text.py`; image CVs → `ocr/`; dates → `common/dates.py`; years of experience/recruiting flags → `analysis.py`.
  - `docx_convert.py` converts DOCX to PDF with headless LibreOffice. When a CV cannot be read automatically the extractor returns a blank manual-entry profile with a reason (`manual.py`) instead of raising.
- **The extractor is driven by `config/extraction_rules.toml`** (accent-free keyword tables: section headings, PII labels, company/role/degree/school words) via `rules/common/rulebook.py`. The extractor version written into PDF metadata is the rulebook version plus a hash of that file. Prefer adding a spelling to the TOML over adding code; `tests/test_cv_formats_regression.py` asserts the rulebook version (currently `"10"`), so bump test and file together.
- **Profile schema**: `prompts/schema.json` ↔ `services/ai/models.py` (pydantic `CVData`). The `ai/` package name is historical; nothing calls AI.
- **`services/pdf/`**: `render.py` (logo, filename, Jinja2 HTML → PDF), `render_worker.py` (Playwright/Chromium child process), `header_footer.py` (keep-original mode: redact contacts and stamp header/footer), `labels.py`, `pdf_utils.py`, `template/` (`template.html`, `header_footer.html`, `template.css`).
- **`services/portrait.py`**: Haar cascade face detection (OpenCV), 29:38 crop, portrait extraction from PDF/DOCX/image.
- **`services/privacy/checks.py`**: PII detection and the PDF quality checklist (scans both the profile data and the rendered PDF text).
- **`services/translation/nmt.py`**: `_get_engine()` picks `AiEngine` when `TRANSLATE_ENGINE=ai` and an AI key is set, otherwise `T5Engine` (EnViT5, both directions, sentence-by-sentence, `TRANSLATE_T5_MODEL_DIR`). `_run_engine()` masks/unmasks for the AI and falls back to EnViT5 on `AIError` (no EnViT5 → `TranslatorUnavailable`, the CV stays in its source language). The glossary and every check (`check_translation`, brand, `_machine_ok`, schools) apply to AI output exactly as to MT output. Glossary: `config/translation_glossary.toml`. Model conversion/benchmark scripts: `backend/scripts/`.
- **`infra/`**: `settings.py` (every setting + default), `logging_setup.py`, `storage.py`, `tokens.py`, `text_utils.py`.
- **Frontend**: `src/App.jsx` holds all session state (CV, PDF, dirty/saved, translation) and shares it through the `Outlet` context; the only route is `/`. `src/pages/HomePage.jsx`: left column = `ExtractionPanel` (upload and options), then `ProfileForm` once extraction succeeds; right column = tabs from `TABS` in `src/constants.js` ("Bản PDF", "CV gốc"). A successful save rebuilds the PDF and switches to the PDF tab. Profile editors live in `src/components/profile/`; shadcn-style primitives in `src/components/ui/`. Component CSS is in `src/styles/` (loaded in order by `src/index.css` under `@layer components`); `@theme` in `src/index.css` maps the generated `src/tokens.css` into Tailwind.

## Names That Must Stay In Sync

- API contract: `docs/api.md` ↔ routes in `api/server.py` + handlers in `api/routes/` ↔ `frontend/src/api/client.js`.
- Profile schema: `prompts/schema.json` ↔ `services/ai/models.py`.
- Design tokens: `infra/tokens.py` ↔ generated `frontend/src/tokens.css` ↔ `docs/design-system.md`.
- Variables in `template.html` ↔ kwargs of `render.render_html()`.
- `{name}` placeholder in `footer_intro` (`config/company.toml`) ↔ `render_worker.footer_html()`.
- `[text.vi]` / `[text.en]` keys in `config/pdf_labels.toml` ↔ `t.*` in templates and `labels.texts()`.
- Checklist dict `{code, item, ok, detail}` and PII dict `{field, kind, value}`.
- Text formatting marks `**bold**`, `*italic*`, `++underline++`: `BOLD_RE`/`ITALIC_RE`/`UNDERLINE_RE` in `infra/text_utils.py` (PDF `|bold` filter, `strip_marks` before MT) ↔ the same regexes in `frontend/src/components/profile/richText.js` (toolbar in `AutoTextarea`).
- Upload limit: `MAX_UPLOAD_MB` (20) ↔ `client_max_body_size` in `nginx/conf.d/fillcv.conf`.

## Configuration

Settings have defaults in `infra/settings.py` (company data in `config/company.toml`) and are overridden **only through OS environment variables**; the app never reads a `.env` file (the gitignored root `.env` / `.env.example` exist only for Docker Compose variable substitution). In Docker, set variables in `docker-compose.yml` or the VPS-only `docker-compose.override.yml`. `backend/config` and `backend/assets` are mounted read-only into the container, so config edits need only `docker compose restart`. The full variable list with defaults is in README.md ("Biến môi trường").

## Constraints

- **No external AI/API calls** (no OpenAI, no deep-translator/Google Translate) outside `services/extraction/ai_assist.py`; that module is the single, off-by-default gateway for both the `hybrid` extractor and `TRANSLATE_ENGINE=ai` (masked text only, never images/files, never log prompts/replies). Everything else keeps CV data on the server.
- **Translation rules**: `kind="text"` slots from `collect_slots` go to MT. Skill tags, numbers, info lines, gender and section titles go through the glossary first and use MT only if missing and still in the source language (`nmt._machine_ok`), so a PDF never mixes languages. Dates only swap "Nay" ↔ "Present" and, into English, turn Vietnamese month forms into numbers ("Tháng 8 2025"/"T8/2025" → "08/2025", "Đầu tháng 9" → "Early 09/…"; `_vi_dates_to_en`). Company names only translate the entity type via `translate_company()` ("Công ty Cổ phần X" ↔ "X Joint Stock Company"); the one exception is a descriptive name with no legal form and an ALL-CAPS brand ("Hệ thống cho thuê phòng GOHOME"), which goes to MT and is kept only if the brand survives (`_descriptive_company`). The number check accepts digits the English side spelled out ("three", "February", "a year") but never extra or changed numbers. School names (education `detail`, slot kind `school`) are never sent to MT: they change only to the official name in the `[schools]` table of `config/translation_glossary.toml` (`school_lookup_to`), otherwise they stay as written. Never translate full names, contact details or technical tool names. Output is a draft: segments failing checks keep the original and are noted in `model_notes`; translated text is never logged. If translation fails, keep the source language or ask the user — never silently produce a mixed-language PDF.
- **Privacy**: never log CV content, candidate names or original filenames; use `mask_filename()` (`pdf#<sha8>`). Tests use only fake data — e.g. the regression tests build synthetic PDFs inline with PyMuPDF. Never put a real CV in tests, fixtures or commits; keep real CVs outside the repo and inspect them with `measure`.
- **Error logging**: every `except` in `backend/` must call `logging_setup.log_error(log, "ERR_CODE", "message", ...)` — no silent swallowing, no bare `log.exception`. It writes `[ERR_CODE#error_id]` to `app.log` plus a JSON line to `data/logs/app_errors.jsonl`; API errors return `error_code` + `error_id` (`server_error()` in `api/routes/common.py`, `docs/api.md` §1.3). Never return `str(e)` to the user; pass `exc_info=False` when the exception message may contain CV content or paths (pydantic `ValidationError`, `OSError`). Ruff's `BLE001` is disabled because broad catches are intentional at route/worker level.
- **Pixel-perfect output**: generated PDFs must match the `docs/SKILL.md` reference.
- Pin `opencv-python-headless<5` — 5.x drops the Haar cascade used for portrait cropping.
- `data/` (exported PDFs, logs, MT models) is never committed.
