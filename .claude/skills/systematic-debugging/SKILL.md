---
name: systematic-debugging
description: "You MUST use this whenever something is broken, before proposing or making any fix, including quick fixes and when the user is in a hurry: a bug, a failing or red test, a build or CI failure, a crash, a performance problem, unexpected behavior. Finds the root cause in four phases (investigate, compare, test one hypothesis, fix with a reproducible check first) instead of guessing, and stops after three failed fixes to question the design. Not for writing new features."
license: MIT
metadata:
  author: Jesse Vincent (obra/superpowers), adapted for LightHuman
  version: "2.0.0"
---

# Systematic Debugging

Guessing at fixes feels fast and is slow. Each guess that half-works hides
the real cause a little deeper, and the third patch usually breaks
something the first one touched. This skill makes you find out *why*
before you change anything.

## The Iron Law

```text
NO FIXES WITHOUT ROOT CAUSE INVESTIGATION FIRST
```

If you have not finished Phase 1, you cannot propose a fix. Not a "quick
one to try", not "while we investigate". Suggesting a fix in your reply
counts as proposing one.

The process scales. For a simple bug the four phases take a minute: read
the error, confirm the cause, write the failing check, fix it. You never
skip them, you just move through them quickly.

## When to use

Any technical problem: runtime crashes, extraction/OCR/DOCX failures, Playwright
Chromium PDF rendering errors, CTranslate2 offline translation issues, SSE
streaming or Nginx proxy problems, `RunStore` / semaphore timeouts, ruff/pytest
or ESLint/Vitest/Vite build failures.

Use it **especially** when:
- There is time pressure (emergencies make guessing tempting)
- One quick fix looks obvious
- You or someone else already tried a fix that did not work
- You do not fully understand the issue

## Phase 1: Root cause investigation

Before attempting ANY fix:

1. **Read the error completely.** The whole message and stack trace, not
   the first line. Note file paths, line numbers, HTTP status, `[MÃ_LỖI#error_id]`
   in `data/logs/app.log` / `data/logs/app_errors.jsonl`, and `ruff`/`pytest`/`eslint`/`vitest` codes.
   Errors often state the exact problem.

2. **Reproduce it.** Find the exact steps, request, or command that trigger
   it, and check whether it happens every time. If you cannot reproduce it,
   gather more data (logs, temporary boundary logging); do not guess.

3. **Check what changed.** `git diff`, recent commits, new dependencies,
   config and environment differences (`backend/infra/settings.py`,
   `backend/config/company.toml`, `nginx/conf.d/fillcv.conf`). If there is a known-good commit and a command that shows
   the bug, let git find the culprit:
   `git bisect start <bad> <good>; git bisect run <repro-command>`,
   then `git bisect reset` to return to your branch before you change anything.

4. **Gather evidence across component boundaries.** When FillCV-LightHuman spans
   layers (`Web UI (React/JSX) → frontend/src/api/client.js → Nginx (port 80 / SSE) → Starlette API (api/routes/) → core/pipeline.py → services/ (extraction/ocr/portrait/pdf/translation/privacy) → infra/ & data/`), do not guess which layer breaks. Inspect or log whether inputs/env flags are **set** (never log CV content, candidate names, or raw filenames!):

   ```powershell
   # PowerShell boundary check example (never log CV text or PII)
   cd backend
   python -B -c "from infra import settings; print({'EXTRACTOR': settings.extractor_name(), 'TRANSLATOR': settings.translator_name(), 'OCR': settings.ocr_enabled(), 'MAX_PAGES': settings.max_cv_pages()})"
   ```

   Then investigate the specific layer the evidence points at.

5. **Trace the data backward.** When the error surfaces deep in a call
   stack, ask where the bad value came from, then what called *that*, and
   keep going until you reach the source. Fix at the source, not where it
   crashed. Full technique: `references/root-cause-tracing.md`.

**Done when** you can say what is wrong and why, backed by something you
observed, not something you assumed.

## Phase 2: Pattern analysis

1. **Find working code** in the same codebase that does something similar
   (e.g., compare working `services/extraction/rules/` modules, `tests/test_api_contract.py`, or `frontend/src/test/`).
2. **Read the reference completely.** Read every line of the working pattern
   and `CLAUDE.md` before applying it. Skimming is how "I adapted it slightly" bugs are born.
3. **List every difference** between the working and the broken case,
   however small. Do not assume "that can't matter".
4. **Check dependencies:** env vars in `infra/settings.py`, `backend/config/company.toml`,
   `opencv-python-headless<5`, `tesseract` / `soffice` / Chromium availability,
   `data/models/` for CTranslate2, `RunStore` TTL/memory caps, and Nginx `client_max_body_size` / SSE buffering.

## Phase 3: Hypothesis and testing

