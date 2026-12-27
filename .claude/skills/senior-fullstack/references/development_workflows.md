# Development Workflows (FillCV-LightHuman)

## 1. Local Environment Setup
1. **Backend (`backend/`)**:
   ```powershell
   cd backend
   python -m pip install -r requirements-dev.txt
   python -m playwright install chromium
   python -B -m api.server   # http://127.0.0.1:8000
   ```
   Configuration defaults live in `backend/infra/settings.py` and `backend/config/company.toml`, overridden via environment variables (no `.env` / `python-dotenv` loader).
2. **Frontend (`frontend/`)**:
   ```powershell
   cd frontend
   npm install
   npm run dev   # http://localhost:5173 (proxies /api and /health to :8000)
   ```

## 2. Feature Implementation Checklist

### Backend Feature (`backend/`)
1. **API Contract**: Update `docs/api.md` first if adding/changing endpoints or payloads.
2. **Core / Services**: Implement domain logic in `core/` or `services/`, keeping `api/routes/` thin.
3. **Logging & Privacy**: Wrap `except` blocks with `logging_setup.log_error(log, "MÃ_LỖI", ...)` (`exc_info=False` if PII/paths possible); mask filenames with `mask_filename()`.
4. **Tokens / Labels**: If changing UI/PDF tokens, edit `backend/infra/tokens.py` and run `python -B -m infra.tokens --write`. If changing PDF text, sync `[text.vi]`/`[text.en]` in `pdf_labels.toml` with `template.html`.
5. **Tests**: Add/update tests in `backend/tests/` with synthetic data built inline (e.g. PyMuPDF PDFs as in `tests/test_cv_formats_regression.py`; never real candidate data).

### Frontend Feature (`frontend/`)
1. **API Client**: Add/update functions in `frontend/src/api/client.js` matching `docs/api.md`.
2. **Components & Styling**: Build pure JS/JSX components with 1-line Vietnamese `//` header comments, `<Field label="…">`, `aria-label`, Tailwind v4 utilities + `tokens.css` variables (no `style={{...}}`, no hardcoded colors, no emoji).
3. **Tests**: Add/update Vitest + Testing Library specs in `frontend/src/test/`.

## 3. Verification & Docker Rebuild Commands
```powershell
# 1. Backend lint & tests (from backend/)
cd backend
ruff check
python -B -m pytest -q                   # full suite
python -B -m pytest -q -m "not slow"     # fast suite (skips Chromium PDF tests)

# 2. Frontend lint, unit tests & production build (from frontend/)
cd ..\frontend
npm run lint
npm run test                             # run from PowerShell (not Git Bash)
npm run build

# 3. Rebuild & run Docker containers (from repo root — mandatory after completing work)
cd ..
docker compose up -d --build
```

## 4. Troubleshooting Quick Reference
- **`UnicodeEncodeError` on Windows console**: Set `PYTHONIOENCODING=utf-8`.
- **Script import errors outside `backend/`**: Run from `backend/` with `PYTHONPATH=.` and `-B`.
- **`__pycache__` appearing in `backend/`**: Always pass `-B` (`python -B -m ...`); `backend/conftest.py` sets `dont_write_bytecode` for pytest.
- **Vitest fails with `reading 'config'`**: Run `npm run test` from PowerShell instead of Git Bash.
- **PDF portrait crop fails**: Verify `opencv-python-headless` is `<5` (5.x removed Haar cascade).
- **SSE `/api/cv/extract` buffers in Docker**: Check `proxy_buffering off` in `nginx/conf.d/fillcv.conf`.
