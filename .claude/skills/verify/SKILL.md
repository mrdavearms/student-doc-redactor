---
name: verify
description: End-to-end check of a Bulk Redaction Tool change on SYNTHETIC documents before saying it is done. Use after any change to detection, redaction, de-identification, verification, conversion, the backend endpoints or the renderer screens, and whenever Dave asks to verify, check or prove a change works. Runs the real backend over HTTP and checks the output with OCR, then drives the real app screens and screenshots them. Never report such a change as done without it. Never uses real student documents.
---

# Verify a change end to end

Unit tests check functions. The screen tests (`cd desktop && npm test`, jsdom with an axe scan) check what a screen says and does against a fake engine. Neither can see a name left readable in a real redacted PDF, or a screen that looks wrong. This skill checks both, on made-up documents, and reports only what it saw.

Never open, copy or use anything in `sample/`. It holds real student documents. Everything here is generated.

Everything runs locally. It costs nothing: no paid API, no GitHub Actions minutes.

## Which level to run

| Change touches | Run |
| --- | --- |
| `src/` (detection, redactor, verifiers, de-identify, conversion) or `backend/` | Level 1 |
| `desktop/src/` (screens, store, api.ts) | Level 2, plus Level 1 if it changes what is sent to the backend |
| `desktop/electron/` updater files | `cd desktop && npm run verify:mac-updater` (macOS, one network call) as well |
| `desktop/electron/`, signing, bundle scripts, `package.json` build config | Level 3 (release builds only; ask Dave first) |

## Level 1: the real backend on synthetic documents (about 1 minute)

```bash
venv/bin/python3.13 scripts/verify_e2e.py
```

It makes a temporary folder with a text-layer PDF, an image-only scan and (when LibreOffice is installed) a Word file. The made-up student is "Mei Li" (a two-letter surname, rule 7) and the parent is "Grace Young" (both everyday words, rule 7a). It starts uvicorn with a session token, as Electron does, and checks:

- a request without the token is refused with 401;
- conversion, detection, `/api/redact` and `/api/deidentify` succeed for every document;
- no page is reported unread, and no result is marked not fully checked or left over (a missing flag fails too);
- no name, phone or email is readable in any redacted PDF, by the text layer and by Tesseract OCR of each page at 300 DPI;
- the lowercase words "young" and "grace" survive (no over-redaction);
- no de-identified `.txt` holds a name; the key file sits beside the originals, outside the output folder (rule 43), has the expected name and says who the labels stand for; no output filename holds a name.

Exit codes: 0 passed, 1 a check failed (evidence folder printed and kept), 2 could not run.

**Prove the checks still bite** after changing the script itself, or once per session if in doubt:

```bash
venv/bin/python3.13 scripts/verify_e2e.py --leak
```

This unticks every student-name item, so it MUST exit 1 with "still shows ['Li', 'Mei']". If it passes, the checker is broken; say so and stop.

Add a document or a name to `build_folder` / `NAME_WORDS` when a change is about a case the default set does not cover (a hyphenated name, an apostrophe, a searchable scan). Keep the data made up.

## On GitHub first: the packaged app, used for you (about 15 minutes)

Nothing may open a window on Dave's Mac while Dave works (26 December 2026). That rules out Electron, and LibreOffice too, which macOS brings to the front even when it runs without a window. So push the branch and read the workflow "Use the real app" (`.github/workflows/app-drive.yml`): it builds the app for Mac and Windows, uses it on made-up documents, checks the outputs and photographs each screen. It runs on every push to `excellence/integration`; for another branch run it by hand from the Actions tab once it is on `main`.

`gh run download <id> -D <scratchpad folder>` fetches the screenshots: look at every one that the change touched. Add a step to `scripts/app_drive.mjs` when the change needs one. It covers Level 2 and the signature and launch in Level 3. Not covered: updating, a screen reader, real scans.

Level 1 without LibreOffice is `verify_e2e.py --no-word`. Do Levels 2 and 3 below on this Mac only when Dave has said that now is a good time.

## Level 2: the real app screens (about 5 minutes)

1. Start Vite, then Electron with a debug port, each in the background:

   ```bash
   cd desktop && npx vite --port 5173 --strictPort
   ```

   ```bash
   cd desktop && npx electron . --remote-debugging-port=9333 --disable-backgrounding-occluded-windows --disable-renderer-backgrounding
   ```

   Port 9222 is often Dave's Chrome, so use 9333. Always pass both `--disable-*backgrounding*` flags: without them an occluded window freezes every animation, and screenshots show half-faded screens that look like bugs but are not.
2. Make a synthetic folder in the scratchpad:

   ```bash
   venv/bin/python3.13 -c "import sys; sys.path.insert(0,'scripts'); import verify_e2e as v; from pathlib import Path; v.build_folder(Path('<scratchpad>/ui-docs'), False)"
   ```
3. Drive the app with `scripts/cdp.mjs` (commands: `text`, `shot <file>`, `click '<button text>'`, `type '<css selector>' '<text>'`, `eval '<js>'`, `size <w> <h>`). `click` takes the first enabled button, link or label containing the text. The usual redact path:
   - `click 'Redact documents'` (or `'De-identify for AI'`)
   - `type 'input[placeholder^="/Users"]' '<folder>'`, `type 'input[placeholder="e.g., John Smith"]' 'Mei Li'`, `type 'input[placeholder="Jane Smith, Robert Smith"]' 'Grace Young'`
   - `click 'Start Processing'`, then `click 'Find personal information'`
   - on the review screen, `click 'Next document'` until the button reads `Continue to summary`, then click that (`Skip to summary` jumps there). De-identify reads `Continue to who’s who` / `Skip to who’s who` (curly apostrophe), and the who's-who screen then has its own `Continue to summary`
   - `click 'Black out and save'` (de-identify: `'Replace names and save'`)
   - between steps, poll `text` for the next screen's heading rather than sleeping a fixed time.
4. Screenshot every screen the change touched (`shot`), then Read each PNG and look at it. For sidebar or layout changes, also check 900x600 (rule 74). A `size` set by `cdp.mjs` ends when that command ends, so a later `shot` is at the window's own size: set the size and take the screenshot over one DevTools connection, or say this was not checked.
5. If you clear `walkthrough_dismissed` to see the first-run walkthrough, read its value first and put it back afterwards: it is Dave's dev profile.
6. Stop Electron and Vite by their task ids, and confirm ports 8765, 5173 and 9333 are free.

## Level 3: a packaged build (release only, about 5 minutes, ask Dave first)

`cd desktop && npm run dist:mac -- --dir`, then `codesign -dv --verbose=2 "release/mac-arm64/Redaction Tool.app"` must show `Identifier=au.com.antigravity.redaction-tool` and `flags=0x10002(adhoc,runtime)`, then launch the built app once and confirm it reaches the mode screen. Only a launch catches a missing entitlement.

## Report

Report only what the tool output in this turn shows:

```
Verify, <date>, branch <branch> at <short sha>
Level 1: PASSED | FAILED (<checks that failed>) | STOPPED (<why>); --leak: exits 1 as expected
  <per document: items redacted, text layer and OCR result; de-identify labels>
Level 2: <screens visited>; <what each screenshot showed>; console errors: <none | list>
Not covered: <e.g. Windows, packaged build, a real scanned document>
Verdict: PASSED | FAILED | STOPPED
```

If the verdict is not PASSED, the change is not done. Say what failed and stop.
