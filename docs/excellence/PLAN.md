# Excellence plan (approved by Dave, 25 December 2026)

Branch: `excellence/integration`, cut from `4470c2a` (v1.9.7 + 8 commits, `test` == `main`).
Restore point: local branch `backup/pre-excellence` at `4470c2a`.

Any session resuming this work: read this file, `DECISIONS.md`, `PROGRESS.md` and `WAITING-ON-DAVE.md` first.

## Hard limits (never, without Dave's explicit approval of that specific action)

- No push to `main` or `test`, no tag, no release, no merge to `main`. Only `excellence/integration` may be pushed.
- No force push, no history rewrite, no `git reset --hard`, `git clean`, `git checkout .`.
- Never open, list, copy or read anything in `sample/` (real student documents). Synthetic fixtures only.
- Spend A$0. No new paid service. Nothing that sends data off the machine at runtime.
- Never loosen a verifier, and never edit `TestNoQuarantineEitherPathway` or `TestNoIdentityLeaksIntoLabels` to make a change pass.
- Never delete, skip or weaken a test to get a pass.
- No version bump.
- If a permission is refused, record it in `WAITING-ON-DAVE.md` and move on. Do not work around it.

## Dave's decisions (25 Dec 2026)

- Visual direction: **Ink and Paper** (tokens below).
- Protected areas he approved changing on this branch: release workflow, name key file, audit log contents, auto-update code.
- Features: one row per name in review; "files not checked" list; turn AI answers back into names. **Not** draw-a-box redaction.
- Stop point: push the branch, no release.
- Accepted assumptions: retire the Streamlit prototype; replace the possibly-real test names "Jane Holmes"/"Angela Rogers"; README says Apple Silicon only; light mode only; `filelock` to 4.3.0 by rule 81's procedure.

## Rules for every agent

- Work only in your own worktree and only on the files your stream owns. If you need a change in a file you do not own, stop and report it.
- Read the repo `CLAUDE.md` and the folder `CLAUDE.md` beside the code you touch before changing anything. The numbered rules there are binding.
- For each bug: write a test that fails first, then fix the cause.
- Python tests: `"/Users/davidarmstrong/Antigravity/redaction tool/venv/bin/python3.13" -m pytest tests/ -q` run from your worktree root (the venv lives only in the main checkout).
- Desktop: `cd desktop && npm ci` once in your worktree, then `npm test`, `npm run lint`, `npm run build`.
- Commit small, with conventional-commit subjects (`fix(scope): subject`) because release notes are built from subjects. Use `git commit -F <file>` for multi-line messages. End each message with a `Checked: ...` line and the `Co-Authored-By: Claude Fable 5.2 <noreply@anthropic.com>` line.
- Never run git commands that discard work, never touch other branches, never push.
- Report: what changed (files), the failing-then-passing tests, the exact check output, anything left undone.

## Ink and Paper tokens (shared design system; Stream C implements, everyone else consumes)

| Token | Hex | Use |
|---|---|---|
| `paper` | `#F7F5F0` | app background |
| `surface` | `#FFFFFF` | cards |
| `ink` | `#1C2331` | body text, headings |
| `muted` | `#545B69` | secondary text (never lighter than this for text) |
| `accent` | `#14666B` | primary buttons, links, focus ring |
| `accent-strong` | `#0F4F53` | hover/pressed |
| `success` / `success-tint` | `#1E6B45` / `#E6F2EA` | verified outcomes only |
| `warning` / `warning-tint` | `#8A5300` / `#FBF0DA` | things to check |
| `danger` / `danger-tint` | `#A52A2A` / `#FBE9E7` | unsafe files and failures only |
| `navy` | `#1B2747` | sidebar background; text on it `#FFFFFF` and `#B9C2D6` |
| `highlight` | `#FCE9A8` | matched text in snippets |
| `line` | `#D9D5CC` | decorative borders |
| `control-line` | `#7F8593` | input and checkbox borders (3:1) |
| `bar` | `#111111` | the redaction-bar motif |

- Type: Source Serif 4 (page headings), Atkinson Hyperlegible Next (interface), Atkinson Hyperlegible Mono (paths). Bundled locally as woff2 through `@fontsource` packages; never a web link. Scale 12/14/16/20/28 px. Nothing under 12 px.
- Radius: 6 px controls, 10 px cards. One soft shadow for dialogs only; borders elsewhere.
- Motif: a black bar. Used sparingly; no motion under `prefers-reduced-motion`.
- Colour meaning: green only for verified success; amber for "check this"; red only for unsafe/failure. The private-key notice is neutral ink with a lock icon, not red.
- Shared components live in `desktop/src/components/ui/`: `Button` (variants primary, secondary, quiet, danger), `Card`, `Alert` (info, success, warning, danger), `Badge`, `Checkbox` (a real `<input type="checkbox">`), `Dialog` (role, focus trap, Escape, focus return), `Field` (label tied to input, help text, error), `PageHeader` (h1 that takes focus on screen change), `Progress` (role=progressbar), `LiveRegion`.
- Every interactive element: visible `focus-visible` ring (2 px accent, 2 px offset), target at least 24×24 px.

