# Progress

Status words: TODO, DOING, DONE (with commit), BLOCKED (with evidence).

## Newest state (26 Dec, afternoon): read this first

- **VERSION 2.0.0 IS RELEASED (26 Dec 2026).** Still untried: the Windows installer by hand, and updating from 1.9.7.
- **ALL APPROVED WORK IS DONE.** Read REPORT.md, then WAITING-ON-DAVE.md. Notes below and in the waves are history, so DOING, PAUSED and RUNNING there are out of date.

- **No local app launches are needed any more.** `.github/workflows/app-drive.yml` builds the packaged app on GitHub for Mac and Windows, uses it on made-up documents (`scripts/app_drive.mjs`), checks the outputs and keeps screenshots (`gh run download <id>`). This replaces the planned background mode.
- First Mac drive (cff1580): every flow finished, outputs showed no names, signature right, engine gone 0.7 s after a force-kill. Not covered there: updating itself, a screen reader, real scans.
- Seen in the drive and fixed: the confirm screen's total (381 against 76) and the label "Parent/Guardian" blacked out as an organisation.
- 443ec63: every GitHub check passed, and the drive passed on BOTH systems (runs 51882940487 and 51882940428). Windows ran without LibreOffice: PDFs worked, the Word file was reported as not checked, engine gone 0.2 s after a force-kill (rule 92 now seen on both).
- E3b redact fixes: DONE, merged. Full engine tests on the merge, without Word: 2,644 passed. Then the paste warning, the form label and plain wording: db04b0b, pushed. verify_e2e --no-word exit 0, --leak exit 1; desktop 1,390 passed.
- FINAL REVIEW RUNNING on db04b0b: one reviewer for the engine and privacy (Opus), one for screens and app shell (Sonnet). Next: fix what they find, read GitHub, after screenshots, scores, stretch work, final report.
- "Couldn't update automatically" in the screenshots comes from the test build having no update file. A release build has one.

## Foundations (coordinator)

- F1 Plan saved, restore point `backup/pre-excellence`, branch `excellence/integration`: DONE
- F2 Before screenshots (`screenshots/before/`): DONE
- F3 Speed baseline (`scripts/bench.py`): moved to Stream J (see DECISIONS)
- F4 Screen-testing kit (jsdom, Testing Library, axe): DONE 1be51f6
- F5 Test workflow on Mac and Windows (`.github/workflows/ci.yml`): DONE 1be51f6, first run 51757045719

## Wave 1

- A Truthful engine: DONE, merged 4ab1e16 (1089 passed, verify_e2e passed, --leak exit 1 on the merge). Independent break-it review running. Open: rotated scanned page comes out turned and cut off after redaction (existing bug in `_replace_page_with_image`); names joined to other text in filenames ("JoeBloggs") not stripped; `get_tesseract_version()` has no timeout
- B Silent and safe shell: DONE, merged 9accab0 (on the merge: desktop 425 passed, lint 0 errors, build ok; Python 1090 passed; verify_e2e passed). Independent break-it review running. Open: unexplained exit hang under load (3 runs, not reproduced); `hdiutil` kept (diskutil works on macOS 27.4 but unproven on 12+); 6 dev-only audit items need a major electron-builder jump; renderer must call `setRunInProgress` (Stream H)
- C Design system: DONE, merged 81344c1 (desktop tests rerun on the merge). Not checked: Windows, high-contrast mode, packaged build. Follow-up: add latin-ext font subset for names with accents
- D Release and tidy: DONE, merged fcf6bab. Left: rule 81 bundle rebuild and --dir launch before a release (filelock 4.3.0); Windows leg in the release gate once stream W is done

## Wave 2

- W Windows test failures: merged; 1 real bug (widget deletion left the original PDF locked), 11 test-only, plus a de-identify same-name-different-case overwrite fixed. Windows proof: run 51763018217 on c03b151, all three jobs passed. Handed to A/E: case-insensitive name claim in redaction_service, rmtree on overwrite when a PDF is open, LibreOffice output decoding, silent rmtree of conversions. Note: fix uses PyMuPDF private `w._annot`; recheck on any PyMuPDF upgrade

