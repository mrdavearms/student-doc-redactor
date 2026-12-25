# CLAUDE.md for the desktop renderer (desktop/)

Moved word for word from the repo-level CLAUDE.md in December 2026. Claude Code loads this file
when it works on files in this folder. Rule numbers are the repo-wide ones that code comments
cite ("rule #55"); the repo-level CLAUDE.md has an index of which file holds each rule.

### Desktop App Architecture (Two-Process Model)

Electron spawns FastAPI as a child process. React communicates with the backend via HTTP on `127.0.0.1:8765`.

```
Electron main.cjs
├── Creates BrowserWindow → shows electron/starting.html straight away
├── Spawns: python -m uvicorn backend.main:app --port 8765
├── Waits for /api/health with a correct proof (rule 55; up to 5 minutes)
└── loadApp() → swaps in the Vite dev server or the built files

React (Vite)
├── App.tsx           → screen router (switch on currentScreen)
├── Layout.tsx        → sidebar + animated page transitions (AnimatePresence)
├── store.ts          → Zustand single store (all wizard state)
├── api.ts            → fetch wrapper for all backend endpoints
├── pages/            → 13 page components (setup, mode choice, the workflow steps, 3 completion variants, nothing found, put names back)
├── lib/              → the pure decisions the screens make (verdicts, review grouping, run stamps)
└── components/       → reusable UI; components/ui/ is the shared set (see its README), components/review/ the review screen's parts

FastAPI (backend/main.py)
├── /api/health, /api/dependencies/check
├── /api/folder/process, /api/folder/validate, /api/folder/open
├── /api/file/process, /api/file/validate   → single-document mode
├── /api/pii/detect   → returns matches, caches PIIMatch objects server-side
├── /api/redact       → uses cached detection data + user selections
├── /api/deidentify   → same cache/selections, writes labelled .txt instead
├── /api/deidentify/people → who was found, with a proposed role + its evidence
├── /api/deidentify/labels → labels for a proposed assignment (preview)
├── /api/file/validate, /api/pii/manual     → check one file; add a missed item
├── /api/redact/cancel, /api/run/progress   → stop a run; per-document progress of a run
├── /api/output/read   → read back a de-identified output file
├── /api/cleanup/list, /api/cleanup         → list and remove the app's own output files
├── /api/preview      → renders PDF page at 150 DPI, returns base64 PNG
├── /api/text/detect  → detection over pasted text, cached under PASTE_KEY
├── /api/text/people  → Who's who for pasted text (wraps /api/deidentify/people)
├── /api/text/labels  → label preview for pasted text (wraps /api/deidentify/labels)
├── /api/text/clean   → blackout or de-identify the cached pasted text
├── /api/detection/discard → forget a finished run (documents AND paste)
├── /api/text/discard → drop the pasted text from the cache
└── /api/text/save    → the only paste-pathway endpoint that touches disk, and only a path the user chose
```

`/api/redact` and `/api/deidentify` answer 409 `run_in_progress` while another run is going;
`api.ts` turns that into `RunInProgressError`.

### Screen Flow

```
setup → mode_selection → folder_selection → {conversion_status | text_scan} → document_review → [people_review] → final_confirmation → completion
                       ↘ restore_names ("Put names back")
```

`no_pii_found` is not a step in the ladder. Detection goes to it when nothing at all is found, so the user is never marched through a review screen with an empty list. It does not claim more than it knows: its title changes when something could not be read ("Not everything could be checked", "We could not confirm every page was read").

`restore_names` ("Put the names back") turns the labels in an AI tool's answer back into names (rule 87). It is also outside the ladder, reached from the mode screen ("Put names back into an AI answer") and from the two de-identify completion screens ("Got an answer back from the AI? Put the names back"). The Sidebar shows "Put names back" and "Back to start" there, with no pathway badge.

`App.tsx` sends a user to `setup` only when LibreOffice is missing and they are on the mode or document screen. Setup's "Check again" moves on by itself only when LibreOffice, the language model and Tesseract are all present.

