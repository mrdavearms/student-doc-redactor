# CLAUDE.md for the Python test suite (tests/)

Moved word for word from the repo-level CLAUDE.md in December 2026. Claude Code loads this file
when it works on files in this folder. Rule numbers are the repo-wide ones that code comments
cite ("rule #55"); the repo-level CLAUDE.md has an index of which file holds each rule.

## Test Structure

```
tests/                                # 986 tests total
├── test_pii_detector.py              # phone, email, address, Medicare, CRN, Student ID, DOB, NDIS, ABN, cross-line
├── test_pii_detector_names.py        # name variations, contextual detection, possessives, family, nicknames
├── test_pii_orchestrator.py          # orchestrator merge, dedup, NER-primary coordination, line-number resolution vs the old formula
├── test_presidio_recognizers.py      # 6 custom AU Presidio recognizer unit tests
├── test_redactor.py                  # text-layer redaction routing, possessive+punctuation, hyphenated words, common-word names, redact_pdf robustness
├── test_signature_detection.py       # heuristic signature detection (unit + integration)
├── test_ocr_redaction.py             # image-only page detection, OCR redaction, word matching, fuzzy OCR matching, common-word case rule
├── test_ocr_verification.py          # post-redaction OCR verification (300 DPI re-scan)
├── test_metadata_stripping.py        # PDF metadata removal (author, XMP, embedded files)
├── test_widget_redaction.py          # AcroForm widget deletion (incl. word-boundary match)
├── test_filename_redaction.py        # PII in filenames → [REDACTED] replacement, case-insensitive for common-word names
├── test_zone_redaction.py            # header/footer zone blanking (Stage 0)
├── test_manual_pii.py                # manual PII addition endpoint (validation, cache append, redact round-trip)
├── test_folder_endpoints.py          # /api/folder/validate and /process refuse relative paths and file paths
├── test_folder_scan.py               # case-insensitive folder scan, conversions stay out of the user's folder
├── test_quarantine.py                # failed-verification quarantine (os.replace), per-run name claiming, verify handle released
├── test_pseudonym_map.py             # label privacy invariant, person-identity merge, shared tokens, junk NER spans, valid role keys
├── test_text_deidentifier.py         # longest-first replacement, label re-match guard, exact + fuzzy verification, form-label skip, common-word names
├── test_text_pdf.py                  # blackout PDF rendering, per-render sentinel choice, pagination, metadata stripping
├── test_text_cleanup_service.py      # blackout/de-identify over a string, leftover checks, all_labels() strip-list
├── test_deidentification_service.py  # end-to-end text output, key file location, source-filename leaks, zones, cancel
├── test_backend_deidentify.py        # /api/deidentify contract, key file outside output, cache-miss 400
├── test_backend_paste.py             # /api/text/* contract, reserved-key rejection, ocr_pages empty, save endpoint, manual-PII round trip
├── test_output_read_api.py           # /api/output/read guards — *_deidentified.txt only, never .UNVERIFIED.txt or the key file
├── test_role_suggester.py            # role keywords, guardian ambiguity, no false positives
├── test_person_roles_api.py          # /people + /labels contracts, roles reaching output, renumbering
├── test_single_document.py           # single-file conversion, /api/file/* endpoints, custom output filename, save-over-source guard
├── test_cleanup_api.py               # cleanup path-traversal guards, .txt patterns, key file undeletable
├── test_session_state.py             # session state key initialisation
├── test_binary_resolver.py           # cross-platform Tesseract/LibreOffice path resolution
├── test_text_extractor.py            # coord extraction + /api/preview fitz handle closing
├── test_backend_detection_race.py    # overlapping scans: the newest-started detection wins the cache, an older one gets 409; discard supersedes an abandoned scan
├── test_backend_redact.py            # detect→redact selection, clean-500 error wrapping, OCR-warning response shape, source_path per document
├── test_detection_failures.py        # one unreadable document is reported, not raised; API failed_documents contract; paste list empty
├── test_image_ocr_detection.py       # image_text on native pages (mocked OCR, per-document xref cache), detection reads it, real-Tesseract end-to-end
├── test_document_converter.py        # -env:UserInstallation under the temp root, empty-message fallback, LibreOffice error passthrough, temp root from Electron, locked profile (rule 82) incl. real-LibreOffice no-network and linked-section checks
├── test_api_auth.py                  # API token middleware, CORS on 401, health HMAC identity proof
├── test_integration.py               # end-to-end redaction pipeline (links, bookmarks, structure)
├── test_adversarial.py               # unicode edge cases, boundary conditions
├── test_false_positives.py           # false-positive regression tests
├── test_redaction_residue.py        # name pixels blanked in stored scan images (rotated, shared images, header zone, wider image band), plus verify_no_hidden_residue — image bytes, properties, attachments, thumbnails, Tesseract missing
├── test_endpoint_narrowing.py       # token holder's reach — preflight bypass, folder open, relative paths, preview and detect only for prepared documents
├── test_security_fixtures.py        # the synthetic-PDF helpers in tests/security_fixtures.py
├── test_case_rules.py                # every detection site uses the shared case rule; case_mode / case_allows
└── test_common_word_names.py         # rule 7a — word list pinning, detection, no-quarantine end to end (both pathways + paste), scanned-page note, review badge flag
```

Tests use `sys.path.insert` to locate `src/core/` modules — this is required because the test runner runs from the repo root, not from within `src/`.

**OCR redaction tests** (`test_ocr_redaction.py`) mock `pytesseract.image_to_data` to return controlled word bounding boxes, avoiding a hard dependency on Tesseract being installed in the test environment. They test the matching logic (cleaned vs exact, possessives, email/URL handling) and the page-type routing (text-layer vs OCR path).

Run a single test file: `venv/bin/python3.13 -m pytest tests/test_pii_detector.py -v`
Run with output: `venv/bin/python3.13 -m pytest tests/ -v -s`
Backend API tests use FastAPI's TestClient: `from fastapi.testclient import TestClient` — available in the existing venv, no extra install needed.

**Mocking PyMuPDF in tests:** patch `<module>.fitz.open` (e.g. `redactor.fitz.open`, `text_extractor.fitz.open`). The `/api/preview` endpoint uses a function-scoped `import fitz`, so patch the real `fitz` module — not `backend.main.fitz` (which doesn't exist until the function runs). `fitz.Document.is_closed` is handy for asserting handles are released.

---
