# CLAUDE.md — Bulk Redaction Tool

> Project-level context for Claude Code. Supplements the global `~/.claude/CLAUDE.md`.

## Project Overview

A local Mac and Windows app that redacts PII from student assessment PDFs and Word documents. Built for Australian teachers and school psychologists. All processing is local — no internet, no cloud services at runtime.

One frontend: the **desktop app**, Electron + React + Vite + Tailwind v4, talking to a FastAPI backend over HTTP. (The original Streamlit prototype, `app.py` and `src/ui/`, was removed in December 2026.)

- **Repo**: https://github.com/mrdavearms/student-doc-redactor — the only maintained remote. A `gitlab` remote (`davearmswork/bulk-redaction-tool`) is still configured in git but is **abandoned and drifted**; do not push to it, and do not offer to re-sync it.
- **Branches**: `test` (development) → `main` (stable). Always push to `test` first, then to `main`.
- **Run (desktop)**: `cd desktop && npm run dev:electron` (starts Vite + Electron + auto-spawns backend)
- **Run (backend only)**: `./venv/bin/python3.13 -m uvicorn backend.main:app --port 8765`
- **Test**: `venv/bin/python3.13 -m pytest tests/ -v` (runtime varies by machine and by whether Tesseract is installed)
  Note: `venv/bin/pytest` has a broken shebang pointing to a non-existent `venv_new/` path — always use `venv/bin/python3.13 -m pytest` directly.
- **Test (desktop)**: `cd desktop && npm test` (vitest). Covers the pure modules (`api.ts`, `store.ts`, `types.ts`, the `src/lib/` helpers, and the pure `electron/*.cjs` modules that `main.cjs` imports) and the screens. Note the macOS updater's **I/O half** (`macUpdateInstaller.cjs` — download, checksum, mount, staging) has no unit tests; it is covered by `cd desktop && npm run verify:mac-updater` (macOS only, not part of `npm test` because it needs `hdiutil`/`ditto` and one network call — see `desktop/scripts/mac-updater-checks/README.md`). **Screen and component tests** live in `desktop/tests/screens` (`*.test.tsx`); each starts with a `// @vitest-environment jsdom` line, and `desktop/tests/helpers` has the setup and the axe accessibility scan. Also run `npm run build` (tsc) + `npm run lint` after React changes. Electron **main-process** code is testable only where the logic has been extracted into a pure CJS module that `main.cjs` imports — `navigation.cjs` is the worked example, and `navigation.test.ts` imports it directly. Prefer that split over adding logic inline to `main.cjs`, which stays unit-testable only via `node --check electron/main.cjs`.
- **Stale desktop deps**: if `npm test`/`npm run build` errors with `vitest: command not found` or `Cannot find module 'vitest/config'`, run `cd desktop && npm install` first.
- **Build DMG (Mac)**: `cd desktop && npm run dist:mac`
- **Build installer (Windows)**: `cd desktop && npm run dist:win`
- **Build + publish to GitHub**: `cd desktop && npm run dist:publish` (CI only — requires `GH_TOKEN`)
- **Python**: 3.13+ (required for spaCy compatibility). `requirements.txt` is the development set (runtime packages plus pytest and httpx); `requirements-desktop.txt` is what ships.

---

## Architecture

### Two Pathways

Step 0 asks which output the user wants (`workflowMode` in the store):

- **`redact`** — black out PII, producing redacted PDFs. The original pathway.
- **`deidentify`** — replace PII with non-identifying labels (`[Student]`, `[Parent 1]`), producing plain text safe to paste into an AI tool.

They are **not** separate pipelines. Conversion, detection, the review screen, manual PII additions and selections are byte-for-byte identical; only the final output step branches. `DeidentificationService` mirrors `RedactionService`'s shape (cooperative cancel, quarantine, filename PII stripping, single-document filename override).

De-identification reads the extracted text already in `_detection_cache` rather than re-extracting, so the text it replaces into is exactly the text detection ran against — and scanned pages work for free, since that cached text is already OCR'd.

## Stop and ask Dave first

These are hard to undo, or reach every user's machine. Describe the change and wait for Dave's yes:

