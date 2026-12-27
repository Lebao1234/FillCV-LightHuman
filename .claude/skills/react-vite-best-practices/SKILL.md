---
name: react-vite-best-practices
description: React 19 + Vite 8 + React Router v7 + Tailwind CSS v4 + JavaScript/JSX architecture principles for FillCV-LightHuman (`frontend/`), paired with the Python Starlette backend (`backend/`). Covers component boundaries, single API client (`api/client.js`), SSE streaming, token-driven styling, accessibility, and Vitest verification.
---

# React + Vite Best Practices (FillCV-LightHuman)

> Architectural principles for FillCV-LightHuman's **React 19 + Vite 8 + React Router DOM v7 + Tailwind CSS v4 + pure JavaScript/JSX** frontend (`frontend/`) paired with the **Python Starlette** backend (`backend/`). Do **not** introduce TypeScript (`.ts`/`.tsx`), Next.js (`'use client'`, `next/*`), or unapproved state libraries.

---

## 1. Component Boundaries: Session Container vs Feature Editors vs UI Primitives

### Decision Tree

```text
What does this module need?
│
├── Session-wide state (CV JSON, PDF bytes/URL, dirty/saved flags, translation)
│   └── `frontend/src/App.jsx` (shared via React Router `Outlet context`)
│
├── Interactive page workflow & tab coordination
│   └── `frontend/src/pages/HomePage.jsx` (left: `ExtractionPanel` + `ProfileForm`; right: PDF / Original CV tabs)
│
├── Section editing & domain-specific UI
│   └── `frontend/src/components/profile/` (`GeneralInfoEditor`, `PortraitEditor`, `StatsEditor`, `SectionEditors`, `TranslatePanel`)
│
└── Shared layout, preview, or accessible form primitives
    └── `frontend/src/components/` (`Header`, `Field`, `OriginalCvPreview`, `PdfPanel`, `StatusBar`, `StageScreen`)
```

### By Default

| Layer | Responsibility |
|-------|----------------|
| **`App.jsx`** | Holds session state (CV, PDF, dirty/saved, translation) and exposes it via `Outlet context` |
| **`HomePage.jsx`** | Two-column workspace layout, tab switching (`TABS` from `constants.js`), auto-switching to PDF tab after save |
| **`components/profile/`** | Controlled editors for candidate profile sections, portrait crop/upload, stats, and offline translation |
| **`api/client.js`** | Sole HTTP & SSE client matching `docs/api.md` |

---

## 2. Data Fetching & Single API Client (`frontend/src/api/client.js`)

- **All** backend communication must go through `frontend/src/api/client.js` — never scatter raw `fetch()` calls inside React components.
- **API Contract Sync**: Every endpoint, method, parameter, and response shape must match `docs/api.md` and `backend/api/routes/` (`system.py`, `cv.py`, `pdf.py`, `preview.py`, `photo.py`).
- **SSE Streaming (`/api/cv/extract`)**: Preserve streaming progress handling in `client.js`; nginx (`nginx/conf.d/fillcv.conf`) disables proxy buffering for this endpoint.
- **Error Handling**: Backend returns structured Vietnamese error messages with `error_code` and `error_id` (`docs/api.md` section 1.3). Display clear Vietnamese feedback in UI using `role="alert"`.
- **Business Rules Stay on Backend**: `backend/core/pdf_status.py` (`compute_status()`) owns the rules for locking/unlocking "Tải PDF" and status labels. Frontend only renders the returned status — never reimplement or override those rules in JSX.

---

## 3. Routing & SPA Serving (`frontend/src/main.jsx`, `frontend/src/App.jsx`)

- `BrowserRouter` in `main.jsx` with a single `/` route (`HomePage`); all other paths redirect to `/`.
- In production, the Starlette backend (`backend/api/server.py`) serves `frontend/dist` via `SpaStaticFiles`.
- In development, `frontend/vite.config.js` proxies `/api` and `/health` to `http://127.0.0.1:8000`.

---

## 4. Styling, Design Tokens & Accessibility (`docs/design-system.md`)

- **Single Token Source**: `backend/infra/tokens.py` generates `frontend/src/tokens.css` (`python -B -m infra.tokens --write`). Never hardcode hex/rgba values in CSS or inline `style={{...}}` in JSX (`frontend/src/test/styles.test.js` enforces this).
- **Tailwind CSS v4 (`frontend/src/index.css`)**: Maps tokens to `@theme` utilities (`bg-navy`, `text-muted`, `text-sm`, `rounded-md`). Component CSS files (`frontend/src/styles/base.css`, `panel.css`, `pipeline.css`, `profile.css`) are imported in order under `layer(components)`.
- **Typography & Color Rules**:
  - Only **Be Vietnam Pro** (`@fontsource/be-vietnam-pro`, self-hosted). No Google Fonts, no monospace font.
  - **Navy (`--navy`) is the sole accent color**; Gold (`--gold` / `--gold-text`) is decorative/text.
  - **No emoji** — use 1.5px stroke SVG icons.
- **Accessibility**:
  - Use `<Field label="…">` (`components/Field.jsx`) for `useId`-linked form inputs.
  - Icon-only buttons must have `aria-label`; live status updates use `role="status"`/`aria-live="polite"`; errors use `role="alert"`; tabs follow WAI-ARIA (`role="tablist"`/`tab`/`tabpanel`, arrow keys).

---

## 5. Vietnamese Code & Comment Convention (`CLAUDE.md`)

- Identifiers (`variables`, `functions`, `components`, `files`) use English (`camelCase` / `PascalCase`).
- Every JavaScript function and React component must have a **1-line Vietnamese `//` comment** directly above it.
- All user-facing UI labels, placeholders, empty states, and error messages must be in **Vietnamese**.

---

## 6. Anti-Patterns

| ❌ Don't | ✅ Do |
|----------|-------|
| Add TypeScript (`.ts`/`.tsx`) or `'use client'` | Write pure JavaScript/JSX (`React 19 + Vite 8`) |
| Scatter `fetch()` calls in components | Route all API/SSE calls through `frontend/src/api/client.js` |
| Duplicate `compute_status()` rules in JSX | Render backend-computed PDF status & lock state |
| Use `style={{...}}` or hardcoded hex/rgba in CSS | Use Tailwind utilities and `tokens.css` variables |
| Use emoji or unlabelled icon buttons | Use 1.5px stroke SVG icons with `aria-label` |
| Run Vitest from Git Bash (breaks `reading 'config'`) | Run `npm run test` from PowerShell in `frontend/` |

---

## 7. Project Structure (`frontend/src/`)

```text
frontend/src/
├── main.jsx               # BrowserRouter & Be Vietnam Pro font import
├── App.jsx                # Session state (CV, PDF, dirty/saved, translation) + Outlet context
├── index.css              # Tailwind v4 @theme mapping & ordered styles/ imports
├── tokens.css             # Auto-generated from backend/infra/tokens.py (do not hand-edit)
├── constants.js           # TABS and shared UI constants
├── api/client.js          # Sole HTTP/SSE client matching docs/api.md
├── pages/HomePage.jsx     # Two-column CV extraction/edit & PDF/Original preview workspace
├── components/            # Header, Field, OriginalCvPreview, PdfPanel, StatusBar, StageScreen, profile/
├── styles/                # base.css, panel.css, pipeline.css, profile.css (layer(components))
└── test/                  # Vitest + Testing Library (ExtractionPanel, ProfileForm, StatusBar, routes, client, styles)
```

---

## Verification

```powershell
cd frontend
npm run lint
npm run test
npm run build
```
