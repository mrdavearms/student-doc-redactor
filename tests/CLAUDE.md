# CLAUDE.md for the Python test suite (tests/)

Moved word for word from the repo-level CLAUDE.md in December 2026. Claude Code loads this file
when it works on files in this folder. Rule numbers are the repo-wide ones that code comments
cite ("rule #55"); the repo-level CLAUDE.md has an index of which file holds each rule.

## Test Structure

```
tests/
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
├── test_filename_redaction.py        # PII removed from filenames, case-insensitive for common-word names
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
├── test_final_review.py             # faults the last review found: unseen characters, emails/phones/addresses cut over a line, link targets, unseen file parts, marks on a page
├── test_case_rules.py                # every detection site uses the shared case rule; case_mode / case_allows
├── test_backend_refusals.py          # Requests that must be refused with a clear answer, not half done or a crash
├── test_backend_run.py               # One run at a time, its progress, and what a run tells the audit logs about the files it never got to
├── test_conversion_truth.py          # The conversion step says what really happened to every entry in the folder: why a PDF could not be opened, and which files were not looked at
├── test_deidentify_file_names.py     # What a de-identify run writes: no name in a file name or in the shareable log, nobody else's file overwritten, and no output without its key
├── test_deidentify_readable_names.py # A selected name that a person could still read in a de-identified copy, because the PDF stores its letters differently from the way detection reports them
├── test_dependency_check.py          # The dependency check must answer even when Tesseract does not
├── test_earlier_outputs.py           # Older outputs in the folder a run writes to
├── test_filename_pii.py              # Names in OUTPUT FILE NAMES (rules 7, 18 and 46)
├── test_fine_images.py               # Stored images finer than the 300 DPI render (rule 9)
├── test_form_field_residue.py        # Names kept in PDF form fields (rule 17)
├── test_hidden_characters_everywhere.py# Every hidden character, at every place in a name, through the real run
├── test_no_network.py                # The engine must never touch the network
├── test_number_forms.py              # One number, however it is spaced
├── test_number_layouts.py            # Labelled student numbers in the layouts school forms use
├── test_ocr_timeouts.py              # No Tesseract call may hang a run, and a timeout is never a pass
├── test_parallel_ocr.py              # Pages are OCR'd several at a time
├── test_parent_watch.py              # The engine must not outlive the app that started it (backend/parent_watch.py)
├── test_preparations.py              # Two preparations at once, and starting over during one
├── test_redact_run_survives.py       # One document must never sink a redaction run, and a run must never replace or lose a file without saying so
├── test_redact_spellings.py          # "Li" and "LI" are two names, "Smith-Jones" and "Smith Jones" are one
├── test_redact_text_forms.py         # A selected name must go however the PDF stores it, and the finished file's own text is read again before it may be called redacted
├── test_redaction_log.py             # redaction_log.txt names every file that was not checked, and keeps the record of earlier runs
├── test_review_fixes.py              # Faults an independent review found around the files a run reads and writes
├── test_role_label_names.py          # Rule 42 for the one label a person types: a custom role must not carry a name, in any of the ways people write one (faults 9 and A of the December review)
├── test_rotated_scans.py             # Scanned pages with a /Rotate entry, as photocopiers write them
├── test_short_text_pages.py          # A page with only a few words of its own was handed to OCR and its own text thrown away
├── test_split_pictures.py            # A scan stored in strips can have a name cut across two of them
├── test_student_number.py            # Victorian Student Number: nine digits, found only when labelled
├── test_tesseract_hangs.py           # A Tesseract that starts and never answers must not stall a scan or a redaction for ever, and nothing it should have read may count as read
├── test_titled_names.py              # "Mr Vo" is somebody
├── test_unmatched_selections.py      # A selected item that redaction found nowhere is not a success
├── test_unread_pages.py              # A page nobody could read must never look like a page with nothing on it
├── test_verify_then_name.py          # A redacted PDF earns the name "_redacted.pdf" only by passing every verifier
├── test_name_edges.py                # rule 96: names touching digits, cut at a line end or spaced out, at every stage
├── test_look_yourself.py             # rule 97: the "look at the pictures" line, upside-down scans, notes, spelt-out names
├── test_paste_spelt_out.py           # the same warning for pasted text; "Parent/Guardian" is not an organisation
└── test_common_word_names.py         # rule 7a — word list pinning, detection, no-quarantine end to end (both pathways + paste), scanned-page note, review badge flag
```

Tests use `sys.path.insert` to locate `src/core/` modules — this is required because the test runner runs from the repo root, not from within `src/`.

**OCR redaction tests** (`test_ocr_redaction.py`) mock `pytesseract.image_to_data` to return controlled word bounding boxes, avoiding a hard dependency on Tesseract being installed in the test environment. They test the matching logic (cleaned vs exact, possessives, email/URL handling) and the page-type routing (text-layer vs OCR path).

Run a single test file: `venv/bin/python3.13 -m pytest tests/test_pii_detector.py -v`
Run with output: `venv/bin/python3.13 -m pytest tests/ -v -s`
Backend API tests use FastAPI's TestClient: `from fastapi.testclient import TestClient` — available in the existing venv, no extra install needed.

**Mocking PyMuPDF in tests:** patch `<module>.fitz.open` (e.g. `redactor.fitz.open`, `text_extractor.fitz.open`). The `/api/preview` endpoint uses a function-scoped `import fitz`, so patch the real `fitz` module — not `backend.main.fitz` (which doesn't exist until the function runs). `fitz.Document.is_closed` is handy for asserting handles are released.

---