- E Engine interface: DONE, merged d5d0606 (on the merge: Python 1155 passed, desktop 431 passed, lint 0 errors, build ok, verify_e2e passed, --leak exit 1). Partly: redact progress is per document and phase only (per-page needs an `on_page` callback in redactor.py). Open: block new conversion/discard while a run is going (pages)
- F First screens: DONE, merged 39ee997 (on the merge: desktop 478 passed, lint 0 errors, build ok). Open: drag and drop inert until preload gains `getPathForFile` (given to B2); no App.tsx test; `.claude/skills/verify/SKILL.md` button text is now 'Find personal information'; `useDetection.ts` confirm text still says PII (G); one unexplained 'LibreOffice produced no PDF' on a synthetic .docx in the dev app, possibly several agents converting at once: reproduce in the finish pass

- A2 Fixes from the independent review of A: DONE, merged (findings 1, 2, 3, 4, 6, 8 fixed with failing-first tests; new `src/core/form_fields.py`). Limits: a field holding 'Surname, First' stays if only the full name is ticked; dropped field pictures rely on the PDF reader redrawing (checked in MuPDF only). TODO engine: de-identify does not report `stale_output_exists`

- B2 Update and shutdown fixes: DONE, merged (all 9 review findings fixed; exit hang under heavy load NOT explained; after a force-kill the engine can be left running and block the next launch: not fixed). On the merge of G+B2: desktop 703 passed, lint 0 errors, build ok, verify:mac-updater passed. Still to test: real packaged build in /Applications, Windows quit/update, real drag and drop

- E2 Engine follow-ups: DONE, merged 21451ad (on the merge: pytest 1418 passed, verify_e2e passed, --leak exit 1, desktop 703 passed, build ok). New fields for screens: earlier_output_*, stale_output_* on de-identify, tesseract_message, discard `pending`. Open: Tesseract version calls without a time limit in text_extractor.py and redactor.py (~672); earlier-copy match is by cleaned file name
- Review of first and finish screens (Opus): 4 HIGH (old) + 4 MEDIUM + 3 LOW, proofs in scratchpad review-fh/. FH2 fix agent DONE, merged 53cb753 (one conflict in DeidentifyCompletion.tsx resolved keeping both sides; on the merge: desktop 1193 passed, lint clean, build ok). Not proven in the real app: findings 2, 4, 7-11, engine fields, 409 message. The paste-key exemption for `restore_names` is untested. Engine wish: replies carry no file size or modified time
- Review of the engine interface (Opus): 5 HIGH + 4 MEDIUM + 9 LOW, nearly all old; proofs in scratchpad review-e/ (t1.py-t8.py). Token, lock and cleanup found sound.
- E3a De-identify and conversion fixes (Opus): DOING. Findings 1, 3 (de-identify half), 4, 5, 6, 8, 9, 10, 11, 13, 14, 17, 18 + source size/mtime from the prepare step
- Review of the review screen and Put the names back (Opus): 1 HIGH (typed role can carry a name; engine half with E3a) + 4 MEDIUM + 6 LOW; proofs in scratchpad review-gi/
- GI2 Review and restore screen fixes (Opus): DONE, merged (on the merge: desktop 1343 passed, lint clean, build ok). Engine follow-up for E3b: PDF search for 'Smith-Jones' misses 'Smith Jones' while the verifier treats them as one. Left: DocumentCard on the finish screen still counts line matches as 'N removed'. For Dave: a hook from another project (the ClearView deploy guard) refused one of the agent's long app-driving commands as a false match; the agent then ran the same steps as shorter commands. The same hook refused one coordinator command whose note text contained the guarded word
- Desktop notes (Sonnet): DONE, merged. New rules 84-87 in desktop/CLAUDE.md, 88-91 in desktop/electron/CLAUDE.md (root table still to update). Stale lines left for the engine-side notes pass: root CLAUDE.md (updater I/O tests line, "six files", rule 42 key file name, rule 63 clearSensitive list, rule 66 sweep), backend/CLAUDE.md (manual add wording), README ("Accept All & Continue"), docs/claude/reference.md (dependencies line, file table)
- J Speed: merged (on the merge: pytest 1452 passed, verify_e2e passed, --leak exit 1). 10-page scan 42.8 s to 19.5 s; 248 fingerprints identical; memory peak about 1.1 GB on a 30-page scan (was 0.5 GB). Two existing tests changed by the stream: review them in the final review (test_unread_pages one-worker pin; test_backend_run page assertions). Bench baseline: scratchpad stream-j/bench-before.json
- E3a De-identify and conversion fixes: merged into excellence/integration (stream ran pytest 1908 passed, verify_e2e passed, --leak exit 1, desktop 1193 passed). **THE FULL CHECKS ON THIS MERGE WERE STOPPED PART-WAY BY THE PAUSE AND HAVE NOT BEEN SEEN TO PASS. First step on restart: rerun them.**
- E3b Redact fixes (Opus): PAUSED part-way on branch worktree-agent-a81ccd9cfabc7f3fa (not merged). Was TODO

