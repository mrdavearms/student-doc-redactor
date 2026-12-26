# Bulk Redaction Tool: reference

Moved word for word from the repo-level CLAUDE.md in December 2026. Read it when you need the
key-files map, the dependency list or the known-gaps history.

### Key Files

| File | Purpose |
|------|---------|
| `src/core/pii_orchestrator.py` | **Main detection entry point** — merges all engines |
| `src/core/pii_detector.py` | Regex engine + `PIIMatch` dataclass definition |
| `src/core/presidio_recognizers.py` | 6 custom Australian Presidio recognizers |
| `src/core/nickname_map.py` | Curated ~100-entry Australian nickname dictionary with reverse lookup |
| `src/core/case_rules.py` | **The one case rule** for matching a PII string — `case_mode`, `case_allows` (rules 7, 7a) |
| `src/core/common_words.py` | ~10,000 ordinary English words for rule 7a — a `.py` module because only `*.py` under `src/` ships |
| `src/core/redactor.py` | **Dual-path redaction** (text-layer + OCR image), widget deletion, metadata stripping |
| `src/core/pseudonym_map.py` | De-identify mode: privacy-safe labels, roles, person-identity merge rules |
| `src/core/role_suggester.py` | Proposes a person's role from surrounding text, with quotable evidence |
| `src/core/text_deidentifier.py` | De-identify mode: single-pass label replacement + exact/fuzzy verification |
| `src/core/text_pdf.py` | Paste pathway: renders blackout output as a PDF via a per-render sentinel (rule #62) |
| `src/core/text_extractor.py` | Text + OCR extraction from PDFs; decides whether a page was read in full (rule #97) |
| `src/core/case_rules.py` | How a text matches case (rule #7a) and the one pattern for a name (rule #96) |
| `src/core/number_forms.py` | The same for numbers, in any spacing |
| `src/core/document_text.py` | Hidden and look-alike characters, dealt with once for every stage |
| `src/core/filename_pii.py` | Names in file names (rule #95) |
| `src/core/form_fields.py` | What form fields hold |
| `src/core/role_labels.py` | Which words may stand in a label, and which are form labels |
| `src/services/unchecked.py` | "Not fully checked" and "look at the pictures" wording |
| `src/services/output_names.py` | Output file names, and whether a file changed since its scan (rule #93) |
| `src/services/earlier_outputs.py` | Older copies left in the output folder (rule #94) |
| `backend/run_state.py`, `backend/parent_watch.py` | One run at a time; the engine stops when the app is gone (rule #92) |
| `scripts/app_drive.mjs`, `scripts/app_drive_files.py` | Uses the packaged app on GitHub and checks what it wrote |
| `src/core/document_converter.py` | LibreOffice Word → PDF conversion |
| `src/core/binary_resolver.py` | Cross-platform Tesseract/LibreOffice path resolution |
| `src/core/logger.py` | Audit log generation and save |
| `src/services/conversion_service.py` | Framework-agnostic conversion business logic |
| `src/services/detection_service.py` | Framework-agnostic PII detection business logic |
| `src/services/redaction_service.py` | Framework-agnostic redaction orchestration + custom output path |
| `src/services/deidentification_service.py` | De-identify orchestration, key file, label-only audit log |
| `src/services/text_cleanup_service.py` | Paste pathway: blackout/de-identify over a string, nothing touches disk |
| `backend/main.py` | FastAPI API layer + server-side detection cache |
| `backend/schemas.py` | Pydantic request/response models |
| `desktop/electron/main.cjs` | Electron main process — spawns backend, creates window |
| `desktop/electron/navigation.cjs` | Pure navigation allow-list used by `main.cjs` to deny `window.open` and off-app navigation — extracted so it is unit-testable |
| `desktop/electron/menu.cjs` | Application menu template per platform — see rule #75 |
| `desktop/electron/macUpdate.cjs` | Pure logic for the macOS self-updater — asset choice, download URL, "can we self-update?" checks, and the swap-script text. Unit-tested |
| `desktop/electron/macUpdateInstaller.cjs` | I/O half of the macOS self-updater — download + SHA-512 check, mount the dmg, stage the new `.app` beside the old one |
| `desktop/electron/startupRescue.cjs` | What to show when the engine fails to start — offers a newer release, and tells a port clash from a broken engine (rule #80) |
| `constraints-desktop.txt` | Exact versions of every package in the bundled Python — rule #81 |
| `desktop/electron/preload.cjs` | Electron preload — exposes `selectFolder`, `openExternal` to renderer |
| `desktop/src/App.tsx` | React entry point, screen router |
| `desktop/src/store.ts` | Zustand store — single source of truth for UI state |
| `desktop/src/api.ts` | HTTP client for all backend endpoints |
| `desktop/src/components/Layout.tsx` | Main layout with sidebar + animated page transitions |
| `desktop/src/components/Sidebar.tsx` | Step indicator, logo, walkthrough trigger, About modal |
| `desktop/src/components/Walkthrough.tsx` | 4-step first-run onboarding modal |
| `desktop/src/components/HelpTip.tsx` | Reusable `?` icon popover for contextual help |
| `desktop/src/components/AboutModal.tsx` | 3-tab About dialog (About, How to Use, Features) |
| `desktop/src/components/PreviewSection.tsx` | Before/after PDF preview (split view, on-demand fetch) |
| `desktop/src/components/DocumentCard.tsx` | Expandable per-document summary card for completion screen |
| `desktop/src/components/RedactionProgress.tsx` | Animated progress bar + rotating witty teacher comments |
| `desktop/src/components/UpdateBanner.tsx` | Auto-update notification banner |
| `desktop/src/hooks/useUpdater.ts` | Custom hook for electron-updater integration |
| `desktop/src/hooks/useDetection.ts` | Fingerprint-aware detection, shared by `ConversionStatus` and `TextScan`. `abortDetection()` — not the hook's own `finally` — is what clears the loading overlay on a genuine cancel (see its own doc comment; a third caller needs the same contract) |
| `desktop/src/pages/ModeSelection.tsx` | Step 0 — choose redact or de-identify |
| `desktop/src/pages/PeopleReview.tsx` | "Who's who?" — confirm each person's role (de-identify only) |
| `desktop/src/pages/DeidentifyCompletion.tsx` | Completion screen for de-identify mode (leads with the key file) |
| `desktop/src/pages/NoPiiFound.tsx` | Shown when detection finds nothing — a branch off `document_review`, not a numbered step |
| `desktop/src/pages/TextScan.tsx` | Paste mode's step 2 — runs detection over `pastedText` via `useDetection` and navigates itself; replaces `conversion_status` |
| `desktop/src/pages/PasteCompletion.tsx` | Completion screen for the paste pathway — cleaned text and (de-identify only) the name key in separate boxes, separate Copy buttons (rule #63) |
| `desktop/src/components/ErrorBoundary.tsx` | Top-level React error boundary, wrapped around `<App/>` in `main.tsx` |
| `desktop/src/components/ErrorFallback.tsx` | What the boundary renders after a render crash |
| `desktop/src/components/UpdateCard.tsx` | Prominent update panel on the landing screen (the banner is used on every other screen) |
| `desktop/src/lib/faultReport.ts` | "Report this problem" → `mailto:` only, no telemetry. **A path root swallows the rest of the line** — file paths in this app contain student names, and a token-bounded (`\S+`) match stopped at the first space and left the surname behind. `errorLogPayload` runs the same sanitiser over what the error boundary writes to the local `error.log`, and `electron/errorLog.cjs` `appendBounded` caps each entry at 8 KB and rotates the file to `error.log.1` past 1 MB |
| `desktop/src/lib/peopleRoles.ts` | `effectiveRoleMap` — the role map a run actually uses; see rule #54b |
| `desktop/src/lib/documentSummary.ts` | Per-document selected-item counts for the completion cards, keyed by PATH — see rule #78 |
| `desktop/src/lib/reviewNavigation.ts` | `previousDocWithMatches` — null when no earlier document has anything to review, so the button is hidden rather than bouncing (rule #79) |
| `desktop/src/lib/failedDocuments.ts` | `allDocumentsFailed` / `failedDocumentsMessage` — the all-failed guard in `useDetection` (rule #77) |
| `desktop/src/components/FailedDocumentsNotice.tsx` | Red notice listing documents detection could not read; rendered on `document_review` AND `no_pii_found` |
| `desktop/src/lib/pasteResult.ts` | Module-level holder for the real-name half of a paste clean result (`holdSensitive`/`peekSensitive`/`clearSensitive`) — never the store, never React state; see rule #63 |
| `desktop/src/types.ts` | `Screen` type, `WorkflowMode`, `SCREENS` array, API response interfaces |

---

## Dependencies

### Python (two requirements files)

**`requirements-desktop.txt`** (what the app ships, installed with `constraints-desktop.txt`):
- `pymupdf` — PDF redaction (`import fitz`)
- `pytesseract` — OCR
- `Pillow` — Image handling for OCR verification
- `python-docx` — Word file handling
- `presidio-analyzer` — Microsoft NER framework
- `spacy` — NLP backend for Presidio
- `fastapi` + `uvicorn[standard]` — API layer

**`requirements.txt`** (development): everything above, plus `pytest` and `httpx`.

### Desktop (package.json)
- `react` + `react-dom` — UI framework
- `zustand` — State management
- `framer-motion` — Animations (page transitions, micro-interactions)
- `lucide-react` — Icons
- `electron` — Desktop shell
- `electron-updater` — In-app auto-update system
- `vite` + `@tailwindcss/vite` — Build tooling + Tailwind v4

### External (installed via Homebrew)
- `LibreOffice` — Word → PDF conversion (`soffice` binary)
- `tesseract` — OCR engine

### Models (downloaded separately)
- `en_core_web_lg` — spaCy large English model (`python -m spacy download en_core_web_lg`)

---

## What's Next / Known Gaps

- **Code signing**: Mac DMG ad-hoc signed (not notarised — and see the `mac.identity: "-"` note under CI/CD; v1.6.1–v1.7.0 accidentally shipped with no ad-hoc signature at all); Windows `.exe` unsigned → first-launch OS warnings (release-notes template + README explain the bypass for both platforms). **Consequence:** the *install-time* warning remains on both platforms. It no longer affects updating — macOS self-updates without a signature as of v1.7.0 (see Auto-Update), and that path deliberately avoids Gatekeeper by downloading the update itself. Signing would still be worth buying purely to remove the first-launch warning for new users. Windows signing note: Azure Trusted Signing (cheapest) is **not available in Australia** (US/CA/EU/UK only); the AU path is a traditional OV cert on a hardware token/HSM, and EV no longer bypasses SmartScreen (changed 2024).
- **Desktop UX polish**: COMPLETED (March 2026). Walkthrough, tooltips, before/after preview, witty progress comments, custom output path, typographic logo.
- **Windows**: SUPPORTED as of v1.1.0. NSIS installer built via CI. Bundled Python + Tesseract. LibreOffice prompted on first run via Setup screen.
- **Linux**: Not supported. No current plans.
- **Auto-update**: Implemented via `electron-updater`. Checks on launch + manual "Check for Updates" in About modal. Uses `latest.yml`/`latest-mac.yml` from GitHub Releases.
- **Setup screen**: First-run LibreOffice + NER detection (`desktop/src/pages/Setup.tsx`). Shows download link, "Check Again", and "Skip for now". NER failure is now a blocking error.
- **Fuzzy name matching**: Nickname matching is now implemented via `nickname_map.py`. True fuzzy/edit-distance matching remains a future feature.
- **spaCy mislabels professions as `NRP (NER)`**: "Paediatrician", "Psychologist" etc. are detected as nationality/religious/political-group entities and so are offered for removal. Harmless in redact mode (a black box over a job title), but in de-identify mode removing the job title costs the AI real context while gaining no privacy — the role label already conveys it. The review screen lets the user deselect them. Not worked around, because changing detection would affect the shipped redact pathway too.
- **Non-student nicknames aren't tracked**: `include_nicknames=True` is only passed for the student (`pseudonym_map.py`), so `sanitise_custom_role` would not catch a custom role spelling out a *colleague's* nickname ("Genny" for Genevieve). Low likelihood for job titles; documented rather than silently assumed away.
- **GLiNER removed** (March 2026): GLiNER and PyTorch removed for bundle simplification. Two-engine architecture: regex + Presidio/spaCy.
- **Batch processing** (multiple students at once): Not implemented.
- **OCR redaction quality**: Depends entirely on scan quality. Low-DPI or blurry scans may cause missed words.
- **`docs/legacy/`**: Contains 6 legacy markdown files moved from root during cleanup. Outdated — README.md is the authoritative user documentation.
- **`docs/plans/`**: Contains implementation plans from each development phase. Reference only.
- **Dependency advisories**: Counts go stale: on 25 December 2026 `npm audit` reported **18** (2 moderate in shipped dependencies), so run it rather than trusting a number here. History: on 24 October 2026 (v1.9.5) both audits were taken to **0**: Electron 43.8.1 → **43.8.3** (backported Chromium/V8/PDFium security fixes), `npm audit fix` (vite 7.3.7 and build-time brace-expansion, follow-redirects, zod), and vitest 3 → **5** (no config change). The bundled Python went to 0 pip-audit advisories at the same time — see rule #81's pins. After `npm install electron@…`, check `node_modules/electron/dist/version` exists: npm's install-script approval left the Electron binary undownloaded once, fixed with `node node_modules/electron/install.js`. On 20 October 2026 the count had drifted from 0 to 26 against an unchanged lockfile. Electron 43.3.0 → **43.8.1** (four shipped advisories, fixed in the same major) and a plain `npm audit fix` (which also lifted electron-updater's js-yaml to 4.3.2 and electron-builder to 26.17.0; the signature was re-checked) left **12, all build- or test-time**: electron-builder's download helpers, whose only offered "fix" is a downgrade to 26.5.0, and vitest/tinypool, which needs vitest 5. Neither ships. Before that, `npm audit` was at **0 vulnerabilities** as of 11 August 2026. The last one — `electron` GHSA-9f4c-93c8-jc8g — was closed by moving the runtime 40.10.6 → **43.3.0** per `docs/plans/2026-08-08-electron-major-upgrade.md`, which is now done and records what was verified. The advisory was never exploitable here (no iframes/webview, local-file loading only, `contextIsolation` on, popups and off-app navigation already denied); the real driver was that Electron 40 is off the supported line and receives no Chromium fixes. **Still do NOT run `npm audit fix --force`** — it makes runtime-major decisions as a side effect with no test pass.

  Triage rule for this repo, because most advisories here are noise: `dependencies` in `desktop/package.json` ship, and so does **electron** (a devDependency only by convention — electron-builder bundles the runtime). Everything reached solely through `electron-builder`, `@electron/get`, vite or tailwind is **build-time only and never enters the `.dmg`/`.exe`**. The August sweep was 14 Dependabot alerts of which 12 were build-time; check the dependency path before treating a number as urgent.

  Also note `npm audit`'s count moves on its own as new advisories are published — 13 of those 14 appeared in the fortnight after the July pass, against an unchanged lockfile. A jump in the count does not imply anyone changed a dependency.

  History: the July pass cleared js-yaml, tar, shell-quote, brace-expansion and the vitest 2→3 bump. The August pass bumped `electron-updater` 6.8.3→6.8.9 (pulling `builder-util-runtime` 9.5.1→9.7.0, the one **shipped** high of the batch), and `npm audit fix` moved app-builder-lib, nanoid, postcss, undici and brace-expansion. esbuild's GHSA-g7r4-m6w7-qqqr was cleared **downward** — the vulnerable range is `>= 0.27.3, < 0.28.1`, so npm stepped to 0.27.2 rather than to the vite-8 cascade. That means the old "esbuild is unfixable without vite 8" note no longer applies, but the underlying constraint still does: vite 8 remains outside the peer range of `@vitejs/plugin-react`, `@tailwindcss/vite` and vitest 3.

---
