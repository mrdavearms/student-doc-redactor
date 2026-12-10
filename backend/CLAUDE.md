# CLAUDE.md for the FastAPI layer (backend/)

Moved word for word from the repo-level CLAUDE.md in December 2026. Claude Code loads this file
when it works on files in this folder. Rule numbers are the repo-wide ones that code comments
cite ("rule #55"); the repo-level CLAUDE.md has an index of which file holds each rule.

### Import paths (moved from Claude's memory, December 2026)

Inside `src/core/` modules import each other by bare name (`from pii_detector import ...`). That works because
`backend/main.py` puts `src/core` on `sys.path` and `electron/main.cjs` sets `PYTHONPATH` to it. The backend
itself imports with full paths (`from src.services...`, `from src.core...`). Rule 7a's note about importing
`case_rules` by its bare name is the one place where mixing the two styles changes behaviour.

### 25. Desktop: Server-side detection cache bridges detect → redact

`_detection_cache` in `backend/main.py` keeps full `PIIMatch` objects (with bboxes) between the detect and redact API calls. The frontend only sends back selection keys (`"docPath_idx"`) — not the full match data. The cache is cleared on each new detection run. If the cache is missing when redact is called, the backend returns HTTP 400.

### 30. Cleanup endpoints are restricted to the user-selected output folder

`/api/cleanup` and `/api/cleanup/list` only operate on `*_redacted.pdf` and `*.UNVERIFIED.pdf` files inside the resolved `output_folder` (verified via `Path.is_relative_to`); the delete endpoint enforces the filename patterns itself, not just the list endpoint. Do not relax these checks — they prevent path-traversal deletion of files outside the output area.

### 31. Manually-added PII items live in the same detection cache as engine-found matches

`POST /api/pii/manual` (`backend/main.py`) appends a `PIIMatch(source="manual")` directly to `_detection_cache[doc_path]["matches"]` — the same list `/api/redact` reads from. This means a manual item is only ever *appended*, never inserted at an arbitrary position: its index in that list becomes its selection key (`f"{doc_path}_{index}"`), and `/api/redact` derives `user_selections` by iterating `range(len(matches))` from the cache. Inserting anywhere but the end would silently reassign an existing item's key to unrelated new content.

### 35. API token auth, and middleware order

When `REDACTION_API_TOKEN` is set (Electron sets it at spawn), every endpoint except `/api/health` requires a matching `X-Api-Token` header. The token flows `main.cjs` → backend env + `ipcMain.handle('get-api-token')` → `preload.cjs` → `window.electronAPI.getApiToken()` → cached in `api.ts`. Unset (manual `uvicorn`, pytest) means auth is disabled. **The `@app.middleware("http")` token function must be defined BEFORE `app.add_middleware(CORSMiddleware, ...)`** — Starlette inserts at index 0, so the last registration is outermost, and only that ordering lets a 401 carry CORS headers the dev renderer can read. CORS is pinned to the two Vite dev origins; the packaged app sends no Origin at all and needs no entry, and `"null"` is deliberately excluded (it is the sandboxed-iframe origin). **The token middleware skips only a genuine CORS preflight** (`OPTIONS` carrying both `Origin` and `Access-Control-Request-Method`); a bare `OPTIONS` needs the token like any other request. The token holder's reach is also narrowed: `/api/preview` renders only paths in `_previewable` (the detection cache's documents plus the `output_path`/`quarantine_path` from `/api/redact`; cleared with the cache on `/api/detection/discard`) and answers 403 otherwise; `/api/pii/detect` accepts only documents returned by the latest `/api/folder/process` or `/api/file/process` (`_processable`, Word-converted PDFs included; cleared on discard; 403 otherwise) — without that, detect would feed any path into `_previewable`; `ConversionStatus` clears `conversionResults` on that 403 so the documents are prepared again; `/api/folder/open` opens directories only; `/api/folder/*` and `/api/file/*` refuse relative paths with 400. New error details carry no path (they contain student names).

### 40. Response models carrying mixed-type rows need a typed model, not `Dict[str, X]`