## Shared data contract (engine ↔ screens)

New fields are **additive** and optional on the TypeScript side so waves can land separately.

- Conversion response gains `skipped_files: [{name, reason}]` — files in the folder that were not looked at (unsupported type, sub-folder, lock file). `reason` is one of `unsupported_type`, `subfolder`, `hidden_or_lock`.
- Detection response: each document gains `unread_pages: number[]` (pages where OCR failed or could not run) and the response keeps `failed_documents`. A document with unread pages is "not fully checked".
- Redact/de-identify per-document result gains `not_fully_checked: boolean` and `unread_pages: number[]`.
- De-identify result gains `key_file_name` (unique per run; pattern `DO-NOT-UPLOAD-name-key <YYYY-MM-DD HHMMSS>.txt`, still beginning `DO-NOT-UPLOAD-name-key`).
- A run in progress: `POST /api/redact`, `/api/deidentify` return **409** with `{detail: "run_in_progress"}` while another run holds the lock. `GET /api/run/progress` returns `{running, phase, document_index, document_count, page, page_count}`.
- Cleanup after a cancelled/failed run lists only files written by that run (`run_outputs` held server-side per run).

## Workstreams

### Wave 1 (parallel)

**A. Truthful engine (Opus).** Owns `src/core/text_extractor.py`, `src/core/redactor.py`, `src/core/document_converter.py`, `src/core/logger.py`, `src/services/redaction_service.py`, a new `src/core/filename_pii.py`, and tests for them.
1. OCR failure must not look like "no text": `text_extractor.py` `_ocr_page`/`_ocr_image` swallow exceptions and return `("", 0.0)`; a missing Tesseract marks a scanned page `native`. Record `unread_pages` per document and carry it to the service results (`not_fully_checked`). A document with unread pages is never reported clean.
2. One shared filename-stripping function (`filename_pii.py`) used by the redact service: strip every word of parent/family names (as the de-identify service already does) and honour two-letter names (rule 7) case-sensitively. Leave a clear public function for Stream E to call from `deidentification_service.py`. Tests: "Sarah meeting notes.pdf" with parent "Sarah Williams"; "Li report.pdf" with student "Mei Li".
3. Verify-then-name: save the redacted PDF under a temporary `.UNVERIFIED.pdf`-style name and rename to `_redacted.pdf` only after every verifier passes. A crash mid-check must never leave an unverified file with the trusted name. Keep rule 67's quarantine path and names working.
4. A PDF that cannot be opened is labelled by its real cause (password-protected vs damaged).
5. Files that failed conversion reach the audit log (the dead assignment at `redaction_service.py` ~213). Dave approved this log change. The redact log may name files; follow the existing log's conventions.
6. `skipped_files` at the scan step in `document_converter.py`.
7. Tesseract calls get a timeout; a timeout counts as "could not read" (item 1), never as empty.
8. Residue checker: `page.get_drawings(extended=True)` in `_images_the_render_shows` so a clipped image on an image-only page is still read. Test first.
9. Audit log (`redaction_log.txt`) is not silently overwritten by a second run: append a run section or use a per-run name — pick the smaller change and record it.

