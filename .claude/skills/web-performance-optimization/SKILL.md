---
name: web-performance-optimization
description: "Optimize website and web application performance including loading speed, Core Web Vitals (LCP, INP/FID, CLS), Vite/React bundle size, caching strategies, and Python Starlette/Playwright/CTranslate2 latency"
---

# Web Performance Optimization

## Overview

Help developers optimize website and web application performance to improve user experience, Core Web Vitals, bundle efficiency, and API latency. This skill provides a systematic workflow to measure, analyze, and improve loading speed and runtime responsiveness without weakening security, authorization, or rate limiting.

## When to Use This Skill

- Use when a page or route is loading slowly
- Use when optimizing for Core Web Vitals (LCP, INP/FID, CLS)
- Use when reducing JavaScript bundle size or inspecting Vite/Rollup chunks
- Use when improving Time to Interactive (TTI) or API response latency (TTFB)
- Use when optimizing images, fonts, and static assets
- Use when configuring caching headers or `PREVIEW_CACHE_MAX` / `RunStore` cache behavior
- Use when debugging rendering, re-render, or database N+1 bottlenecks
- Use when preparing for performance audits

## How It Works

### Step 1: Measure Current Performance

Establish baseline metrics before changing code:
- Run Lighthouse / Chrome DevTools Performance audits
- Measure Core Web Vitals (LCP, INP/FID, CLS) and TTFB
- Inspect Vite production chunk sizes (`cd frontend && npm run build`)
- Analyze network waterfall (blocking scripts, redundant API calls, SSE `/api/cv/extract` latency)
- Profile slow PDF rendering (`render_worker.py`), OCR (`rules/ocr/tesseract.py`), or offline translation (`nmt.py`) on the backend

### Step 2: Identify Issues

Analyze performance bottlenecks:
- Overloaded initial JavaScript chunks or accidental vendor bundling
- Unoptimized images or missing dimensions causing layout shifts (CLS)
- Render-blocking fonts, CSS, or third-party scripts
- Slow server response times, semaphore queue timeouts, or uncached preview/render work
- Missing static asset caching headers or overly aggressive client refetching
- Long main-thread tasks or unnecessary React re-renders

### Step 3: Prioritize Optimizations

Focus on high-impact improvements:
- Critical rendering path & initial chunk reduction
- Route-level code splitting (`React.lazy()`) and heavy-library dynamic imports
- Image, font, and CSS optimization
- Safe caching strategies (static CDN vs authenticated API boundaries)
- Query bounding, `select`/`include` projection, and memoization

### Step 4: Implement Optimizations

Apply improvements cleanly:
- Optimize assets (WebP/AVIF, explicit dimensions, non-blocking font loading)
- Keep `frontend/package.json` dependencies minimal and split non-critical code cleanly
- Tune `PREVIEW_CACHE_MAX`, `TRANSLATE_THREADS`, and `TRANSLATE_PRELOAD` safely
- Optimize PDF/OCR/image processing without breaking `SKILL.md` fidelity

### Step 5: Verify Improvements

Measure impact after changes:
- Re-run `cd frontend && npm run lint && npm run test && npm run build` and compare chunk outputs
- Re-run `cd backend && ruff check && python -B -m pytest -q`
- Check DevTools Network waterfall and backend extraction/PDF/translation latency
- Confirm privacy rules, semaphores, and rate limits still work as intended

## Optimization Patterns

### 1. Optimizing Core Web Vitals (LCP, INP/FID, CLS)

- **Targets:**
  - **LCP (Largest Contentful Paint):** < 2.5s
  - **INP (Interaction to Next Paint) / FID:** INP < 200ms (legacy FID < 100ms)
  - **CLS (Cumulative Layout Shift):** < 0.1
  - **TTFB (Time to First Byte):** < 600ms