`RedactionResultsResponse.ocr_warnings` was declared `List[Dict[str, int]]` while the endpoint built `{"filename": str, "count": int}` — so Pydantic rejected the filename and **every redaction of a scanned document returned a 500** instead of its results. It went unnoticed because the failure needs a selected PII item on an image-only page. It is now an `OcrWarning` model (`filename: str`, `count: int`).

`verification_failures` is genuinely `Dict[str, str]` and is fine as-is. Any future row with mixed value types must get its own model.

### 54c. The NER sweep and the read endpoint

After a successful write, the output (labels stripped) is swept with the shared spaCy engine; surviving PERSON entities become `leftover_name_warnings` — warnings, not quarantine (NER false positives would block correct output), excluding strings the user deliberately deselected. The warnings carry REAL NAMES: UI response only, never the audit log, never disk. `/api/output/read` serves preview/copy and is deliberately narrower than cleanup: only `*_deidentified.txt` — never `.UNVERIFIED.txt` (may contain PII) and never the key file.

### 60. `<pasted-text>` is a reserved detection-cache key

The paste pathway caches under `PASTE_KEY = "<pasted-text>"` (`backend/main.py`), and `/api/pii/detect` rejects it explicitly. It is chosen because `<` and `>` are invalid in Windows filenames and it is not an absolute POSIX path, so it can never collide with a real document — and because `fitz.open("<pasted-text>")` raises `FileNotFoundError`, so any code that mistakes it for a document degrades safely rather than misbehaving.

Selection keys become `<pasted-text>_0`, `<pasted-text>_1` — the same `f"{doc_path}_{index}"` contract used everywhere else, so `DocumentReview` and `/api/pii/manual` (rule #31) can append to the same cache list. But `/api/pii/manual`'s `exists()` + page-count probes assume a real file, and `PASTE_KEY` is neither a path nor a PDF — so `add_manual_pii` short-circuits both checks for `req.doc_path == PASTE_KEY` and forces `page_num = 1` (the single synthetic page `/api/text/detect` caches under). Without that branch, "add a missed item" 400s on pasted text with a message about a file that was never opened.

### 61. A pasted page's `ocr_pages` must stay EMPTY

`/api/text/detect` hard-codes `ocr_pages: []` in the cache and the response, never derived from real OCR — pasted text was never scanned. The document pathway's fuzzy verification (rule #45) triggers off exactly this flag inside `_formatted_pages`/`fuzzy_leftovers` (`src/services/deidentification_service.py`), which is correct for scans and wrong for typed text: a report naming a classmate "Smyth" while the student is "Smith" is edit-distance 1 over 5 letters, so a fuzzy pass would report a leftover and quarantine correct output.

The paste pathway's own cleaning code (`src/services/text_cleanup_service.py`) never calls `fuzzy_leftovers()` at all — `blackout()` and `deidentify_paste()` verify with `verify_deidentified()` only, unconditionally. Both facts have to stay true together: flipping `ocr_pages` to a real value, or routing paste's clean step through the document pathway's shared per-page formatting, reopens the exact false-quarantine risk rule #45 exists to bound.

### 71. `/api/detection/discard` is the document pathway's "I'm finished"

The detection cache holds every document's extracted text plus its PII, and is
otherwise resident for the life of the backend process. Paste could already
drop its slab (`/api/text/discard`); documents could not.

The store's `reset()` fires it — the app's only start-over, reached from both
completion screens, `no_pii_found`, and the error boundary. That point is safe
precisely because `reset()` also blanks `detectionParamsKey`, so the next run
re-detects rather than skipping on a fingerprint whose cache has gone (rule
#41). Do not call it anywhere the wizard can still navigate back into a review.

It is fire-and-forget from the renderer: starting over must work whether or not
the backend answers. It claims a detection generation first, for the same
reason `/api/text/discard` does.

It also calls `document_converter.clear_conversions()`, which deletes the temp
`converted/` folder (the unredacted PDF copies of Word files, rule #66) without
creating a temp root if none exists. Without that, starting over left the last
student's converted copies on disk until the app quit.