**B. Silent and safe shell (Opus).** Owns `src/core/pii_orchestrator.py`, everything in `desktop/electron/`, `desktop/package.json`, `desktop/package-lock.json`, `desktop/vite.config.ts`.
1. No network at runtime from Python: make `tldextract` use its bundled snapshot (no fetch, no cache write) before Presidio's email recogniser runs. Test: block sockets (monkeypatch `socket.socket.connect` to raise) and run detection on text with an email address; the email must still be detected.
2. Electron: `spellcheck: false` and `session.setSpellCheckerEnabled(false)`.
3. Backend environment: `TMPDIR`, `TEMP`, `TMP` point inside the app's temp root so OCR temp images are swept.
4. Start-up: show the window (or a splash) at once; keep waiting while the engine process is alive instead of a hard 30 s quit; keep the backend identity check.
5. Close-while-running: a `run-in-progress` flag set over IPC by the renderer (`window.electronAPI.setRunInProgress(bool)`, exposed in `preload.cjs`, typed in `desktop/src/electron.d.ts` — B may edit that one file in `src`); closing the window asks for confirmation while it is set.
6. Mac: install a staged update on quit too (as Windows does), so a release with a broken screen cannot strand Mac users. Replace deprecated `hdiutil attach` only if `diskutil image attach` is verified to work on this macOS; otherwise leave and record. Run `npm run verify:mac-updater`.
7. Zoom: View menu with zoom in/out/reset on both platforms.
8. `npm audit`: fix what can be fixed without `--force` and without downgrading `electron-updater`. Move renderer-only libraries (`react`, `react-dom`, `framer-motion`, `lucide-react`, `zustand`, `tailwind-merge`, etc.) to `devDependencies` only if `npm run build` and a `--dir` packaged build still work; otherwise leave.
9. Prefer extracting logic into pure `.cjs` modules with tests (see `navigation.cjs`).

**C. Design system (Sonnet).** Owns `desktop/src/index.css`, new `desktop/src/components/ui/*`, `desktop/src/components/Layout.tsx`, `Sidebar.tsx`, `Walkthrough.tsx`, `AboutModal.tsx`, `HelpTip.tsx`, `UpdateBanner.tsx`, `UpdateCard.tsx`, `ErrorFallback.tsx`, `desktop/index.html`, `desktop/src/main.tsx`, font packages (coordinate the `package.json` lines with the coordinator: C adds only the `@fontsource*` dev dependencies).
1. Tokens in `@theme`, fonts bundled, old `primary` ramp kept as aliases until pages migrate.
2. The shared components listed above, each with a component test and an axe scan.
3. Layout: `main` scroll resets on screen change; a live region; skip link; `lang="en-AU"`.
4. Sidebar in navy; fits at 900×600 (rule 74); party-popper icon replaced.
5. Walkthrough and About as real dialogs; "Skip" remembers; stale wording fixed ("three detection engines", "Select a folder").
6. `prefers-reduced-motion` respected globally.

**D. Release and tidy (Sonnet).** Owns `.github/workflows/*`, `README.md`, `docs/` (except `docs/excellence/`), `app.py`, `src/ui/`, `src/core/session_state.py` and its test, `run.sh`, `test_with_samples.sh`, `requirements*.txt`, `constraints-desktop.txt`, `scripts/bundle-python-*`, `desktop/README.md`, all `CLAUDE.md` files, `tests/test_widget_redaction.py` (names only).
1. `release.yml`: a `test` job (pytest + vitest + lint) that `create-release` needs; actions pinned by commit SHA; `contents: write` only on jobs that publish; `persist-credentials: false` on checkouts that do not push. Keep `create-release` as the barrier for both builds, keep `releaseType: release` (never draft).
2. Extend the branch test workflow (`ci.yml`, created by the coordinator) if needed; add a manual-trigger (`workflow_dispatch`) job that builds an unsigned Windows installer as a workflow artifact (not a release) for hand-testing.
3. README: Apple Silicon only; network statement true; filename behaviour true; test counts removed; update-safety wording honest; screenshots section marked for refresh.
4. Retire Streamlit: `app.py`, `src/ui/`, `session_state`, `run.sh`, `test_with_samples.sh`, Streamlit lines in requirements. Check nothing in `backend/`, `src/services` or the desktop bundle imports them first. Removing a test that only tests removed code is allowed here and must be listed in the report.
5. `filelock` 4.3.0 by rule 81's procedure (`scripts/CLAUDE.md`).
6. Replace "Jane Holmes"/"Angela Rogers" in `tests/test_widget_redaction.py` with obviously synthetic names.
7. Fix the documented doc/code disagreements in the CLAUDE.md files; fix the `venv/bin/pytest` note.

### Wave 2 (parallel, after wave 1 is integrated)

**E. Engine interface (Opus).** Owns `backend/*`, `src/services/deidentification_service.py`, `desktop/src/api.ts`, `desktop/src/types.ts`, their tests. One-run lock and 409; run-scoped outputs for cleanup; unique key file per run + writable check before starting (rule 43 still holds: key beside originals, never in output); shared filename function in de-identify; expose `skipped_files`, `unread_pages`, `not_fully_checked`; `/api/run/progress` with real per-document and per-page progress; narrow `/api/folder/open` (only folders the app produced or was given) and `/api/text/save` (`.txt` only); remove dead schema fields carefully; API version string from one place.