- Pushing a `v*` tag. It publishes a release that every installed copy is offered.
- Changing `appId`, `productName`, `mac.identity`, `build.publish`, the entitlements file or `.github/workflows/release.yml`. Existing installs and auto-update depend on them.
- Changing the auto-update code (the six files listed in `desktop/electron/CLAUDE.md`).
- Changing the Python, spaCy or Tesseract pins in `scripts/bundle-python-*` (rule 81).
- Changing what the audit log, the de-identify key file or the output folder contain, or where they are written (rules 42, 43, 46, 50, 66).
- Loosening any verifier, or editing `TestNoQuarantineEitherPathway` or `TestNoIdentityLeaksIntoLabels` to make a change pass.
- Anything that sends data off the machine at runtime. The app's promise is that nothing leaves it.
- Opening, copying or committing anything in `sample/`. It holds real student documents; use synthetic fixtures (`tests/security_fixtures.py`).

## Checking a change end to end

Use the `verify` skill (`.claude/skills/verify/SKILL.md`) before calling a pipeline or screen change done. It runs the real backend on synthetic documents and drives the real app screens.

## Where the rest of the rules live

The rules below are the ones that apply to almost any change. The others moved word for word, with their
numbers, into CLAUDE.md files beside the code they govern. Claude Code loads each one when it works on files
in that folder. Code comments cite rules by number, so look a number up here:

| File | Rules |
|------|-------|
| `src/CLAUDE.md` | 93, 94, 95, 96, 97, 1, 2, 3, 4, 5, 6, 8, 10, 11, 11a, 12, 13, 15, 16, 17, 18, 19, 20, 21, 22, 32, 33, 34, 36, 37, 39, 44, 45, 47, 48, 49, 51, 52, 53, 59, 62, 65, 67, 70, 76, 77, 78, 79, 82 |
| `backend/CLAUDE.md` | 25, 30, 31, 35, 40, 54c, 60, 61, 71 |
| `desktop/CLAUDE.md` | 23, 26, 27, 28, 29, 38, 41, 54, 54a, 54b, 56, 57, 64, 68, 73, 74, 84, 85, 86, 87 |
| `desktop/electron/CLAUDE.md` | 55, 69, 75, 80, 83, 88, 89, 90, 91, 92 |
| `scripts/CLAUDE.md` | 72, 81 |

Also moved: the architecture and screen flow (`desktop/CLAUDE.md`, `src/CLAUDE.md`), the auto-update detail
(`desktop/electron/CLAUDE.md`), the test-file map (`tests/CLAUDE.md`), and the key-files table, dependency list
and known gaps (`docs/claude/reference.md`, which does not load by itself: read it when you need it).

## Critical Non-Obvious Rules

### 7. Two-letter names are real names, and they match CASE-SENSITIVELY

Until September 2026 every name part under three characters was dropped — by the variation filter, the redactor (`_redact_text_search` returned early), the OCR matcher, both verifiers and the de-identify verifier, all consistently. So a student called "Jo Nguyen" had "Jo" readable in every output, and "Mei Li" had "Li" readable (including "Mr Li" and "Li's"). Li, Wu, Ng, Xu, Vo, Vu, Do, Le, Ho, Lu, Hu, Su, Yu, He, Ma and An are all common in Australian schools; the redactor and verifier skipped them together, so the run reported success.

`MIN_NAME_LENGTH = 2` in `pii_detector.py` now governs the variation filter, and `match_flags(text)` / `redactor._is_case_sensitive_pii(text)` make any PII string of two characters or fewer match **exactly as written**: the surname "Do" never blacks out the verb "do", nor "He" the pronoun. Detection, `_redact_text_search` (+ `_is_whole_word_match`), the OCR matcher, `_pii_visible_in_text` (which now takes the ORIGINAL-case haystack and lowercases internally), `text_deidentifier._pattern_for` (an inline `(?-i:…)` group) and `/api/pii/manual` all agree on this rule. `match_flags` and `_is_case_sensitive_pii` are now thin wrappers over `case_rules.case_mode`, which also carries rule 7a. Change it in one place and the file quarantines itself. The one deliberate exception is `PseudonymMap.sanitise_custom_role`, which lowercases both sides: a label must not contain a name in any case. Trade-off accepted: a sentence-initial "Do not…" or "He is…" is offered as a match for a student surnamed Do or He, and the review screen lets the user untick it — a black box on a word beats a surname in every output.

