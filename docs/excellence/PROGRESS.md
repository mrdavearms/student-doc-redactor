# Progress

Status words: TODO, DOING, DONE (with commit), BLOCKED (with evidence).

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

## RESTART NOTE (paused about 11:45 pm, 25 Dec 2026, on a request relayed from another session saying Dave was closing the Mac; check with Dave before resuming)
1. On `excellence/integration`, rerun: `venv/bin/python3.13 -m pytest tests/ -q -p no:cacheprovider`; `venv/bin/python3.13 scripts/verify_e2e.py` (exit 0) and `--leak` (exit 1); `cd desktop && npm test && npm run lint && npm run build`. If the desktop tests fail on "earlier copy" wording or the 409 message, that is E3a's reworded flag: fix `desktop/src/components/finishShareItems.tsx` line 24 and `desktop/src/lib/finishVerdict.ts` line 123 ("another file with a similar name").
2. Read the E3b agent's last report (it was told to commit work in progress as `wip(redact): ...`). Either resume it with a message or start a fresh Opus agent from that branch with the E3b brief (faults A-F in this session's transcript; summary under "E3b" above), plus: use `src/core/document_text.py`, add the separator before NFKC in `text_extractor.py` and `pii_detector._normalise_text`, report `name_may_be_in_file_name` for redact outputs, add the redact twin of `tests/test_hidden_characters_everywhere.py`.
   E3b's state at the pause (its last report): faults A-F and the wrapped-name security point are committed on `worktree-agent-a81ccd9cfabc7f3fa` (073ba70, feef824, ff639ed, 5183429, 78ce286, 5c94d33, a78180f), then `excellence/integration` merged in as 31345a0 with no conflicts. NOTHING has been run since that merge; before it, pytest showed 1614 passed and verify_e2e exit 0; `--leak` never run by it. Not started: the five follow-ups (use `document_text`, keeping its soft-hyphen-as-hyphen reading; separator before NFKC; `name_may_be_in_file_name`; redact twin of the hidden-character test; rerun reviewer scripts, whose `_verify` stand-ins in t4/t5/t6 need one more optional argument). No bench "after" run. It changed one existing test (`test_cleanup_api.py::test_a_crash_while_checking_leaves_a_file_cleanup_can_remove` now simulates a real kill): review it. New fields: per document `output_name_note`, `unmatched_selections`; per run `log_warning`, `leftover_unverified_files`; four mapping lines added in `backend/main.py`. New category "Person name (after a title)" needs a label in `desktop/src/lib/categories.ts`. Known gaps: name split by an ordinary hyphen at a line end; "Mr Minh Vo" offers only "Minh"; duplicate-row merging can still drop "LI" beside "Li" on one line. Rules to reword: 7, 9, 11, 12, 39, 67.
   Security check on E3b's fault F, received after the pause, NOT yet addressed: (a) `redaction_service.py`: an unmatched hand-added item is counted only when its nominal page is scanned or unread; count it whenever the document has any OCR-dependent page, unread page or embedded image, or the teacher named this document; mark "added to every document" explicitly with a flag, do not infer it. (b) `redactor.py`: `self._matched` is document-wide, so a match on one page hides a miss on another; track (page, key) and require a match on the page where detection reported the item.
3. Then: screens for new fields (`log_warning`, `leftover_unverified_files`, `unmatched_selections`, `name_may_be_in_file_name`, `source_size`/`source_mtime_ns` to reuse a review safely, 409 message); engine-side notes pass (root CLAUDE.md table for rules 84-91, src/, backend/, tests/ CLAUDE.md, README, docs/claude/reference.md; reword rules 7, 9, 42, 43, 45, 46, 50, 52, 66, 70, 71 as E3a listed); shell fix for the engine left running after a force-kill; then the Finish section of PLAN.md (full regression, drive the real app, packaged Mac build, final independent review and security review, after screenshots, stretch, six-part report).
4. Disk: about 11 GB free; 4.4 GB of test builds in scratchpad stream-b2 (delete is blocked by rule; Dave can remove it)., starts when J merges (owns redactor.py, redaction_service.py, pii_*): finding 2 (no text-layer check of the output in the service: combining-accent 'Zoë' and soft-hyphen names pass), 3 redact half ('Li' + 'LI'; sideways or pale 'MEI LI' passes with 'LI' visible), 7 (long file name aborts the run with 500; no per-document error guard; leftover .CHECKING.UNVERIFIED.pdf), 12 (file appearing under the final name is overwritten), 15 (unwritable log only gives log_path null), 16 (leftover working files never flagged); 'Mr Vo' not detected; Tesseract version time limits; shell: engine left running after a force-kill

## Wave 3

- G Review screen: DONE, merged 50007b0. Not driven inside the real Electron shell by the stream (ports busy); do in the finish pass. Engine issues it found: (1) 'Li' and 'LI' both selected: redact_pdf and deidentify_text dedupe by lowercase and act on the first only; (2) 'Mr Vo' not detected; (3) notes.docx conversion failed twice then worked. Open: 2,000-row test is load-sensitive; FinalConfirmation shows raw category 'Manual'; lib/reviewNavigation.ts unused
- H Finish screens: DONE, merged 192f9db (on the merge: desktop 544 passed, lint 0 errors, build ok). Not checked in the real app: single-file Save As, Open folder and delete buttons, a real set-aside file, the shell acting on the run flag. Polish: the verdict line and the first 'Before you share' item repeat each other. Engine follow-ups given to E2

## Wave 4

- I Names back from AI: DONE, merged (on the merge: desktop 749 passed, lint clean, build ok). Driven in the real app by the stream with a real key file. Limits: sentence-starting unbracketed 'Parent said' not reported; `(Student)`/`{Student}`/escaped-underscore labels not handled. Polish: the sidebar still shows the document steps on this page. Needs a break-it review (rule 63)
- J Speed: DOING (includes `scripts/bench.py` and per-page progress callback)
- K Australian identifiers: DONE, merged 4b68b65 + label line (on the merge: pytest passed, verify_e2e passed, --leak exit 1). CI on 4a3fb67: Windows, macOS and desktop all green

## Finish

- Full regression: TODO
- Mac test build, launch, signature: TODO
- Independent review and security review: TODO
- After screenshots and scores: TODO

## Stretch

- S1 to S6: TODO