## RESUMED 26 Dec 2026 (Dave: "have a fresh look at what is incomplete, archive finished sessions and get going")
- No other app sessions existed to archive. Removed ten finished, fully merged agent work folders (branches kept); disk 60 GB free.
- Full checks on excellence/integration rerunning (see next entry for the result).
- E3b redact fixes agent resumed (Opus) with: checks on its merged branch, the two late security points, the five follow-ups, three known gaps, category label, bench.
- New agent (Opus): engine left running after a force-kill, and the quit hang. Owns desktop/electron and a small new backend module.

- Full checks on 219d0c1 (three agents also running, machine loaded): pytest 1941 passed, 1 failed; verify_e2e PASSED; --leak exit 1; desktop 1342 passed, 1 failed; build ok. Both failures are time limits under load and pass alone: `test_hidden_characters_everywhere.py::test_long_runs_of_hidden_characters_do_not_hang[\xad\n]` (20 s limit; alone 5.2 s, which is still slow for 5,000 characters: look at the cost of that pattern before the finish) and `RunSource.test.tsx` "works on the second document, not the first" (5 s limit; passes in under 9 s file time with a 20 s limit). Rerun both on a quiet machine or read them on CI.
- **NO FOCUS RULE (Dave, 26 Dec): nothing may open a window or come to the front while Dave is working.** No Electron app launches. No local test runs that start LibreOffice (macOS brings it forward even headless). Agents told. Full suites that convert Word files run on GitHub Actions (push excellence/integration, read CI) instead. The real-app drive, screenshots and the packaged build launch need Dave's say-so on timing (add to Waiting on Dave).

- **MODEL AND SESSIONS RULE (Dave, 26 Dec): no more one big session on Fable.** Coordinator switched to Opus 5.6. Independent work goes to its own session (Opus, or Sonnet for simple work), not into this one. Keep new coordinator work small; a fresh coordinator can resume from this file.
- Running: agents for the redact fixes, the force-kill fix (plus a development-only background mode so the app can be driven with no window) and the review of E3a and J; separate session "review-cdk" (Opus) reviewing streams C, D and K, read only.
- Proposed, not started (blocked by the permission check): a separate session to stop LibreOffice taking focus during Word conversion. The cause is likely, not proven. Until then no local run may convert Word files.

- Focus stealing, 09:28 JST 26 Dec: while Dave reported it, none of this repo's programs were running with a window; macOS listed two "Python" foreground apps, at least one a VCAA_PDF_App test run (another session, told by message, not stopped). This repo's Python environment has no window library. Earlier Electron launches here were ours. LibreOffice as a cause is NOT proven.
- To save usage and noise: only the redact fixes agent resumed (targeted tests only). PAUSED: force-kill fix (worktree agent-a981b98f0943dc5dc, 3 unsaved files, no commits; background mode not started) and the review of E3a and J (agent a653f40f3af474aec, no report). Resume one at a time.
- Windows CI on 219d0c1: 5 failures, all "too long" paths in test_backend_refusals; fixed in backend/schemas.py, to be proven by the Windows run on the next push. macOS engine and desktop jobs passed on 219d0c1.

- Review of streams C, D and K (separate Opus session, on 9b144e3): 2 HIGH, 4 MEDIUM, 5 LOW. Engine faults sent to the redact fixes agent: page text of 50 characters or fewer discarded (HIGH, already in the released app); one student number written two ways (HIGH); missed number layouts; number left in output file name. Fixed here: release tests now run on Windows too and build the screens before publishing; tag text no longer pasted into scripts; pathway shown in words; Quick Guide keeps focus. Workflow change is NOT proven by a run (it only runs on a tag). Open: bundled Python download has no checksum, Tesseract version and language model not pinned; immutable releases advice reversed in WAITING-ON-DAVE.