`generate_name_variations` also strips a leading title ("Mr John Bob" → "John Bob", "John"), understands "Smith, John", keeps lowercase particles in the surname ("van der Berg"), yields each half of a hyphenated name, adds "first last" for a three-token name ("Billy Robert Bob" → "Billy Bob"), and never emits a bare initial ("P." from "P. Raman"). User-entered parent and family names go through it too, so a parent referred to by first name is found without relying on NER.

### 7a. Names that are also ordinary words match only when NOT written entirely in lowercase

A student called William Young had every "young" offered for removal, ticked by default, and unticking those rows did nothing: rule 11a redacts a selected string on every page, so one ticked "Young" blacked out every "young". The review screen was not a mitigation for these names; it only looked like one.

`case_rules.case_mode(text)` is now the single answer to "how does this string match case", and `match_flags` and `_is_case_sensitive_pii` both delegate to it. Three modes: `EXACT` (two characters or fewer, rule 7), `NOT_LOWERCASE` (one plain word whose lowercase form is in `common_words.COMMON_WORDS`), `IGNORE` (everything else, including every multi-word string: "Will Young" matches "will young"). `case_allows(pii, found)` says whether a hit found ignoring case counts. "Young", "YOUNG" and "Young's" do; "young" and "young's" do not.

Every stage asks it, and a stage that did not would quarantine correct files (rule 7's warning):
- **Detection**: `PIIOrchestrator.detect_pii_in_text` drops all-lowercase hits for these words from EVERY engine, BEFORE `_deduplicate`. Dedup keys on lowercase text, so a "young" row could otherwise displace the "Young" row on the same line.
- **Text-layer redaction**: `_is_whole_word_match` declines a lowercase hit, and `_redact_text_search` sends a common-word name through that word check at ANY length. The usual rule skips the check above six letters, which would black out "patience" for a student called Patience.
- **OCR redaction**: `_match_and_redact_ocr_words` declines a lowercase OCR word before every branch, **the fuzzy one included**. Once lowercased, "young" is one letter from "Young", so the fuzzy branch would otherwise match it anyway. This also stops "grade" being blacked out as a misread of "Grace".
- **Both redaction verifiers and the de-identify verifier**, through `_pii_visible_in_text`, which now uses `re.IGNORECASE` on the original-case haystack and checks each hit.
- **De-identify replacement**: `_pattern_for` emits `(?!(?-i:young))young` inside the IGNORECASE alternation.

Deliberate exceptions:
- **Filenames** stay case-insensitive (`strip_pii_from_filename`). File names are routinely all lowercase and hold no prose.
- **`sanitise_custom_role`** calls `_pii_visible_in_text(..., any_case=True)`: a label must not contain a name in ANY case, so "young's mum" is still refused.
- **Stage 5 cleanup** (widgets, links, annotations, bookmarks) stays a case-insensitive substring test. A form field saying "will attend" is deleted when "Will" is selected. That is over-removal only, never verified, so it cannot quarantine; left alone by decision.
- **A common word the teacher ADDS BY HAND in all lowercase ("grace") is matched in any case** for that run. The teacher has said the lowercase form is the name; before this, every stage declined it and the run reported success with it readable. `/api/redact`, `/api/deidentify` and `/api/text/clean` wrap the run in `case_rules.any_case_for(...)` (a `ContextVar`, so it ends with the request), and the manual row gets no "only when capitalised" badge. Typed with a capital, rule 7a applies as usual. **Import `case_rules` by its bare name** in backend and services: `src.core.case_rules` is a second copy of the module with its own `ContextVar`, which the redactor never reads.
- **Common-word nicknames stay excluded.** "Will", "Bill", "Pat", "Sue", "Ted", "Ray", "Art", "Bob", "Max" and "Rob" are dropped from nickname variations by `_CONTEXTUAL_NAME_EXCLUDE`, so "Will" for William is not caught by the nickname path. Bringing them back was considered and declined: a capitalised "Art" (the subject) or a sentence-initial "Will" would be removed everywhere.

Accepted trade-offs, as rule 7 accepted "Do not…": a capitalised ordinary word at the start of a sentence ("Young people…") or in a capitals heading ("LONG-TERM GOALS") is still offered, and blacked out if ticked. The review screen badges every such row "common word — matched only when capitalised" (the `common_word` flag on every match response). **On a scanned page, a poor scan that reads "Young" as "young" leaves it readable, and the OCR verifier agrees, so the run succeeds.** Both pathways say so: `case_rules.SCANNED_PAGE_NOTE` is appended to the scanned-page warning whenever a selected name is a common word. In redact mode that warning appears even with no item on the scanned page, since a lowercase misread is exactly what detection skips. The note names no word, because the de-identify audit log must not contain a real name.

**The word list** is the first 10,000 lowercase entries of three or more letters in `en_core_web_lg`'s vector table, which is frequency-ordered and case-sensitive. So "grace" and "long" qualify and "john" and "david" do not. Twenty hand-picked name-words are added (`_ADDITIONS`). The module docstring has the regeneration code. A few pure names make the cut ("lee", "smith"): the only effect is that the name written all lowercase is not matched, which prose never does. `tests/test_common_word_names.py::test_which_common_australian_names_are_caught` pins which of ~150 common Australian names the list catches, so a change to the list fails there, visibly. It is a `.py` module, not a `.txt`, because `desktop/package.json` ships only `*.py` from `src/`: a text file would have been missing from every `.dmg` and `.exe`, and the rule would have silently switched itself off.

`tests/test_common_word_names.py::TestNoQuarantineEitherPathway` is the guard: a text-layer report, a scanned page and a pasted screenshot through detection and both pathways, plus pasted text through both cleaning modes, with every row ticked and real Tesseract re-checking the redacted pages. Nothing may quarantine, every lowercase word must survive, and no written form of the names may. Change any stage's case handling and run it.

### 9. There are four redaction verification methods

- `verify_redaction(pdf_path, text)` — fast, text-layer only. Used in the main redaction flow for spot-checking.
- `verify_redaction_ocr(pdf_path, texts)` — slow, renders at 300 DPI and OCRs. More thorough. Used for comprehensive post-redaction checks.
- `verify_text_layer(pdf_path, texts)` — reads every page's own text again after saving. OCR sees a picture, so it misses a name printed sideways, in pale small type or behind something, which copy and paste still gives away. It reads the notes, link targets and bookmarks too.
- `verify_no_hidden_residue(pdf_path, texts)` — reads what a render cannot show: it OCRs every stored `/Image`'s own pixels (a name under a black vector box renders black but is still in the image bytes) except one the render already shows in full (`_images_the_render_shows`: the sole image on a page with no text layer and no drawings, placed once, page-sized and on the page, used by no other page). Those are a scanned page or a page `_replace_page_with_image` rebuilt, whose pixels `verify_redaction_ocr` has just OCR'd at 300 DPI; reading them twice cost about 14s on a 10-page scan, now about 1s. Every image on a text-layer page, or on a page with a second image or a drawing, is still read, and fails on any `/Info` key with a non-empty value, in the trailer's `/Info` or an `/Info` inside the catalog where MuPDF writes it (rule 10) (MuPDF's own `Producer` stamp excepted), any embedded file or `_EMBEDDING_ANNOT_TYPES` annotation, and any page `/Thumb`. `RedactionService._process_document` runs it straight after `verify_redaction_ocr` and adds its messages to the same failure list, so a failure quarantines through the rule #67 path. It fails closed: if Tesseract cannot run on an image, the document quarantines. It is the backstop for partial glyph residue: when a scan's drawn name is taller than its hidden-text line, the text-layer redaction blanks only the top of the glyphs, the render verifier passes, and this check reads the rest. Messages for `/Info` name the key, never the value.