`people_review` appears in **de-identify mode only**, hence `screensFor(mode, inputMode)` rather than a fixed `SCREENS` array (6 steps de-identify, 5 redact). `mode_selection` is the app's landing screen (`initialState.currentScreen`). Like `setup` it is **not** in the step ladder: step numbering still runs 1-5, and the Sidebar shows the chosen pathway as a badge with a "change" link rather than as a step. `completion` renders `<PasteCompletion />` when `inputMode === 'paste'` (checked before `workflowMode`), otherwise `<DeidentifyCompletion />` or `<Completion />` depending on `workflowMode`. A cancelled run shows the `CancelledRun` screen from `FinalConfirmation`.

`text_scan` (paste mode only) **replaces** `conversion_status` as step 2: `screensFor` swaps the screen and its label ("Scan Text" vs "Convert Docs") rather than inserting an extra step, which would need a third auto-advance stamp alongside `autoAdvancedKey` and `peopleAutoSkippedKey` (the forward-bounce trap rules #38 and #54b split those two apart to avoid). `folder_selection` itself is relabelled "Enter Text" in paste mode; it is the same screen component rendering a textarea instead of a folder picker, not a separate screen. Files and folders can also be dropped onto it (`lib/firstFileDrop.ts`, with the path from the preload's `getPathForFile`).

In the desktop app, `App.tsx` switches on `currentScreen` from the Zustand store. Layout wraps children in `<AnimatePresence mode="wait">` with `key={currentScreen}` for animated transitions.

### 23. Desktop: `<Walkthrough />` must NOT be inside Layout's animated children

Layout wraps children in `<motion.div key={currentScreen}>` inside `<AnimatePresence mode="wait">`. When the screen changes, React unmounts/remounts the entire children block. Any component rendered inside this area will remount on every screen change. The Walkthrough component (first-run onboarding) must live in Sidebar (which is outside the animated area and never remounts) — NOT in App.tsx children. The first-run check uses `localStorage` with key `walkthrough_dismissed` (`WALKTHROUGH_STORAGE_KEY` in `lib/walkthrough.ts`).

### 26. Desktop: `custom_output_path` overrides default subfolder

`RedactionRequest.custom_output_path` (added March 2026) allows users to save redacted files to any location. When set, `_prepare_output_folder()` uses it directly with `mkdir(parents=True, exist_ok=True)`, bypassing the normal `redacted/` subfolder logic and the `folder_action` parameter entirely.

### 27. Desktop: Tailwind v4 uses `@theme` block, not `tailwind.config.js`

The desktop app uses `@tailwindcss/vite` plugin with `@import "tailwindcss"` and a `@theme` block in `index.css`. There is no `tailwind.config.js` file. The colours are the "Ink and Paper" tokens in that block (`paper`, `surface`, `ink`, `muted`, `accent`, `success`, `warning`, `danger`, `navy` and so on). The old `--color-primary-*` ramp is kept as a legacy alias: no new use. `desktop/tests/ui/contrast.test.ts` reads the hex values from `index.css`, one token per line, so keep that shape. Fonts are bundled packages (`@fontsource`), never fetched: the app is offline and its Content-Security-Policy would block it (rule 83). The app is light only. The `.btn-press`, `.drag-region` and `.no-drag` classes are defined in `index.css`, as is the `prefers-reduced-motion` override. Page rules are in `src/components/ui/README.md`.

### 28. Backend-down detection lives in `api.ts` + `App.tsx`

`api.ts` distinguishes network errors from HTTP errors via `BackendUnreachableError`. The Zustand `backendReachable` flag drives a top-of-app banner in `App.tsx`; a 5-second polling effect on `/api/health` only runs while the flag is `false`. A folder or file check that gets `BackendUnreachableError` must not render "Folder not found": nobody looked. `FolderSelection` marks the check `unanswered` and runs it again when the backend is back. `folderValid` is set to `false` when a check starts (a run must never go ahead on an old answer), and a slow earlier answer is dropped (`latestCheck`).

### 29. Error message text comes from `lib/errorMessage.ts`, not raw backend strings

Engine errors reach `setError` through `friendlyError(e)` from `desktop/src/lib/errorMessage.ts` (per-document messages use `friendlyDocumentError`); the few other `setError` strings are written for teachers where they are used. The mapper covers every `HTTPException(detail=...)` pattern in `backend/main.py` plus a fallback. Tests live at `desktop/tests/errorMessage.test.ts`. If you add a new backend error string, add a pattern to the mapper and a test case.

### 38. Single-document mode reuses the whole folder pipeline

Step 1 offers two equal choices: one document or a whole folder (`inputMode` in the store). Single-document mode is not a separate pipeline — `ConversionService.process_file()` returns the same `ConversionResults` shape as `process_folder()`, so detection, review and redaction are byte-for-byte the same code path afterwards.

Three things hold it together:
- **`setFilePath` also sets `folderPath`** to the file's parent folder. Redaction still works in folders (audit log location, default `redacted/` output), so nothing downstream needs to know which mode is active. It also clears `folderValid`, because `folderPath` has just moved to a folder the user never validated — without that, switching back to folder mode shows a green "Folder found" and Start Processing would redact every document in the chosen file's folder. `FolderSelection` re-validates when the user switches back.
- **`conversionFolderPath` stores the *file* path in file mode**, not the folder. Storing the folder would let a second file in the same folder reuse the first file's conversion results. Results whose stamp no longer matches the chosen source are ignored (`conversionIsCurrent`, rule 84).
- **The conversion screen auto-advances in file mode** when exactly one file came through clean (`processable_count === 1 && flagged_count === 0`), guarded by `autoAdvancedKey`. Without that guard, any screen navigating back to `conversion_status` would be bounced straight forward again and the user could never reach step 1.
- **"Start Processing" always prepares the files again**, in both modes: it drops `conversionResults` and clears `autoAdvancedKey`. The same folder can hold different files the next time.

### 41. `detectionParamsKey` must be cleared on any backend-cache doubt

The frontend skips re-detection when the fingerprint matches, which is only safe while `_detection_cache` holds the same run. Every path that can observe a `no cached detection data` error, and `setBackendReachable(false)`, clears the key. Without that the wizard loops: skip detection → redact 400s → 'go back one step' → skip again. `useDetection` also clears it (with `detectionMadeFor`, rule 84) as a new request starts and when one is abandoned, because from that moment the engine may replace what it holds.

`setWorkflowMode` deliberately does **not** clear it. Detection inputs are identical in both pathways, so a user who changes their mind after reviewing would otherwise lose all their review work for nothing.

Review work is never carried over to files that were prepared again: the app asks before reading them again, and Cancel stays where they are.

### 54. People-review answers die with any selection change

`personRoles` / `personCustomLabels` / `ignoredPeople` are only meaningful for the exact set of people the current selections produce. `document_review` sits BEFORE `people_review`, so the user can always go back and deselect the very person they just classified. Every selection mutation (`toggleSelection`, `selectAll`, `deselectAll`, `addManualMatch`, `setSelections`) clears them, as do `setDetectionResults` and `setWorkflowMode`. Same class of staleness rule #41 guards for `detectionParamsKey`; they are deliberately NOT part of that fingerprint.

The people list itself is **response-only**: it carries real names by construction and must never be written to disk or into the audit log.

### 54a. Selection defaults are per-pathway, and mode-switch re-derives them

"Select everything" is right for redaction (over-removal = a black box) and wrong for de-identification (over-removal destroys the content the AI needs — spaCy tags "Working Memory" as ORGANIZATION). `lib/categories.ts`: a category is pre-unticked ONLY when a false positive is likelier than a true one AND removal costs meaning — `ORGANIZATION (NER)`, `NRP (NER)`, unknown `* (NER)` fallbacks, de-identify mode only. The builder writes an EXPLICIT false for every unticked key (the review screen once rendered a missing key as ticked while submitting it unticked). A row left out this way says so on screen. `setWorkflowMode` also clears `reviewedDocs`. `setWorkflowMode` re-derives selections for the new mode when detection results exist — in BOTH directions — because the sidebar's change link is reachable mid-flow and stale defaults reintroduce the bug sideways. `detectionParamsKey` stays untouched (rule 41).

### 54b. The Who's-who screen commits what it displays

The dropdown renders `explicit answer ?? suggestion`; Continue commits exactly that via `effectiveRoleMap`, and the label preview is requested with the same effective map — the screen must never show a role the run won't use. A typed role is checked with the labels endpoint again on Continue, and a refusal is shown rather than silently replaced. Its zero-people auto-skip uses `peopleAutoSkippedKey`, a SEPARATE field from `autoAdvancedKey`: sharing one field let PeopleReview's stamp erase ConversionStatus's and re-arm the forward-bounce trap rule 38 fixed.

### 56. Detection context carries markdown bold; the RENDERER strips it, never the detector

`PIIDetector._get_context()` wraps the matched value in `**…**` — a leftover from the Streamlit UI, which rendered markdown. React renders text verbatim, so this shipped literal asterisks to teachers on the most-used screen (`...Student: **Billy Bob**...`).

It is fixed in `desktop/src/lib/context.ts` (`splitContext`), NOT in `pii_detector`, for two reasons: `_get_context` feeds the shipped **redact** pathway too, and the NER path (`pii_orchestrator`) builds context with **no markers at all**, so the same list carries both formats. `splitContext` must therefore leave unmarked text completely alone rather than assume every context is marked up — `desktop/tests/context.test.ts` asserts both shapes. The one exception: when the caller passes the matched value (the review rows in `components/review/ReviewRow.tsx` do), unmarked context highlights that value's first case-insensitive occurrence. Without it every NER row had no highlight — including emails, because Presidio's unmarked email match (confidence 1.0) beats the regex engine's marked one in deduplication. If you ever do change the backend format, that test is the thing to update first.

### 57. The sidebar's active highlight covers the whole `<li>`, connector included

In `Sidebar.tsx` the active step is drawn by `<motion.div layoutId="activeStep" className="absolute inset-0 …">`. `inset-0` spans the entire `<li>`, and the connector line is a **child of that same `<li>`** — so an unpositioned connector gets painted over and the active step's line silently disappears (and its pill looks taller than every other row).

The connector div carries `relative` for exactly this reason. It looks like a redundant utility class; it is load-bearing. Same applies to the step-content div above it, which is already `relative`.

### 64. `pastedText` must survive `setBackendReachable(false)`

That setter clears `detectionParamsKey` so detection re-runs (rule #41). It must not clear the slab the user typed — and it doesn't: `setBackendReachable` in `desktop/src/store.ts` only ever touches `backendReachable` and `detectionParamsKey`. Losing several hundred words to a momentary backend blip is the worst avoidable failure in the paste pathway.


### 68. `processFolder`/`processFile` must keep the LONG timeout

`api.ts` has a short timeout, a long one and, for redact and de-identify runs,
none. Conversion belongs with the long one even though it doesn't look slow. `DocumentConverter` spawns a FRESH `soffice`
process per file — ~5.4s cold and ~0.6s warm on a fast SSD, several seconds
each on Windows once Defender inspects every launch — so a folder of a dozen
Word documents runs past 60 seconds.

The failure was not a visible timeout: an abort is indistinguishable from an
unreachable backend, so `friendlyError` returned "The redaction engine isn't
responding. Please restart the app." while the backend was healthy and still
converting, and restarting lost the run. If per-file progress is ever added,
that is the thing to improve — not the timeout.

### 73. On macOS the sidebar logo block is the only way to move the window

`main.cjs` uses `titleBarStyle: 'hiddenInset'` on macOS, which removes the native title bar. Nothing is draggable unless the page marks it, and until September 2026 nothing did — the window could not be moved by its top edge. `Sidebar.tsx` now puts `.drag-region` (`-webkit-app-region: drag`, defined in `index.css`) on the logo block **on macOS only**, plus `pt-10` so the logo clears the traffic lights drawn over that corner. Windows keeps its native title bar and neither class.

Anything clickable added inside that block needs `.no-drag`, or macOS swallows the click as the start of a window drag. The traffic lights themselves cannot be seen in a CDP screenshot (they are native, not page content), so check the gap by geometry or by eye on a real launch.

### 74. The sidebar's step list is its only scroll region, and it is sized to fit at 600px

The aside is `h-full`; the logo, pathway badge and footer are `shrink-0`; the step `<nav>` is `flex-1 min-h-0 overflow-y-auto`. Without that the footer (version, About, Quick Guide, Report issues) fell off the bottom of short windows with no way to scroll — the window's `minHeight` is 600 and a 1366x768 laptop at 125% scaling gives about 614px.

The row padding (`py-2`), connector margin (`my-0`), list gap (`space-y-0.5`) and nav padding (`pb-1 pt-2`) are tuned so six de-identify steps fit at 900x600 on macOS (which has the extra `pt-10`) without scrolling. Anything that adds height (a longer step label that wraps to two lines, bigger footer text) makes the list scroll at the minimum size. That is why the review step is labelled "Review findings" in `screensFor` while the page heading says "Review what was found": the longer text wraps in the 256px sidebar. Measure with `Emulation.setDeviceMetricsOverride` at 900x600 in de-identify mode after touching any of it, taking the screenshot over the same DevTools connection (the override ends when the connection closes). The connector's `relative` class (rule #57) is still load-bearing.

### 84. A result belongs to the source and names it was made from

Results sit in the store long after the screen that made them has gone. Without a stamp, a user could change the folder, the file, the pasted text or a name and then run, or be shown, results for something else; and a slow reply could land on a screen the user had left.

- `lib/runSource.ts` stamps each result when its request **starts** (`conversionFolderPath`, `detectionMadeFor`). `conversionIsCurrent` and `detectionIsCurrent` decide whether it may be used. Pasted text goes into the stamp as a digest, never a copy. `conversionRun` counts preparations, because the same path can hold different files.
- `FinalConfirmation` checks `detectionIsCurrent` again immediately before a run and refuses, saying nothing was saved. The mode screen offers "Never mind, go back" only while the findings are still current.
- A reply that arrives after the user has left is dropped (`hooks/useStillHere.ts`; a screen stays mounted while it fades out, so "mounted" is not enough).
- While the busy cover is up, `Layout` makes the page behind it `inert`, so nothing under the cover can be clicked or reached by keyboard.

Pinned by `tests/screens/RunSource.test.tsx`, `LateReplies.test.tsx` and `BusyCover.test.tsx`.

### 85. A review row is a view; the selection is still per match

Detection reports a name once for every line it is on, but the engine removes a selected text everywhere in the document (rule 11a), so one tick box per occurrence promised a choice that did not exist. `lib/reviewGroups.ts` shows one row per distinct text per document, folding spellings the way the engine compares them (`alsoWritten`), and notes where rows overlap. It changes nothing that is sent: the selection is still `"<docPath>_<index>"`, set for a whole row with `setSelections`. If the engine's comparison changes, change the folding with it, or a row will promise the wrong thing. Every document is listed, and `reviewedDocs` records those the user has moved on from. Pinned by `tests/reviewGroups.test.ts`, `tests/screens/ReviewOverlap.test.tsx` and `ReviewTwoLetters.test.tsx`.

### 86. Green on a finish screen means everything was confirmed

A teacher reads the top line and shares the folder. `lib/finishVerdict.ts` returns `success` only when every document was written, checked and left nothing to look at. **A missing or unreadable fact counts as "could not confirm", never as fine** (`lib/finishReply.ts` reads the engine's answer; `undefined` in `VerdictDocument` means the engine did not say). This covers `not_fully_checked`, `stale_output_*` (an older unchecked file still under a trusted name), `earlier_output_*` (an earlier copy beside the new one) and unread pages. Files that were not checked are listed under "Files not checked", and the "Before you share" items are shared with the cancelled-run screen (`components/finishShareItems.tsx`). Run progress comes from `/api/run/progress`, not from a timer. Pinned by `tests/finishVerdict.test.ts`, `tests/verdictUnknowns.test.ts` and `tests/screens/FinishCompletion.test.tsx`.

### 87. "Put the names back" keeps real names in the screen only

`restore_names` reads a name key and an AI tool's answer and rebuilds the text with real names. The key, the answer and the result are held in `RestoreNames.tsx` component state (and `lib/restoreNames.ts` is pure), never the store, for the reasons in rules 24 and 63. It writes to disk only if the user chooses to save, and offers the name `DO-NOT-UPLOAD-answer-with-names.txt` (rule 42: the warning is in the filename). Text that could be a label but is not an exact one is reported for the user to check, never guessed. Pinned by `tests/restoreNames.test.ts` and `tests/screens/RestoreNames.test.tsx`.

## Zustand Store Keys (Desktop)

Single store in `desktop/src/store.ts`. It never holds preview images (rule 24) or the real names from a paste result or a name key (rules 63 and 87). `setDetectionResults` writes an explicit default for every match (`buildDefaultSelections` in `lib/categories.ts`): all `true` in redact mode; in de-identify mode some low-precision `(NER)` categories start `false`.

| Key | Type | Purpose |
|-----|------|---------|
| `currentScreen` | Screen | Active wizard step |
| `workflowMode` | 'redact' \| 'deidentify' | Which pathway (default `redact`) — see rule #41 on why it doesn't reset detection |
| `inputMode` | 'file' \| 'folder' \| 'paste' | One document, a whole folder, or pasted text (default `folder`) |
| `filePath` | string | Selected single document (file mode) |
| `fileValid` | boolean | Whether the single document exists and is a supported type |
| `pastedText` | string | The pasted slab (paste mode) — raw PII, so it is cleared aggressively (`setInputMode` away from paste, "Clean another"); survives `setBackendReachable(false)` (rule #64) |
| `pasteOutput` | `{ text, replacements, leftoverCount, possibleNameCount } \| null` | Safe half of a paste clean result: the text and counts only (a count can be `null`, meaning unknown). The name-bearing half never reaches the store (rule #63, `lib/pasteResult.ts`). Cleared, with the findings, when the user leaves the result for any screen but the completion and put-names-back screens |
| `autoAdvancedKey` | string | Input that already auto-skipped the conversion screen |
| `folderPath` | string | Selected input folder — derived from `filePath` in file mode |
| `studentName` | string | Student full name |
| `parentNames` | string | Comma-separated parent names |
| `familyNames` | string | Comma-separated family names |
| `organisationNames` | string | Comma-separated organisation names |
| `redactHeaderFooter` | boolean | Blank header/footer zones |
| `folderValid` | boolean | Whether folder path is valid |
| `conversionResults` | ConversionResults \| null | Word → PDF conversion outcomes |
| `detectionResults` | DetectionResults \| null | PII detection results (all documents) |
| `currentDocIndex` | number | Which document is being reviewed |
| `userSelections` | Record<string, boolean> | `"docPath_matchIdx"` → selected |
| `redactionResults` | RedactionResults \| null | Final redaction outcomes |
| `deidentifyResults` | DeidentifyResults \| null | Final de-identification outcomes (incl. `key_file_path`) |
| `personRoles` | Record<string,string> | Confirmed role per discovered person — dies with any selection change |
| `personCustomLabels` | Record<string,string> | User-typed role text, sanitised backend-side |
| `ignoredPeople` | string[] | Names marked "not a person"; text still replaced via category fallback |
| `isProcessing` | boolean | A redact/de-identify request is in flight — hides the pathway-change link |
| `loading` | boolean | Generic loading overlay active |
| `loadingMessage` | string | Loading overlay text |
| `error` | string \| null | Global error toast message |
| `detectionParamsKey` | string | Fingerprint of last detection inputs — matching inputs skip re-detection |
| `detectionMadeFor` | string | Stamp of the source and names the findings were made from (rule 84) |
| `conversionRun` | number | Which preparation of the files the conversion results are (rule 84) |
| `reviewedDocs` | string[] | Documents the user has moved on from in the review (rule 85) |
| `conversionFolderPath` | string | Folder or file that produced conversionResults — a mismatch means they are ignored |
| `backendReachable` | boolean | Backend answering `/api/health` — drives the top-of-app banner (rule #28) |
| `peopleAutoSkippedKey` | string | Input whose zero-people PeopleReview already auto-skipped — deliberately SEPARATE from `autoAdvancedKey` (rule #54b) |
| `lastOutputPath` | string | Where the last run wrote; the cancelled-run screen uses it |

`setFolderPath` is deliberately dumb (it fires on every keystroke); folder-change invalidation happens via `conversionFolderPath` in `ConversionStatus`, and `setDetectionResults` clears any stale `redactionResults`, `deidentifyResults` and `reviewedDocs`.

---

### ESLint baseline

**ESLint baseline:** `cd desktop && npm run lint` reports **0 errors and 0 warnings**. Keep it there: a new one is yours to fix.
`eslint.config.js`'s `globalIgnores` includes `release` alongside `dist` — without it, a local Mac/Windows build (`npm run dist:mac`/`dist:win`) leaves `desktop/release/` on disk (gitignored, but not eslint-ignored) and `eslint .` sweeps up a bundled third-party file inside it, adding a spurious extra warning. Don't drop `release` from `globalIgnores`, or the baseline count above stops being deterministic.

### Tests

`cd desktop && npm test` runs the pure-module tests in `desktop/tests/`, the screen tests in `desktop/tests/screens/`, component tests in `desktop/tests/components/` and the contrast test in `desktop/tests/ui/`. A screen or component test starts with `// @vitest-environment jsdom`; `desktop/tests/helpers/` has the setup, the app and screen helpers and the axe accessibility scan (`a11y.ts`).

---