## RESTART NOTE (rewritten 26 Dec 2026)
E3b (redact fixes) is merged as a668115, with later number fixes and the finish screens for its new fields. To check quietly on Dave's Mac: `scripts/verify_e2e.py --no-word` (exit 0) and with `--leak` (exit 1), targeted pytest, `cd desktop && npm test && npm run lint && npm run build`. Full pytest and the Word tests run on GitHub after a push.
1. Independent review of E3a, J and E3b: DONE (55 made-up documents, no regressions). Its file faults are fixed in 3f3df2f. Its reading and removal faults (names split by a line-end hyphen, digits joined to names, letter-spaced names, split form fields, pictures that cannot be read, needless flags) are with agent a81ccd9cfabc7f3fa on branch worktree-agent-a81ccd9cfabc7f3fa. Not fixed, low: a typed role label may contain a name inside a longer word ("Teotherapist").
2. Force-kill fix: DONE in the engine (rule 92), not yet seen in the real app or on Windows. Left: a development-only background mode. Its first launch needs Dave's OK.
3. Engine-side notes pass: root CLAUDE.md table for rules 84-91, src/, backend/, tests/, scripts/ CLAUDE.md, README, docs/claude/reference.md; reword rules 7, 9, 11, 12, 39, 42, 43, 45, 46, 50, 52, 66, 67, 70, 71, 86; add the page-reading rule.
4. Finish section of PLAN.md. Every step that opens the app needs Dave's OK on timing.
Left undone by E3b: shared `document_text.py` in the redactor; a separator before NFKC; a redact twin of `test_hidden_characters_everywhere.py`; names split by an ordinary hyphen at a line end. Moved to stretch: `source_size`/`source_mtime_ns` to keep review work for unchanged files.

## Wave 3

- G Review screen: DONE, merged 50007b0. Not driven inside the real Electron shell by the stream (ports busy); do in the finish pass. Engine issues it found: (1) 'Li' and 'LI' both selected: redact_pdf and deidentify_text dedupe by lowercase and act on the first only; (2) 'Mr Vo' not detected; (3) notes.docx conversion failed twice then worked. Open: 2,000-row test is load-sensitive; FinalConfirmation shows raw category 'Manual'; lib/reviewNavigation.ts unused
- H Finish screens: DONE, merged 192f9db (on the merge: desktop 544 passed, lint 0 errors, build ok). Not checked in the real app: single-file Save As, Open folder and delete buttons, a real set-aside file, the shell acting on the run flag. Polish: the verdict line and the first 'Before you share' item repeat each other. Engine follow-ups given to E2

## Wave 4

- I Names back from AI: DONE, merged (on the merge: desktop 749 passed, lint clean, build ok). Driven in the real app by the stream with a real key file. Limits: sentence-starting unbracketed 'Parent said' not reported; `(Student)`/`{Student}`/escaped-underscore labels not handled. Polish: the sidebar still shows the document steps on this page. Needs a break-it review (rule 63)
- J Speed: DOING (includes `scripts/bench.py` and per-page progress callback)
- K Australian identifiers: DONE, merged 4b68b65 + label line (on the merge: pytest passed, verify_e2e passed, --leak exit 1). CI on 4a3fb67: Windows, macOS and desktop all green

## Finish

- GitHub on db04b0b: Tests green on Mac, Windows and desktop; the real app driven on Mac and Windows with no faults.
- Final review, screens (Sonnet, fresh): DONE. Three real faults and six small ones fixed in b3245bb. Left: a cancelled run's list of written files is lost if you press "change" and then go back (the old version did this too).
- Final review, engine and privacy (Opus, fresh): DONE. Seven real faults fixed. A second fresh reviewer then checked those fixes three times and found faults in them, all fixed. An automatic security check read each commit as well. Left alone: see DECISIONS, "Final engine review".
- Full regression on the final code (4a1eb20): DONE. Tests run 51897353541 and app drive 51897353514 green on Mac and Windows.
- Final report: DONE, REPORT.md
- After screenshots: DONE, from the real app on 7ee3ba7. Scores: in REPORT.md
- Not tested: the app updating itself on quit, real scans, a screen reader

## Stretch

- S1 tests for untested pages: DONE, every page has tests (checked by name search)
- S2 diagnostics export: covered by what exists, see DECISIONS
- S3 privacy statement: DONE, a Privacy tab in About (f489e05). Licence notices wait on Dave's licence choice
- S4 one import style: NOT done, see DECISIONS
- S5 LibreOffice batch conversion: NOT done, see DECISIONS
- S6 README: DONE, wording and pictures