All of them use the module-level `_pii_visible_in_text()` whole-word check — never revert to substring matching, which falsely quarantined correctly-redacted files when a short name ('Ann') appeared inside an ordinary word ('Annual'). The helper splits PII on whitespace *and* hyphens so OCR variants like 'smith - jones' are still caught.

**Straight and curly apostrophes are the same character everywhere.** Detection normalises the page text to `'` and reports "O'Brien"; Word writes "O’Brien" (U+2019) into the PDF, and that is what `search_for`, the OCR word list and the verifiers see. Before `_fold_apostrophes` (redactor) and `_any_apostrophe` (text_deidentifier), every O'Brien, O'Connor and D'Souza in a Word-authored report was reported as redacted with the surname still readable, then quarantined by the OCR verifier. `PIIDetector.__init__` normalises the entered names for the same reason. PyMuPDF's base-14 fonts cannot encode U+2019 (it renders as a middle dot), so a test of this needs an embedded TrueType font — see `tests/test_redactor.py::TestApostrophesAndQuotes`.

### 14. NEVER use `fitz.PDF_REDACT_IMAGE_REMOVE` on scanned PDFs

`page.apply_redactions(images=fitz.PDF_REDACT_IMAGE_REMOVE)` will **delete the entire full-page scan image**, leaving a blank white page. This is catastrophic for scanned documents where each page IS a single image.