1. **State one hypothesis:** "X is the root cause because Y." Be specific.
2. **Test it with the smallest possible experiment:** a targeted `pytest -k ...`,
   a `vitest run ...` case, or a `python -B -c ...` check on synthetic data.
   One variable at a time. Revert any temporary probe once it has answered the question;
   the real fix comes in Phase 4, after the failing reproduction check.
3. **Check the result.** Confirmed: go to Phase 4. Not confirmed: form a
   new hypothesis from what you learned. Do not stack another change on top
   of a failed one; revert it first.
4. **When you don't know, say so.** "I don't understand X yet" is a valid
   status. Research more or ask the user instead of pretending.

## Phase 4: Implementation

1. **Write a failing reproduction check first.** Write a minimal failing
   `pytest` test (build a synthetic PDF inline with PyMuPDF as `tests/test_cv_formats_regression.py` does; never real CV data)
   or `vitest` test in `frontend/src/test/`. Watch it fail for the exact reason you expect.
2. **Make one fix** that addresses the root cause. No "while I'm here"
   improvements, no bundled refactors.
   - **Never weaken privacy, logging, or resource limits as a "fix":** Do not bypass `mask_filename()`, `logging_setup.log_error()`, `EXTRACT_MAX_CONCURRENT`, `MAX_UPLOAD_MB`, or offline-only rules to silence errors — fix the underlying cause instead.
   - Keep 1-line Vietnamese `#`/`//` comments above functions/classes/components and Vietnamese UI/error messages intact.
3. **Verify.** Confirm the reproduction check now passes, run:
   - `cd backend && ruff check && python -B -m pytest -q`
   - `cd frontend && npm run lint && npm run test && npm run build`
   - `docker compose up -d --build` (from repo root when ready)
   and verify the original symptom from Phase 1 is gone.
4. **Clean up** temporary logging and one-off repro scripts from Phase 1/3.
   Keep structural validation checks that prevent recurrence (`references/defense-in-depth.md`).
5. **If the fix did not work:** stop and count the attempts.
   - Fewer than 3: return to Phase 1 with what you just learned.
   - **3 or more: stop fixing.** Go to the next section.

### After three failed fixes: question the design

Signs the problem is the design, not a bug:
- Each fix reveals new shared state or coupling somewhere else
- Each fix needs a large refactor to work
- Each fix creates new symptoms in a different place

Do not attempt fix number four. Tell the user what you tried, what each
attempt revealed, and why you think the pattern itself is unsound, and
decide together whether to refactor or keep patching.

## Red flags: stop and return to Phase 1

If you catch yourself thinking or writing any of these:

- "Quick fix for now, investigate later"
- "Let me just try changing X and see"
- "I'll make a few changes and check the build"
- "It's probably X, let me fix that"
- "I don't fully understand it, but this might work"
- "Here are the likely problems:" followed by fixes, with no investigation
- "One more attempt" after two have failed

And if the user says things like "Is that actually happening?", "Stop
guessing", "Will that show us anything?" or "Are we stuck?", you skipped
the evidence. Go back to Phase 1.

## Common rationalizations

| Excuse | Reality |
|--------|---------|
| "It's simple, I don't need the process" | Simple bugs have root causes too, and the process is fast for them. |
| "It's an emergency, no time" | Systematic debugging is faster than guess-and-check thrashing. |
| "I'll try this first, then investigate" | The first guess sets the pattern for every attempt after it. |
| "I'll verify after the fix works" | A fix without reproducing the failure first proves nothing. |
| "Several fixes at once saves time" | Then you cannot tell which one worked or which one broke something. |
| "I can see the problem" | Seeing the symptom is not understanding the cause. |

## When there is no root cause in the code

If the investigation shows the issue really is environmental, timing
dependent or external (Chromium/Playwright timeout, Tesseract OCR timeout,
LibreOffice `soffice` lock, SSE proxy buffering):

1. Write down what you investigated and ruled out.
2. Add proper handling: bounded timeout, graceful fallback, and clear Vietnamese error message via `logging_setup.log_error(...)`.
3. Never log CV text, candidate names, or raw filenames.

Be suspicious of this conclusion: before accepting it, ask what you have
not checked yet. For async race conditions or polling issues, see
`references/condition-based-waiting.md`.

## Reporting back

When you finish, tell the user in a few lines (in Vietnamese when conversing with the user):
- **Root cause:** what was wrong and why, and the evidence that showed it
- **Fix:** what you changed and where
- **Proof:** the reproduction check that failed before and passes now, plus `ruff` / `pytest` / `eslint` / `vitest` / `vite build` results
- **Ruled out:** hypotheses you tested and discarded, if any

## Supporting files

- `references/root-cause-tracing.md`: trace a bad value backward through
  the call stack to the place it was created.
- `references/defense-in-depth.md`: add validation at several layers once
  the cause is fixed, so the same bug cannot come back silently.
- `references/condition-based-waiting.md`: replace arbitrary sleeps in async
  flows and checks with condition-based polling.

