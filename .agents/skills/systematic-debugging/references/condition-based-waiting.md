# Condition-Based Waiting

## Overview

Arbitrary `setTimeout` / `time.sleep` delays create flaky behavior and race conditions in async workflows (SSE `/api/cv/extract` streaming, Playwright Chromium PDF rendering, Tesseract OCR, LibreOffice `soffice` conversion, UI state transitions).

**Core principle:** Wait for the actual condition or state transition you care about, with an explicit timeout, rather than guessing a fixed delay.

## Core Pattern (JavaScript / Python)

```javascript
// ❌ BEFORE: Guessing timing with arbitrary sleep
await new Promise((r) => setTimeout(r, 200));
const ready = checkState();

// ✅ AFTER: Poll until condition holds (with bounded timeout)
async function waitFor(condition, description, timeoutMs = 5000) {
  const startTime = Date.now();
  while (true) {
    const result = condition();
    if (result) return result;
    if (Date.now() - startTime > timeoutMs) {
      throw new Error(`Hết thời gian chờ: ${description} (${timeoutMs}ms)`);
    }
    await new Promise((r) => setTimeout(r, 20));
  }
}
```

## Common Mistakes

- **Polling too fast** (`setTimeout(..., 1)` / `sleep(0.001)`): wastes CPU — 10–50ms intervals are usually sufficient.
- **No timeout**: infinite loops if the condition never occurs — always enforce `timeoutMs` (`OCR_TIMEOUT`, `EXTRACT_QUEUE_TIMEOUT`, `TRANSLATE_QUEUE_TIMEOUT`) and throw/log a descriptive error.
- **Stale closure**: always call the fresh getter inside the loop instead of reading a captured variable once outside.
- **Masking real race conditions**: prefer `asyncio.Semaphore`, `asyncio.wait_for`, Playwright `wait_for_*` conditions, or Vitest `waitFor` over arbitrary sleeps.