Use `images=fitz.PDF_REDACT_IMAGE_PIXELS` for text-layer redactions (the main loop and `_redact_zones`), and the `_redact_ocr_page()` PIL ImageDraw path for image-only pages. `PIXELS` blanks only the image pixels under each redaction box (to white; the black box is a vector drawn on top), so on a searchable scan the name is gone from the stored image, not merely covered. `IMAGE_NONE` was used until October 2026 and left the name recoverable from the image bytes whenever Stage 2's OCR missed it. `IMAGE_REMOVE` is still forbidden. Pinned by `tests/test_redaction_residue.py`. The main loop also runs a second, image-only `PIXELS` pass over a wider band (rule 11a, `_blank_image_band`); it uses the same `PIXELS` mode, never `REMOVE`.

### 24. Desktop: Preview images must NEVER be stored in the Zustand store

The before/after PDF preview (`PreviewSection.tsx`) fetches page images as base64 PNGs via `/api/preview`. These images contain actual document content (potentially including PII). They must be kept in **React component state only** (`useState`) — never in the Zustand store, which would persist them across screen transitions. When the component unmounts, the images are garbage collected.

### 42. De-identify labels must never contain any part of a real name

`Student(BB)` for "Billy Bob" is not a pseudonym — initials identify a child in a small school community as surely as the name does. Labels are role + sequence number only (`[Student]`, `[Parent 1]`, `[Person 2]`), assigned by entry/discovery order, which leaks nothing. `tests/test_pseudonym_map.py::TestNoIdentityLeaksIntoLabels` asserts this programmatically for every key entry — no word of 2+ characters and no initials pattern may appear in a label. Do not add a label scheme derived from the name "for readability".

The only re-identifying artifact is the key file, `DO-NOT-UPLOAD-name-key.txt`. The warning is in the **filename** because the likeliest accident is dragging a whole folder into an AI chat, not failing to read a header.

### 43. The de-identify key file goes with the ORIGINALS, never in the output folder

Everything in the output folder must be safe to upload — that is the entire point of the mode. The key file is written to `request.folder_path` (where the unredacted originals already live), so it adds no new exposure there. `tests/test_backend_deidentify.py::test_key_file_is_outside_the_output_folder` enforces it. `/api/cleanup` cannot delete it either: it matches none of the `_CLEANUP_SUFFIXES` patterns.

For the same reason the de-identify audit log records **labels, not values** — it sits alongside the documents and must not become a second copy of the key. `RedactionLogger` is constructed with `'[Student]'` in place of the real name so even its header is clean, plus `operation="DE-IDENTIFICATION", verb="de-identified"` so it does not call itself a redaction run. Those two parameters **default** to the redact wording precisely so `redaction_service`'s two-argument call keeps the redact log byte-for-byte as it was — don't make them required.

The log carries **no folder or path text at all**: its `Folder:` line reads `(folder name withheld)` (`logger.display_folder`), because stripping a student's name from a folder name misses classmates, accents and spacing variants. Every `add_flagged_file` call in `deidentification_service.py` passes `safe_name` plus fixed wording or the exception TYPE name, never exception text (which can quote the path). The UI result fields (`error_message`) may keep the full message.

### 46. In de-identify mode the SOURCE FILENAME is PII