- **Fix LCP:** Compress hero/brand images (< 200KB), prefer WebP/AVIF with `<picture>`, mark above-the-fold hero media with `loading="eager"` and `fetchpriority="high"`, and preload critical assets without render-blocking.
- **Fix INP / Main-Thread Blocking:** Keep initial JS minimal via route-based `React.lazy()` and dynamic `import()` for heavy tools (e.g., spreadsheets, rich pickers); avoid synchronous heavy work on click handlers; break long tasks.
- **Fix CLS:** Always set explicit `width`/`height` or CSS `aspect-ratio` on images/media, reserve async layout space with `.skeleton` placeholders, and boot critical theme classes before first paint to prevent style flashes.

```html
<!-- Non-blocking font & modern image pattern -->
<picture>
  <source srcset="/hero.avif" type="image/avif" />
  <source srcset="/hero.webp" type="image/webp" />
  <img
    src="/hero.jpg"
    alt="Ảnh minh họa"
    width="1200"
    height="600"
    loading="eager"
    fetchpriority="high"
  />
</picture>
```

### 2. Reducing JavaScript Bundle Size (Vite / Rollup & React)

- **Keep the initial entry lean:** Only statically import the immediate landing/auth screens (`Login`, `Register`) and core React runtime (`react`, `react-dom`, `react-router`, `react-router-dom`, `scheduler`).
- **Keep the initial entry lean:** Avoid adding heavy third-party UI/utility libraries to `frontend/package.json` when native JS (`Intl.DateTimeFormat`, `Set`) or CSS suffices.
- **Keep `frontend/src/tokens.css` and `frontend/src/styles/` lean:** Let Tailwind CSS v4 tree-shake unused utilities and keep component CSS under `layer(components)`.
- **Selective imports & native APIs:** Prefer tree-shakeable ESM imports or native JS (`Set`, `Intl.DateTimeFormat`, `Intl.NumberFormat`) instead of heavy utility bundles (`moment`, full `lodash`).

```ts
// Example: Dynamic import on demand (export button, heavy modal, etc.)
const handleExportExcel = async () => {
  const ExcelJS = await import('exceljs');
  // ... generate workbook only when user clicks export
};
```

### 3. Image & Asset Optimization

- Convert heavy PNG/JPEG assets to WebP/AVIF where supported, with progressive/compressed fallbacks.
- Use responsive `srcset` + `sizes` and native `loading="lazy"` for below-the-fold images.
- Specify `width` and `height` (or CSS `aspect-ratio`) to eliminate layout shift.
- Set immutable `Cache-Control` headers (`public, max-age=31536000, immutable`) on content-hashed static build assets (`/assets/*`) and static images.

## Project Context & Guardrails (FillCV-LightHuman)

When optimizing performance in `e:\FillCV-LightHuman`, align with the existing architecture and preserve every privacy, rate-limit, and PDF-fidelity invariant:

- **Vite Bundle & Fonts (`frontend/vite.config.js`, `frontend/src/main.jsx`, `frontend/src/styles/`)**:
  - Keep `frontend/` in pure JavaScript/JSX (no TypeScript) with `@fontsource/be-vietnam-pro` self-hosted (never add Google Fonts).
  - Keep `frontend/src/tokens.css` generated from `backend/infra/tokens.py` and reserve async layout space with `.skeleton` / `StageScreen` to prevent CLS.
  - Keep `frontend/src/api/client.js` as the sole HTTP/SSE client.
- **Backend Concurrency & Caching (`backend/infra/settings.py`, `backend/api/state.py`)**:
  - Single-process Starlette + Uvicorn (`127.0.0.1:8000` behind `nginx` port 80): tune rather than remove semaphores (`EXTRACT_MAX_CONCURRENT`, `EXTRACT_QUEUE_TIMEOUT`, `TRANSLATE_MAX_CONCURRENT`, `TRANSLATE_QUEUE_TIMEOUT`, `TRANSLATE_THREADS`, `TRANSLATE_PRELOAD`).
  - Preserve `PREVIEW_CACHE_MAX`, `RunStore` bounds (`MAX_RUNS`, `RUN_TTL_MINUTES`, `RUN_STORE_MAX_MB`), `OCR_TIMEOUT`, and `MAX_CV_PAGES`.
  - Keep `proxy_buffering off` for SSE `/api/cv/extract` and `client_max_body_size` ↔ `MAX_UPLOAD_MB` in `nginx/conf.d/fillcv.conf`.