**F. First screens (Sonnet).** Owns `desktop/src/pages/ModeSelection.tsx`, `FolderSelection.tsx`, `Setup.tsx`, `ConversionStatus.tsx`, `NoPiiFound.tsx`, `TextScan.tsx`, `App.tsx`. Restyle with the shared components; plain wording (no "PII", "OCR", "NER", "Tesseract" in teacher-facing text without explanation); labels tied to inputs; drag and drop of a file or folder; honest dependency status; component tests + axe.


**Must-do wiring from the automated security review of Stream A (25 Dec 2026).** Stream A records unread pages in the engine, but until these land the screens still fail open:
1. (E) `not_fully_checked` and `unread_pages` on `DocumentResultResponse` and the TypeScript types, filled in by `/api/redact`.
2. (E) `unread_pages` on `DocumentPIIResponse`, filled in by detection.
3. (E) `DeidentificationService._process_document` reads `unread_pages` (and unread image pages): marks the result not fully checked, adds an on-screen warning and a flagged log entry using `safe_name`, excludes the document from the success count, and runs the fuzzy check on unread pages as well as OCR pages.
4. (F) `NoPiiFound` never says "clean" when any page was unread. (G) `DocumentReview` shows "pages X could not be read". (H) `Completion`, `DeidentifyCompletion` and `DocumentCard` count such documents as failures-to-check and show the message.

### Wave 3 (parallel, after wave 2)

**G. Review screen (Opus).** Owns `DocumentReview.tsx`, `PeopleReview.tsx`, `desktop/src/store.ts`, `desktop/src/hooks/useDetection.ts`, new `desktop/src/lib/reviewGroups.ts`. One row per distinct text per document with a count and the places it appears; ticking a group ticks every occurrence (the payload sent to the engine keeps today's shape, so replace/verify symmetry is untouched); search and category filter; every document listed including ones with nothing found; manual add accepts 2 characters, submits on Enter, can apply to all documents; no stagger animation; real checkboxes; "Skip to summary" replaces "Accept All & Continue to Summary".

**H. Finish screens (Sonnet).** Owns `FinalConfirmation.tsx`, `RedactionProgress.tsx`, `Completion.tsx`, `DeidentifyCompletion.tsx`, `PasteCompletion.tsx`, `DocumentCard.tsx`, `PreviewSection.tsx`, `FailedDocumentsNotice.tsx`, `desktop/src/lib/*` message helpers. Real progress from `/api/run/progress`; `setRunInProgress`; one verdict line; primary "Open folder"; a single "Before you share" list ordered by severity; "Files not checked" list; never green when anything is not fully checked; keep every existing warning's wording conditions (rules 50, 63, 24).

### Wave 4 (parallel, after wave 3)

**I. Names back from AI (Sonnet).** New page + pure function. Input: AI reply text and the key (pasted or the key file picked by the user). Output on screen only; real names held in component/module state per rule 63, never the store, never disk unless the user saves. No backend route if it can be done in the renderer with a pure, tested function.

**J. Speed (Opus).** `scripts/bench.py` fingerprints first. Tesseract in a small thread pool (rendering stays serial; PyMuPDF is not thread-safe), `OMP_THREAD_LIMIT=1`, capped workers. Proof: identical match-list, OCR-text and output-text fingerprints before and after. No verifier pass dropped.

**K. Australian identifiers (Sonnet).** Victorian Student Number (9 digits) only when labelled ("VSN", "Victorian Student Number", "Student number"); tests for false positives.

### Finish

Full regression; `verify` skill levels 1–3 (level 3 is a local `--dir` build, launch, `codesign -dv`); fresh independent review and fresh security review of the whole diff against `backup/pre-excellence`; fixes; after screenshots at 1100×750 and 900×600; new scores.

### Stretch (in order)

1. Component tests for any page still untested.
2. Sanitised "export diagnostics" (bounded engine log with no names or paths).
3. In-app privacy statement and third-party licence notices.
4. One import style (`src.core.`) across Python.
5. LibreOffice batch conversion.
6. Refreshed README screenshots.

## Do not build

Cloud or AI detection, telemetry, remembering student names, face detection, multi-student batches, draw-a-box redaction, store versions, Linux, a smaller language model, `nlp.pipe` batching, dark mode.

## Phase 1 evidence (baseline, 25 Dec 2026)

986 Python tests passed (9.5 min, while other sessions were running); 298 desktop tests passed; lint 0 errors 1 warning; build passed; `scripts/verify_e2e.py` passed; `npm audit` 18 (2 moderate in shipped dependencies). Scores: reliability 6, usability 6, accessibility 3, security and privacy 7.5, aesthetics 4.5, performance 6, code health 7.