Assessment documents are routinely named after the student ("Billy Bob Support Report.pdf"). Writing `doc.name` into the output file's header or into `LogEntry.document_name` printed the very name every other line had removed — caught only by an end-to-end run on a realistically-named file, because every unit test used `report.pdf`.

Everything written to disk uses `safe_name` / `output_filename` (already `strip_pii_from_filename`'d). `DeidentifyDocumentResult.document_name` deliberately keeps the real name — it is shown in the local UI so the user can recognise their file. The original→output mapping lives in the key file's "WHICH FILE CAME FROM WHICH" section, which is already private.

### 50. The output folder is only safe to share when it does not CONTAIN the originals

The UI promises everything in the output folder is safe to upload. That holds for the default `deidentified/` subfolder, but not when the user points output at the folder holding the originals, or at any folder that CONTAINS it (a parent) — where the unredacted source documents and the key file sit alongside the output. In single-document mode this is the **default** path, because the Save As dialog opens in the source document's own folder.

`DeidentifyResults.output_folder_holds_originals` (via `redactor.folder_holds(output, source)`, true when the source is the output folder or lies anywhere beneath it; it compares with `os.path.samefile` for the case-insensitive-filesystem and symlink variants, and walks ancestors on the symlink-RESOLVED path, never a lexically collapsed one, so `<out>/link/../src` is judged by where `link` really points) flows to the completion screen and the key file, both of which then warn instead of reassuring. The run is deliberately **not** blocked — the user is entitled to that choice; they are just not told a falsehood about it.

**The redact pathway has the same hazard, with `redaction_log.txt` in the key file's place.** That log records every removed name word for word and is always written beside the originals. `RedactionResults.output_folder_holds_originals` (`folder_holds(redacted_folder, folder_path)`, the same fail-closed helper) flows to `Completion.tsx`, which shows a red "don't share the folder itself, send the individual PDFs" panel (decision in `lib/redactFolderWarning.ts`; anything but an explicit `false` warns). `RedactionLogger.generate_log` also opens the redact log with a "PRIVATE: this log contains the names that were removed" line, only when `operation == "REDACTION"` — the de-identify log holds labels only and must not gain it (rule 43). The run is not blocked.

### 58. `should_replace()` is the de-identify gate — and verification must use the SAME gate

Contextual detection is deliberately generous: a `Parent/Guardian:` line makes the capitalised word on the **next** line a medium-confidence name candidate, so an Australian school form's `Phone:` row is routinely offered as PII **and ticked by default**. Replacing it rewrote the row to `[name]: [phone]`, as though someone were called Phone. `PseudonymMap` already knew better — `clean_person_name()` rejects those words — but `label_for()` never consulted it and fell through to `[name]`.

`PseudonymMap.should_replace(text, category)` is now the single gate. It declines ONLY when all three hold: the category is a person category, the text is entirely `_NOT_A_PERSON_TOKEN` words (`_is_form_label`), and it is neither a known variation nor a span containing one. Structured PII, user-entered names, and junk spans wrapping a real name are never skipped, so it cannot cause under-removal.

**Both callers must use it or the file quarantines itself.** `deidentify_text` skips the match; `_process_document` builds `replaced_matches` from the same predicate and derives `selected_texts` (verification) and the audit-log entries from that list. Verify a string the replacer deliberately left alone and `verify_deidentified` reports it "still visible" — a false quarantine on correct output. This is the same replace/verify symmetry rule #49 protects for cell separators.

### 63. The de-identify key and the safe output must never share a text area

Rule #43 has no analogue for paste — there are no originals on disk, so the key is shown on screen rather than written beside them. That creates a hazard the document pathway never had: the safe text and the re-identifying key are on the same screen, and a careless select-all-copy would put the key on the clipboard alongside the thing being pasted into an AI tool.

Separate boxes, separate Copy buttons, key collapsed behind a `<details>`. `key_entries`, `ambiguity_notes` and `leftover_name_warnings` carry real names and are held in a plain **module-level variable** in `desktop/src/lib/pasteResult.ts` (`holdSensitive`/`peekSensitive`/`clearSensitive`) — never the Zustand store, echoing rule #24's precedent. It is deliberately not React `useState` either: state set inside `FinalConfirmation` would be wiped by React StrictMode's dev-only mount→unmount→mount cycle before `PasteCompletion`'s own mount ever read it. `clearSensitive()` runs on "Clean another" and whenever `setInputMode` leaves paste — never disk, never the audit log.

### 66. Word conversions never touch the user's folder

Converted PDFs are full, UNREDACTED copies of the student's document. They used
to be written to `<the user's folder>/.temp_converted` and left there forever —
nothing deleted them. The dot-prefix hides the folder on macOS and means nothing
on Windows; school folders are routinely inside OneDrive, so those copies were
synced to the cloud by an app whose promise is that nothing leaves the machine;
and dragging the folder into an AI tool took them along, which is the exact
accident the `DO-NOT-UPLOAD` key filename exists to prevent (rule #42).

`document_converter._conversion_dir()` returns a directory under the OS temp
area, private to the backend process, cleared at the start of each conversion
run (matching the old overwrite-in-place semantics). **Electron owns the folder**
(`desktop/electron/tempRoot.cjs`): `main.cjs` creates it, passes it as
`REDACTION_TEMP_ROOT`, and deletes it after the backend exits on every path
(normal exit, crash, spawn error; after the 6s SIGKILL in `before-quit` it waits, bounded to 2s, for the killed process's `exit` before deleting, since Windows refuses with EBUSY while handles are open). A folder left by a forced kill, or by a LibreOffice child that outlives Python, is removed at the next launch by the launch sweep, which removes leftover `redaction-tool-*` directories (real
directories owned by the user, never symlinks) but never `redaction-tool-py-*`,
the prefix of Python's own fallback folder for a manual uvicorn or pytest run. Python's `atexit` never runs when the backend is killed
(Node's kill() on Windows, SIGKILL on macOS), which is why it cannot be the only cleaner; its `atexit` stays for manual uvicorn runs, and without the
env var (or with a relative/missing path) it falls back to `mkdtemp`.
Each Word file converts into its own numbered sub-folder (`001/`, `002/`…):
LibreOffice names the output after the source stem, so `Report.doc` and
`Report.docx` in one folder both wrote `converted/Report.pdf` and the second
silently replaced the first — one document never reached detection. Word's
`~$Report.docx` lock files are skipped by the scan.
`_remove_legacy_temp_dir()` deletes a `.temp_converted` found beside the
documents — only this app ever creates that name.

Nothing downstream may start depending on the conversion living beside the
original: document paths are absolute, and `folder_path` (audit log location,
default output folder, rule #50's same-folder check) is passed separately.

## CI/CD — GitHub Actions

`.github/workflows/release.yml` — triggered by pushing a `v*` tag. Nothing is published unless the `test` job passes (engine tests with Tesseract, desktop tests and lint): `create-release` needs both it and `verify-version`. Permissions are read-only except on the jobs that create or upload to the release, and every action in every workflow is pinned to a commit SHA.

Three other workflows publish nothing: `ci.yml` (engine tests on macOS and Windows, desktop tests, lint and screens build, on every branch push), `app-drive.yml` (builds the packaged app for both systems, uses it on made-up documents and keeps screenshots; needs no window on Dave's Mac) and `windows-test-build.yml` (manual; builds the Windows installer as a workflow artifact for hand-testing; keep its steps in step with `build-windows`).

The release jobs:

1. **verify-version** (ubuntu-latest): Hard-fails in seconds if `desktop/package.json` ≠ tag
2. **test** (macos-latest): Engine tests with Tesseract, then desktop tests and lint
3. **create-release** (ubuntu-latest): Creates the GitHub Release for the tag, once — see the race note below
4. **build-mac** (macos-latest): Bundles Python + Tesseract, builds `.dmg` via electron-builder
5. **build-windows** (windows-latest): Bundles Python + Tesseract, builds `.exe` via electron-builder
6. **release-notes** (runs after both builds): Auto-generates teacher-friendly release notes with download links, setup guidance, categorised changelog, and collapsed auto-updater files

electron-builder uses `--publish always` to upload assets into that release. `build.publish.releaseType` is `"release"`, so nothing is ever a draft; the `release-notes` job overwrites the placeholder body and re-asserts `--draft=false`, so the release **publishes automatically** — no manual step required.

- **`create-release` exists to stop two releases landing on one tag, and must stay a `needs:` barrier for BOTH builds.** electron-builder creates the release itself when it can't find one for the tag. With `build-mac` and `build-windows` in parallel, both can look, both can miss, and both can create. That is not theoretical — it happened on v1.6.1: two releases, same tag, and the near-empty one won the tag's **download namespace**, so `.../download/v1.6.1/<installer>` returned **404 for both installers and for `latest.yml`** while the release still looked published. `release-notes` then died with HTTP 422 `Release.tag_name already exists`, leaving both bodies blank. Note the failure is invisible from the run summary alone — both build jobs go green, because each one genuinely succeeded at building and uploading into *its own* release. Recovery is to delete the duplicate **by release ID** (`gh api -X DELETE .../releases/<id>`); `gh release delete` takes a tag, which is precisely the thing that is ambiguous. Re-running the `release-notes` job afterwards regenerates the notes correctly.

- **`mac.identity: "-"` is REQUIRED, and removing it breaks signing SILENTLY.** electron-builder only ad-hoc signs when the identity is explicitly `"-"`; with no identity configured and none in the keychain (which is always the case on a CI runner) it logs `skipped macOS application code signing` and ships the app carrying nothing but Electron's own linker signature — `Identifier=Electron`, `flags=(adhoc,linker-signed)` — so `hardenedRuntime` and the entitlements never reach users. Older electron-builder fell back to ad-hoc automatically; **26.8.1 → 26.15.3 (an August 2026 `npm audit fix`) removed that fallback**, and v1.6.1 through v1.7.0 shipped unsigned as a result. Nobody noticed because the app still runs.

  A correct build reports `Identifier=au.com.antigravity.redaction-tool`, `flags=0x10002(adhoc,runtime)`. Check it after any electron-builder bump:
  ```
  codesign -dv --verbose=2 "release/mac-arm64/Redaction Tool.app"
  ```
  Ad-hoc signing with `hardenedRuntime` **requires** `com.apple.security.cs.disable-library-validation` in `assets/entitlements.mac.plist` or the app fails to launch when it loads the bundled Python/Tesseract dylibs — electron-builder warns about this at build time. That entitlement is already there; do not remove it. A `--dir` build plus an actual launch is the only check that catches it, since the signature itself looks fine either way.

- **Do NOT push tags to trigger builds unless code is merged to `main` first.** Triggered by `git tag vX.Y.Z && git push origin vX.Y.Z`.
- **Pushing a `v*` tag via Bash requires bypass permissions** — the tool's classifier blocks tag pushes that trigger public releases.
- **Branch pushes run tests only** — `ci.yml` runs them on every branch push. The repo is public, so those minutes are free, and it publishes nothing. Only `v*` tags release (no Cloud Build exists for this repo).
- **The Mac bundle step fails the build if Tesseract is not self-contained** (rule #72). `bundle-python-mac.sh` still takes Tesseract from `brew install tesseract` on the runner; the workflow step is unchanged, but a red "Bundle Python + Tesseract (Mac)" step now means a Homebrew path would have shipped.
- **Version-sync before tagging:** bump `desktop/package.json` AND both `version` fields in `desktop/package-lock.json` to match the tag. electron-builder names/publishes artifacts from the `package.json` version while `release-notes` derives the version from the tag — a mismatch puts artifacts on the wrong release and breaks the download links (existing users keep being told they're up to date). The `verify-version` CI job now hard-fails the release in seconds if `desktop/package.json` ≠ tag, before any build runs; `cd desktop && npm ci` still guards package.json↔lockfile drift.
- **Changelog auto-generates from commit subjects** since the previous tag — use conventional-commit style (`fix(scope): subject`) so release notes read cleanly.
- `GH_TOKEN` is provided by `secrets.GITHUB_TOKEN` (no manual secret needed).

## Sample Data

`sample/` contains real documents. This repo is public. Ensure real student documents are never committed — keep sample data synthetic or anonymised. The `sample/redacted_2/` and `sample/redaction_log.txt` files are in `.gitignore` (output files — never commit these).