- **Zero External Calls & Pixel-Accurate PDF**: Never introduce CDN font/script calls or external APIs, and never alter PDF rendering in ways that break `docs/SKILL.md` pixel fidelity.
- **Language**: Any user-facing loading states, empty states, or 1-line `#`/`//` comments added during optimization must remain in **Vietnamese**.

## Best Practices

### ✅ Do This
- **Measure First** — Establish baseline metrics and chunk sizes before optimizing
- **Keep Core Chunks Lean** — Avoid unnecessary dependencies in `frontend/package.json`
- **Bound Memory & Concurrency** — Preserve `RunStore` limits and extraction/translation semaphores
- **Cache Safely** — Immutable cache for hashed static assets; bounded `PREVIEW_CACHE_MAX` on backend
- **Test on Throttled Networks & Mobile** — Verify with Chrome DevTools 3G/4G + 4x CPU slowdown

### ❌ Don't Do This
- **Don't Optimize Blindly** — Profile before refactoring
- **Don't Bypass Limits for Speed** — Never remove `EXTRACT_MAX_CONCURRENT`, `MAX_UPLOAD_MB`, `MAX_CV_PAGES`, or `RunStore` eviction
- **Don't Call External CDNs** — Never load Google Fonts or external scripts; keep `@fontsource/be-vietnam-pro` self-hosted
- **Don't Break PDF Fidelity** — Never alter `render_worker.py` or `template.html` in ways that drift from `docs/SKILL.md`
- **Don't Forget Image Dimensions** — Prevent CLS with explicit sizes or `aspect-ratio`

## Performance Checklist

### Frontend & Assets
- [ ] Initial entry chunk stays lean (`vendor-react` + entry only)
- [ ] Heavy dependencies (`exceljs`, `emoji-picker-react`, charts, etc.) dynamically imported
- [ ] Non-auth routes use `React.lazy()` + `PrivateRoute`
- [ ] Images compressed, modern formats used where appropriate, dimensions specified
- [ ] Non-blocking font loading (`Inter`) and pre-paint theme boot intact
- [ ] Static assets served with immutable cache headers (`vercel.json`)

### API, Queries & Runtime
- [ ] `PREVIEW_CACHE_MAX` and `RunStore` bounds (`MAX_RUNS`, `RUN_TTL_MINUTES`, `RUN_STORE_MAX_MB`) preserved
- [ ] Extraction/translation semaphores (`EXTRACT_MAX_CONCURRENT`, `TRANSLATE_MAX_CONCURRENT`) intact
- [ ] SSE `/api/cv/extract` has `proxy_buffering off` and `client_max_body_size` ↔ `MAX_UPLOAD_MB` in Nginx
- [ ] `compression()` active and `BigInt` serialized cleanly via `json replacer`

### Core Web Vitals
- [ ] LCP < 2.5s
- [ ] INP < 200ms (FID < 100ms)
- [ ] CLS < 0.1
- [ ] TTFB < 600ms

## Verification Commands (FillCV-LightHuman)

```powershell
# Inspect frontend production bundle, lint & Vitest
cd frontend && npm run lint && npm run test && npm run build

# Verify backend lint & tests (use -B to avoid __pycache__)
cd backend && ruff check && python -B -m pytest -q

# Preview built frontend locally
cd frontend && npm run preview
```

## Related Skills

- `@react-best-practices` — React rendering, waterfall elimination, and re-render optimization
- `@performance-optimizer` — Vercel rendering, caching, image, and bundle optimization
- `@frontend-design` — Intentional UI structure, typography, and LightHuman CSS tokens
- `@senior-fullstack` — End-to-end architecture, Starlette/Playwright/CTranslate2, and privacy invariants
- `@code-reviewer` — Auditing diffs for performance regressions and correctness bugs

## Additional Resources

- [Web.dev Performance](https://web.dev/performance/)
- [Core Web Vitals](https://web.dev/vitals/)
- [Vite Build & Code Splitting](https://vite.dev/guide/features.html)
- [MDN Performance Guide](https://developer.mozilla.org/en-US/docs/Web/Performance)

