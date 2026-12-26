# CLAUDE.md for the Python engine (src/core, src/services)

Moved word for word from the repo-level CLAUDE.md in December 2026. Claude Code loads this file
when it works on files in this folder. Rule numbers are the repo-wide ones that code comments
cite ("rule #55"); the repo-level CLAUDE.md has an index of which file holds each rule.

### Detection Pipeline

The entry point for all PII detection is `PIIOrchestrator`, not `PIIDetector` directly. Screens always use the orchestrator.

```
PIIOrchestrator
├── PIIDetector          (regex — always runs, user-entered names + structured PII)
├── Presidio + spaCy     (NER-primary — discovers names, generates variations)
│     ↓
│   For each PERSON entity → generate_name_variations() → search text
│     ↓
  _deduplicate()         (same text + page + line → keep highest confidence)
      ↓
  List[PIIMatch]         (sorted by confidence desc)
```

Both engines produce `PIIMatch` objects. The orchestrator merges and deduplicates by `(text.lower(), page_num, line_num)`. NER is the primary name discovery engine — when it finds a name like "Sarah Williams", it generates variations ("Sarah", "Williams", "S. Williams") and searches for those too.

### Redaction Pipeline

`redactor.py` handles the actual redaction. It uses **dual paths** based on page type:

```
redact_pdf(input_pdf, output_pdf, redaction_items)
│
├── For each page:
│   ├── _is_image_only_page(page)?
│   │   ├── YES → _redact_ocr_page(page, items)    # PIL ImageDraw path
│   │   └── NO  → _redact_text_search(page, text)  # PyMuPDF annotation path
│   │             + page.apply_redactions(images=PDF_REDACT_IMAGE_PIXELS)
│   │             + _blank_image_band(page, rects)     # wider image-only PIXELS pass (rule 11a)
│   │
│   └── _delete_pii_widgets(page, redacted_texts)   # AcroForm cleanup (always)
│
├── Stage 4: _redact_signature_images(page)          # Heuristic sig detection (ALL pages)
├── _strip_metadata(doc)                             # Author, XMP, embedded files
└── doc.save(output_pdf)
```

The service layer (`src/services/redaction_service.py`) orchestrates this and handles filename redaction, OCR warnings, custom output paths, and audit log entries.

### 93. A file is run only as it was scanned

`DetectionService` stores a SHA-256 of each PDF in `text_data['source_digest']`, taken before reading. Both services compare it at the run (`src/services/output_names.py`) and refuse a file whose contents changed, because nobody reviewed what was added. The rest of the folder goes on. Contents, not dates: OneDrive changes a date alone. Pinned by `tests/test_review_fixes.py`.

### 94. Nothing in the output folder is ever deleted or taken for this run's result

- `folder_action="overwrite"` keeps the folder and what is in it.
- Older files under a name this run could have used are reported (`earlier_outputs.py`), never removed.
- A redacted copy is `.CHECKING.UNVERIFIED.pdf` until every check has passed, so a crash cannot leave an unchecked file with a trusted name.
- Long stems are cut by `fit_stem` in both services, always the same way. The de-identify log's own name is never given to a copy.

### 95. Names in file names: strip, then ask again

`strip_names_from_filename` removes names; `holds_name` then says whether one may be left, in any case and run together ("willsmithreport"). A de-identified file that fails it is called by a number in the shareable log (rule 46). Redact only warns, through `name_may_be_in_file_name`.

### 96. One pattern for a name: `case_rules.name_pattern`

Detection (`pii_detector.name_hits`), removal and every check (`redactor._name_spans`) and replacement (`text_deidentifier._pattern_for`) build their pattern for a text there. Never write another one: a stage that accepts a form the others do not either misses a name or sets a correct file aside.

A name of three or more letters is also found with a digit touching it ("Quill7B"), cut by a hyphen at a line end, and with its letters spaced out ("Q u i l l"). Shorter names, and texts holding a digit, match only as written. An email address (anything with an @) is also found cut anywhere, with or without a hyphen, and with spaces beside the @. Detection reads text through `document_text.for_detection`, so a name with something unseen inside it (a soft hyphen, a zero-width space) is offered, as removal and the checks already saw it. When the page has another form, detection offers the name itself, not the cut form.

What no stage can decide is reported, not guessed: `redactor.may_be_spelt_out` ("A N N B", or "Zo" and "rro" in two boxes) makes a document "not fully checked", and sets `check_by_eye` for pasted text. It names no name, because the de-identify log must not hold one.

### 97. A page counts as read only when everything on it was

`TextExtractor._all_read` decides. A page, or a picture over half of a page, where OCR was sure of fewer than half the letters is "not fully checked": that is how an upside-down scan is caught. Upside-down pages are reported, never read, because the checks read upright only. Reading them needs detection, removal and both picture checks changed together.

Highlights, sticky notes, text boxes, and plain lines, boxes, underlines and strikeouts are read (`note_texts`) and go into `image_text` (rule 76), so they do not flag a page. Any other kind, such as a stamp or a pen stroke, does: it can draw words.

Every scan, and every picture bigger than a logo, gets one "Look at the pictures on page N" line (`unchecked.picture_note`). It does not make a document "not fully checked": a warning on every page would soon be ignored.

### 1. `navigate_to()` must NEVER be inside a `with st.spinner():` block (Streamlit only)

*Retired: the Streamlit app was removed in December 2026. Kept so the rule numbers stay put.*

`navigate_to()` calls `st.rerun()`, which raises `RerunException`. If called inside a `with st.spinner()` context manager, the `__exit__` never runs cleanly. Always structure like this:

```python
# CORRECT
if st.button("Continue"):
    with st.spinner("Processing..."):
        do_the_work()
    session_state.navigate_to('next_screen')  # OUTSIDE the spinner

# WRONG — will cause issues
if st.button("Continue"):
    with st.spinner("Processing..."):
        do_the_work()
        session_state.navigate_to('next_screen')  # inside spinner = bad
```

### 2. `PIIMatch.confidence` is a float (0.0–1.0), not a string

It was previously `'high'`/`'medium'`/`'low'`. There is a `confidence_label` property on `PIIMatch` that maps to those strings for display. Don't revert to string confidence values.

```python
match.confidence        # float: 0.95, 0.65, etc.
match.confidence_label  # property: 'high' | 'medium' | 'low'
```

### 3. `PIIMatch` has a `source` field

Values in practice: `'regex'`, `'presidio'`, and `'manual'` (user-added during document review — see rule #31). The docstring on the dataclass still lists `'gliner'` from before that engine was removed (see Known Gaps) — no code path emits it anymore. Used by the orchestrator for deduplication logic. Don't remove it.

### 4. Medicare detection requires 'medicare' in the same line

`_detect_medicare()` returns early if `'medicare' not in line.lower()`. This is intentional — prevents false positives from any 10-digit number sequence. Don't remove this guard.

### 5. DOB detection requires a label on the same line

`_detect_dob()` only fires if a DOB label (DOB, Date of Birth, Born, etc.) appears on the same line as the date. Standalone dates are not flagged. Intentional. The Presidio `DateOfBirthRecognizer` follows the same per-LINE rule — it used to test the whole page for a label and then flag every date on it, so every assessment and review date on a report's front page became `[Date of birth]`. Both label lists are whole-word (`\bBorn\b`): "Osborne", "stubborn" and "Dobson" are not labels.

### 6. Student ID requires 3+ digits (not 1+)

`STUDENT_ID_PATTERN = r'\b[A-Z]{3}\d{3,}\b'` — the `{3,}` is deliberate. `FEN12` should NOT match. `FEN123` should. Don't change to `\d+`.

### 8. Presidio is an optional dependency (but required in bundled app)

`_init_presidio()` catches all exceptions and sets the analyzer to `None` unless `require_ner=True`. Without `require_ner`, detection degrades to regex only. The bundled desktop app passes `require_ner=True` — if Presidio/spaCy fails to load, it raises `RuntimeError` and the Setup screen shows a blocking error.

### 10. Metadata stripping happens inside `redact_pdf()`

`_strip_metadata()` is called inside `redact_pdf()` before `doc.save()`. It nulls the whole `/Info` dictionary (`set_metadata({})`, so custom keys like `/StudentName` go too), the document XMP, and embedded files, then `_strip_hidden_carriers()` nulls every page's `/Thumb`, `/Metadata` and `/PieceInfo`, every image's `/Metadata`, and the catalog's `/PieceInfo`. Note that `doc.save()` (MuPDF 1.27.2) then writes no trailer `/Info` at all, but puts a non-standard `/Info << /Producer (MuPDF 1.27.2) >>` inside the catalog; PDF readers ignore it, but `verify_no_hidden_residue` checks it with the same rules as a trailer `/Info`. It always runs — not optional. Page-level file-attachment, sound, movie, rich-media, 3D and screen annotations (`_EMBEDDING_ANNOT_TYPES`) are deleted outright in `_delete_pii_annotations`, on every page.

### 11. OCR pages ARE automatically redacted via `_redact_ocr_page()`

Image-only pages (detected by `_is_image_only_page()`: no text words, but images present) are redacted using a completely different code path from text-layer pages:

```python
# Text-layer pages (rule 14):
page.add_redact_annot(rect)
page.apply_redactions(images=fitz.PDF_REDACT_IMAGE_PIXELS)
_blank_image_band(page, rects)  # second, wider image-only PIXELS pass (rule 11a)

# Image-only pages:
_redact_ocr_page(page, items)  # renders → OCR → PIL ImageDraw → replace page
```

The OCR redaction pipeline:
1. `page.get_pixmap(matrix=fitz.Matrix(300/72, 300/72))` — render at 300 DPI
2. `pytesseract.image_to_data()` — OCR with bounding boxes
3. Compare each OCR word against PII using cleaned matching
4. `ImageDraw.rectangle()` — draw filled black rectangles on PIL image
5. Replace page content: `page.clean_contents()` → clear content streams → `page.insert_image()`

OCR warnings are **informational**: they do not flag the document in the audit log. A covered word counts as removing an item only when it holds the item's own words, or is a near miss that is no other ticked word (`_may_be`): "Smith" covered is no sign that "Smyth" was found.

### 11a. A selected text is redacted on EVERY page, not only where it was detected

Detection is per page, and NER can tag "P. Raman" on page 2 while missing "Ms Priya Raman" on page 1. Verification (rightly) checks the whole document, so the per-page redaction that `redact_pdf` used to do left the name readable on page 1 and quarantined the file as UNVERIFIED — "0 of 1 documents redacted" with no way to succeed short of adding the item by hand. `redact_pdf` now searches every unique selected text on every text-layer page, and passes the full document-level item list to `_redact_ocr_page` (it always did to `_redact_embedded_images`). bbox-anchored items are still applied on their own page. Once the user has said a string is PII, it is PII wherever it appears. De-identification always worked document-wide, through the pseudonym map.

Two more things in the same area: `_is_whole_word_match` accepts punctuation on BOTH sides of the word (PyMuPDF's word list keeps the quotes, so `("Joe")` is one word — a `startswith` check never matched it), and `_pad_redaction_rect` pads a search rect sideways but pulls it IN vertically. `search_for` returns the font's full line box, which at single spacing already overlaps the lines above and below; the old 1pt padding in every direction deleted letters from neighbouring lines. Header/footer zones on a text-layer page are multiplied by `page.derotation_matrix`: annotation rects are unrotated coordinates, `page.rect` is the displayed page, and on a `/Rotate 90` scan the unconverted zones blanked two vertical stripes of body text.

**A second pass blanks a wider band of image pixels.** Pulling the box in vertically protects neighbouring lines, but on a searchable scan the printed glyphs are often taller than the invisible OCR text box, so their tops and tails stayed in the scan and the residue verifier quarantined the file. After the first `apply_redactions`, `_blank_image_band` re-applies every redaction rect widened by `_widen_for_image` (`IMAGE_BLANK_VPAD_RATIO = 0.2` of the box height above AND below, `IMAGE_BLANK_HPAD_PT = 2.0` each side) with `fill=None`, `text=PDF_REDACT_TEXT_NONE` and `graphics=PDF_REDACT_LINE_ART_NONE`: image pixels only, so no extra black box and no letters lost from neighbouring lines. It runs only when an image's placement rect intersects a redaction, so an ordinary text page gets exactly one `apply_redactions` and is unchanged. The ratio was 0.5 until review: on a real single-spaced scan (12pt text, 13.8pt pitch) that took a sixth of the ink off the line above and Tesseract misread both neighbour lines; 0.2 removes the name's descenders and leaves neighbours at about 99% of their ink (`TestSingleSpacedScan`). Limit: it widens by fixed amounts. A drawn name more than 1.4 times the padded box's height, or more than 2pt past each end of its hidden text, still leaves glyph pixels, and `verify_no_hidden_residue` remains the backstop that quarantines a legible leftover.

### 12. Every embedded image is OCR-scanned for PII (Stage 2)

After per-page redaction, `_redact_embedded_images()` runs on **every page of the document** with the full document-level redaction item list (not just pages that had detections). Pages already processed by `_redact_ocr_page()` are skipped (their pixels were just OCR'd at 300 DPI), OCR results are cached per image xref for the run, and `_check_tesseract()` is memoised on the instance — without those three mitigations a 50-page scanned report costs ~65s. It extracts each embedded image via `doc.extract_image(xref)`, OCRs it with pytesseract, blacks out PII matches in the image pixels using PIL, and replaces the original via `page.replace_image(xref, stream=png_bytes)`. This catches PII in email screenshots, scanned documents, and even small logos. No image is too small to scan — there is no size threshold.

**Since v1.9.4 detection OCRs the same images** (rule #76), so a name that exists only inside a pasted screenshot is offered on the review screen. Stage 2 only ever blacked out SELECTED items, so before that nothing in a picture on a text-layer page was removed unless the same string also appeared in the text layer.

### 13. OCR word-matching logic is shared via `_match_and_redact_ocr_words()`

Both `_redact_ocr_page()` (full-page image-only OCR) and `_redact_embedded_images()` (per-image OCR) use the same matching helper. Any change to matching rules (possessives, punctuation, email substring, etc.) must be made in `_match_and_redact_ocr_words()` to affect both paths.

### 15. OCR word matching has two modes — cleaned and exact

In `_redact_ocr_page()`, OCR words are matched against PII using:

```python
# Cleaned match (for names — strips punctuation, handles possessives):
ocr_clean = re.sub(r"[^\w'\u2019]", '', ocr_lower)
if ocr_clean == pii_lower or ocr_clean == pii_lower + "'s" or ocr_clean == pii_lower + "\u2019s":

# Exact substring match (for emails/URLs — preserves special chars):
if not pii_lower.isalpha() and pii_lower in ocr_lower:
```

The `not pii_lower.isalpha()` guard prevents the substring match from firing for plain-name PII like "Joe" — otherwise "Joe" would match inside "joe@email.com" as a separate hit, causing double-counting.

### 16. Page content replacement in PyMuPDF requires clearing content streams

When replacing a page's visual content (for OCR redaction), you can't just insert an image — the old content streams must be cleared first:

```python
page.clean_contents()  # Consolidates content streams
doc = page.parent
for xref in page.get_contents():
    doc.update_stream(xref, b"")  # Clear each content stream
doc.xref_set_key(page.xref, "Resources", "<<>>")  # fresh, page-owned resources
page.insert_image(page.rect, stream=img_bytes, overlay=True)
```

Both rebuild sites call `PDFRedactor._replace_page_with_image()`. The fresh `/Resources` line stops the original scan staying referenced (and so saved) in the output; it replaces the page's own dictionary rather than editing it, because pages can share one. Checked October 2026: `save(clean=True)` already dropped the unreferenced scan, so this makes the result independent of that library default (`TestPageReplacement`).

**Do NOT use `page._cleanContents()`** — this private API does not exist in current PyMuPDF versions. The public `page.clean_contents()` plus content stream clearing handles the same job.

### 17. Form widget (AcroForm) deletion runs after text/OCR redaction

`_delete_pii_widgets()` iterates over `page.widgets()` and deletes any widget whose field value matches redacted PII text. This runs AFTER text-layer or OCR redaction, as a separate pass. It catches PII stored in interactive form fields that are invisible to `page.search_for()`. After deleting a widget it walks the widget's `/Parent` chain and nulls `/V` and `/DV` on any ancestor field whose value matches, since a kid inherits its value from the parent and deleting the kid alone leaves it in the file.

### 18. Filename PII redaction is handled by the service layer

`redaction_service.py` checks if the student name appears in document filenames. If found, the PII is removed from the output filename. This logic is in the service layer, not in `redactor.py`.

Filename matching stays case-insensitive for names that are also ordinary words (rule 7a's stated exception): "young william report.pdf" still loses "young".

### 19. Organisation names generate word-level variations

`PIIDetector._detect_organisation_names()` splits each org name into words and flags matches ≥3 chars. Common English words (`the`, `school`, `centre`, `clinic`, etc.) are excluded via `GENERIC_ORG_WORDS`. The code also runs a secondary filter against `_CONTEXTUAL_NAME_EXCLUDE` (the same list shared with name detection). Both lists must be checked if modifying exclusion logic. The full org name is matched first (longest match first, like student names). Category: `"Organisation name"`, confidence: `0.95`.

### 20. Header/footer zone redaction ("Stage 0") blanks regions before PII redaction

When `redact_header_footer=True`, `_redact_zones()` runs before any PII redaction. It blanks the top 12% (`HEADER_ZONE_RATIO = 0.12`) and bottom 8% (`FOOTER_ZONE_RATIO = 0.08`) of every page. Text-layer pages use `add_redact_annot()` + `apply_redactions()`; image-only pages use PIL `ImageDraw.rectangle()`. This removes school letterheads, addresses, and logos without needing to detect them as named PII.

### 21. Signature detection ("Stage 4") runs on ALL pages after PII redaction

`_redact_signature_images(page)` iterates every embedded image on every page and applies a four-gate heuristic via `_is_likely_signature()`:

1. **Aspect ratio** > 2.0 (signatures are wide and thin)
2. **Page width** < 250pt (rejects banners/letterheads)
3. **Pixel dimensions**: width > 50px AND height < 200px (rejects icons and full-page scans)
4. **Ink ratio** < 30% (signatures are mostly white space; photos have high ink)

Ink ratio is computed by converting to grayscale and counting pixels below a darkness threshold (< 128). Matching images are replaced with solid black PNGs via `page.replace_image(xref, stream=...)`.

Stage 4 runs on ALL pages, not just pages with detected PII — signatures often appear on pages with no other flagged content. The class-level threshold constants (`SIGNATURE_MIN_ASPECT`, `SIGNATURE_MAX_RECT_WIDTH`, etc.) can be tuned without changing the method logic.

### 22. `_is_whole_word_match()` uses the verifier's word breaks

The short-word guard (texts ≤6 chars, and common-word names at any length, rule 7a) searches each PyMuPDF word for the needle with the same boundaries `_pii_visible_in_text` uses: anything that is not a letter or digit is a word break, and an optional `'s` may follow.

```python
r"(?<![a-zA-Z0-9])" + re.escape(needle) + r"(?:'s)?(?![a-zA-Z0-9])"
```

That covers possessives, surrounding punctuation and quotes (`("Joe")`, `Joe's,`), and hyphenated words. PyMuPDF splits words on whitespace only, so a heading gives the single word "LONG-TERM". The old fullmatch on the whole word left the surname Long readable there while the verifier saw it, and the document quarantined itself (three of ten synthetic reports did, in shipped v1.9.4). "Belong" still does not match "Long".

### 32. Fuzzy OCR matching only applies to alphabetic words of 5+ characters

`_fuzzy_word_match()` in `redactor.py` (used by the shared `_match_and_redact_ocr_words()`, so it covers both `_redact_ocr_page()` and `_redact_embedded_images()`) tolerates single-character OCR misreads via Levenshtein distance — but only for alphabetic PII of 5+ characters (`pii_lower.isalpha()` guard, same one used elsewhere to keep fuzzing away from emails/URLs). Distance tolerance is 1 for 5-7 letter words, 2 for 8+. Words under 5 letters, and any non-alphabetic PII, require an exact match — fuzzing short words risks blacking out unrelated text (e.g. "And" for "Ann").

### 33. The street-only Address pattern uses two street-type classes

Unambiguous nouns (`Street`, `Road`, `Lane`…) match freely; abbreviations and words that are also common English nouns (`St`, `Dr`, `Court`, `Place`, `Rise`, `Way`, `Close`, `Grove`) must be followed by a comma, full stop, or end-of-line. Merging them back into one list re-introduces false positives on report language such as '2 Specialists Dr Jones' and '12 Point Rise in reading fluency' — which the Accept-All path would redact without the teacher noticing.

### 34. Never filter NER name variations through `_CONTEXTUAL_NAME_EXCLUDE`

That set contains real given names (Bob, Sue, Max, Pat, Ray, Ted, Penny…) because it filters keyword-adjacent noise in `_detect_contextual_names`. Using it on variations stops a parent referred to by first name only from being redacted. `pii_orchestrator._NAME_TITLES` exists for the honorific-filtering job; keep the two separate.

### 36. Cooperative redaction cancel

`POST /api/redact/cancel` flips `_redaction_control['cancel_requested']`; `RedactionService.execute(should_cancel=...)` checks it between documents, sets `RedactionResults.cancelled`, and marks the audit log via `logger.set_cancelled()`. The frontend does NOT abort the redact request on cancel — it keeps it alive and reads accurate partial results from the response, including `quarantine_path` for `.UNVERIFIED.pdf` files (which have no `output_path`).

### 37. spaCy loads once per process

`_get_shared_nlp_engine()` in `pii_orchestrator.py` caches the NLP engine module-level (thread-locked). Never construct `NlpEngineProvider` per request — it costs ~0.6s each time. The `AnalyzerEngine` itself stays per-orchestrator (~0.01s) because `StudentNameRecognizer` is parameterised per run.

### 39. `custom_output_filename` is honoured for one document only

*A file that appears after the Save As dialog closed is not replaced: only one the user was asked about is.*

The Save As dialog (file mode) names a single file. `RedactionService.execute()` ignores `custom_output_filename` unless `len(request.documents) == 1` — several documents would all collide on the one name. `_sanitise_output_filename()` strips any directory component (so a crafted name can't write outside the chosen folder) and forces a `.pdf` suffix.

An explicit filename also **skips the collision counter** — the native Save dialog has already asked the user about replacing an existing file. Without an override, the existing PII-stripping (`strip_pii_from_filename`) and `_2`/`_3` collision suffixes apply exactly as before.

**The output must never be the source document.** The Save As dialog opens in the source document's own folder, so the original is one click away, and redacting in place cannot work: PyMuPDF raises `save to original must be incremental`, and `redact_pdf()`'s failure cleanup would then `unlink()` what is actually the user's only unredacted copy. `_process_document()` refuses via `is_same_file()` before any file operation; `redact_pdf()` additionally never unlinks a path equal to its input; and `FinalConfirmation.handleSaveAs` rejects the choice in the UI. Do not remove any of the three — `is_same_file()` uses `os.path.samefile` so it catches the case-insensitive-filesystem variants (`Report.pdf` vs `report.pdf`) that a string compare misses.

`desktop/src/lib/filename.ts` only *suggests* the name that pre-fills the dialog; the backend stays authoritative for the default name.

### 44. Two names are the same person only by full name, never by a shared token

Reports routinely name classmates and siblings. The naive merge rule ("this name shares a variation with someone known, so it's them") folds classmate "Billy Chen" into student "Billy Bob" because both yield the variation "Billy". That is not a privacy failure but a **meaning** failure: the AI reading the output would attribute one child's behaviour to another.

`PseudonymMap.register_person()` merges only when the full names match or one full name appears in the other's `generate_name_variations()` output (so "S. Williams" is "Sarah Williams"). Shared tokens then resolve separately: a surname claimed by every claimant → `[Family name]`; a given name → the highest-priority claimant (Student > Parent > Family member > Person > Organisation). A discovered person outranks an organisation on purpose: "Smith Family Practice" plus "Dr Jane Smith" must leave the bare "Smith" as the doctor, not `[Organisation]` — it was the other way round until September 2026. Both are recorded in the key file's ambiguity notes.

### 45. De-identify verification adds a fuzzy pass on OCR text — as a WARNING

In redaction a garbled OCR word only means a black box lands slightly off. In de-identify mode the OCR text **is** the deliverable, so "Bil1y" would ship readable. `fuzzy_leftovers()` re-checks OCR-sourced pages using `redactor.fuzzy_word_match` — the same rule as rule #32, lifted to module level precisely so the thresholds are stated once.

Its hits go into `leftover_name_warnings` (shown on the completion screen), **not** into quarantine. Ordinary words sit one letter from common first names — "than"/Ethan, "grade"/Grace, "names"/James, "carry"/Harry, "peer"/Peter — so quarantining on a fuzzy hit set aside most scanned reports whose output was in fact clean. The pass also skips generic organisation and street words (`_FUZZY_GENERIC_TOKENS`: "Kew Primary School" must not flag every later "school") and exact single-token hits (whole-value visibility is `verify_deidentified`'s job). Exact leftovers still quarantine.

Both verifiers strip the inserted labels first (`strip_labels`). Without that, a person genuinely named "Person" would see `[Person 1]` reported as their name still being visible and quarantine a correctly processed file.

`text_deidentifier._pattern_for` and `redactor._pii_visible_in_text` both build on `case_rules.name_pattern` (rule 96), so the verifier cannot flag text the replacer never had a chance to match.

### 47. Not every NER "person" is a person

PDF extraction hands NER run-together spans (`"Billy Bob        Date of Birth"`) and form labels (`"Email"`). Registering those as people invented bogus `[Person N]` key entries and — worse — gave the student *two different labels in one document*, because the long span won longest-first replacement.

`clean_person_name()` rejects candidates with digits, >4 tokens, non-alphabetic tokens, or any token in `_NOT_A_PERSON_TOKEN` (a set chosen to avoid plausible Australian surnames), and strips leading honorifics so "Ms Williams" merges with "Sarah Williams" instead of becoming a second teacher. A rejected span still gets replaced — `label_for()` falls back to `_label_from_contained()`, resolving it to the longest real name inside it, so the student stays `[Student]` on that line.

### 48. A merge in `register_person` must write the new surface form back

Deciding two names are the same person is only half the job. The merge branch used to `return owner.label` without recording the candidate's variations, so the merge was forgotten immediately: registering "S. Williams" then "Sarah Williams" merged correctly, but "Sarah W." was then unrecognised and minted a **second** `[Person N]` for the same human — two labels in the output and two rows in the key file, which is precisely the meaning failure rule #44 exists to prevent.

The branch now claims any genuinely new form for the merged owner and rebuilds. It claims **only forms nobody else already owns**: re-claiming a shared token would flip `_rebuild`'s all-surnames test and silently turn `[Family name]` back into `[Student]`. It also upgrades the owner's display name to the fullest written form (`_name_fullness`), so the key file says "Sarah Williams" rather than whichever abbreviation happened to appear first.

### 49. Output formatting: substitute and verify BEFORE decorating

Native pages are rebuilt from line geometry (`_format_native_page`): wrapped prose reflows into paragraphs, lines sharing a row become table cells, header/footer lines are dropped by POSITION (never by string — string matching deleted body lines that merely repeated a letterhead line). Cells are assembled with `_CELL_SEP` (U+2028 — whitespace to the regex engine) and only decorated into `" | "` AFTER replacement and verification have run. Decorating first lets a multi-word PII value straddle a cell join where neither the replace pass nor the symmetric verify pass can bridge it — a silent false pass. AcroForm widget values are re-appended after the rebuild (they live outside the content stream); any formatting failure falls back to the cached raw text.

### 51. Roles are PROPOSED, never assumed

The tool cannot know whether "Sarah Williams" is a classroom teacher or a speech pathologist, and getting it wrong is worse than leaving it vague: `[Teacher 1]` over a paediatrician's advice invites an AI to reason about it as classroom observation. `role_suggester.suggest_role()` therefore returns a role **and the phrase that suggested it**, and never emits `likely` without a quotable keyword. No evidence, or two roles tied, ⇒ `unknown` ⇒ `[Other person]` ⇒ the user is asked. `'guardian'` sits under both `parent` and `carer` deliberately so it ties. The bare word `'student'` is deliberately NOT a keyword — it is near-ubiquitous and almost always means the report's subject, who is excluded from the screen.

### 52. Custom role text is the one place rule #42 can be bypassed

A user-typed role goes straight into a label, so "Billy's mum" would smuggle a real name past the no-names invariant. `PseudonymMap.sanitise_custom_role()` rejects text containing ANY owner's variation — student, parents, family, other discovered people **and organisations** — using `redactor._pii_visible_in_text` so it inherits the whole-word semantics ("Ann" inside "Annual" is not a match) rather than re-deriving them. Rejected text falls back to `[Other person]`.

### 53. Role numbering is keyed on the rendered stem, across built-in AND custom roles

`_assign_role_labels()` buckets owners by their final bracket text, not by role key. Bucketing per key would let two people who both typed "Speech pathologist" — or one assigned `[Health professional]` while another typed that exact text — emit identical bare labels and become indistinguishable in the output: the rule #44 meaning failure, user-induced. Numbering appears only when 2+ owners share a stem, so one teacher is `[Teacher]` and three are `[Teacher 1..3]`. Reassigning one person can therefore renumber others — which is why `/api/deidentify/labels` returns the whole set and the UI re-renders every card.

`_rebuild()` runs `_assign_role_labels()` and `_resolve_shared_tokens()` as two separate passes on purpose: role numbering must not be able to corrupt the priority logic that rule #44's identity resolution depends on.

### 59. `register_person` assigns a ROLE KEY, never a rendered label

It used to pass `f'[Person {n}]'` into `_add_person`'s **role** parameter. The label came out right only because `_Owner.stem` does `ROLE_LABELS.get(self.role, ROLE_LABELS[DEFAULT_ROLE])` and silently fell back — the right answer for the wrong reason, while an invalid role key leaked out through `/api/deidentify/people` as `"role": "[Person 1]"`. Anything that later validates or switches on `role` would have broken on it.

It passes `DEFAULT_ROLE` and returns `owner.label` (set by `_rebuild()`) rather than reconstructing a string. There is no `[Person N]` label scheme any more — unclassified people render as `[Other person]`, numbered by rule #53 when several share the stem.

### 62. The blackout PDF must never rely on the U+2588 glyph

PyMuPDF's built-in base-14 fonts are Latin-1 only. `fitz.Font('helv').has_glyph(0x2588)` returns 0, so writing block characters into a textbox extracts back as `??????` — wrong output, not an error.

`src/core/text_pdf.py`'s `render()` lays out a Latin-1 **sentinel** instead and removes it with `add_redact_annot(fill=(0,0,0))` + `apply_redactions()`, which paints the box and deletes the sentinel text in one step. The PII was never placed in the PDF, so there is nothing under the boxes either way.

**The sentinel is chosen per render, never hard-coded.** `search_for()` cannot tell our sentinel from the same characters in the user's own text: `~` is a real candidate, so a report containing "Cost ~5 dollars" would have the tilde blacked out too if the sentinel were fixed to it. `choose_sentinel()` returns the first candidate absent from the cleaned text, falling back to the literal marker `[REMOVED]` — and even that marker grows a numeric suffix if the user's own writing happens to quote it verbatim.

### 65. Folder scanning matches on `suffix.lower()`, never `glob('*.pdf')`

pathlib globbing is case-SENSITIVE on macOS and case-INSENSITIVE on Windows
(ntpath normcases the pattern), so `glob('*.pdf')` gave the two shipping
platforms different answers for the same folder. School photocopiers routinely
emit uppercase names (`SKMBT_C25016.PDF`). An all-uppercase folder at least
showed "No files available for processing"; a MIXED folder silently processed
four of five documents and said nothing about the fifth.

`process_folder` uses `iterdir()` + `suffix.lower()`, which is what
`/api/file/validate` already did — the two input modes now agree. `is_file()`
keeps the `redacted/` and `deidentified/` output folders out of the scan, so
don't switch it to `rglob`. Entries are sorted so document order does not
depend on directory order.

### 67. Quarantine uses `os.replace`, and a file that fails verification never keeps its name

*Since December 2026 the copy also starts under a checking name and gets the trusted one last: rule 94.*

`Path.rename` raises `FileExistsError` on Windows when the target exists, and it
DOES exist the second time a document fails verification — the first run renamed
its output to `.UNVERIFIED.pdf`, so the second run gets the plain name back and
collides. With the old `except Exception: pass`, that left a file whose OCR
verification found PII still visible sitting there named `_redacted.pdf`:
indistinguishable from a clean one, and matching `/api/cleanup`'s
`*_redacted.pdf` pattern. POSIX rename replaces silently, so macOS could never
show it.

`os.replace` overwrites on both platforms. If the move still fails the file is
deleted — better no output than one whose name lies about it — and if the delete
fails too the audit log names it. Never restore a bare `pass` here.

`verify_redaction_ocr` releases its PDF handle in `finally` for the same reason:
it was closed on the success path only, and on Windows an open handle locks the
file the caller is about to move.


### 70. Output names are claimed per RUN, not just checked with `.exists()`

A document that fails verification never leaves its output under the plain
name — redact renames it to `.UNVERIFIED.pdf`, de-identify never writes the
`_deidentified.txt` at all. So `.exists()` sees nothing, and the NEXT document
whose name strips to the same stem takes the same name and overwrites the first
one's quarantined file. Two documents in, one file on disk, both results
pointing at it, no warning — the same silent loss as rule #67, by a different
route, and on macOS too.

Reproduce with two sources that strip to one stem: `Billy Bob Report.pdf` and
`Sarah Bob Report.pdf` both become `Report` once the student and parent names
are removed.

`execute()` therefore keeps a `claimed_names` set and passes it to
`_process_document`, on BOTH services. Per **run** is the load-bearing part: a
fresh set each time means re-running the same document still overwrites its own
quarantine rather than accumulating `_2`, `_3`, `_4` copies.

### 76. Images on text-layer pages are OCR'd for DETECTION, into a SEPARATE field

A screenshot of an email pasted into a report carries names, phone numbers and email addresses the text layer never sees. Until v1.9.4 the extractor only OCR'd image-ONLY pages, so nothing inside a picture on an ordinary page was offered, and Stage 2 (rule #12) never removed it. `TextExtractor._ocr_embedded_images()` now OCRs every embedded image on a native page — the same source pixels Stage 2 reads, so what detection offers is what redaction can find — cached per xref for the document (`_image_ocr_cache`, reset in `extract_text_from_pdf`; a Word-converted PDF references one logo from every page).

The text goes into `page_data['image_text']`, **not appended to `page_data['text']`**, and only `DetectionService.detect_all` reads it. Two reasons. The de-identified output is rebuilt from line geometry (rule #49) and falls back to the cached `text` on any formatting failure; position-less OCR noise from a photo must never reach that file through the fallback. And `/api/text/detect`, the paste pathway, never has the field — so consumers must `.get('image_text', '')`. De-identify already warns "N pictures were not included in the text output" via `_count_embedded_images`; that stays true and needs no new wording. Verification is unaffected either way: a string absent from the output cannot fail "still visible", and there is no zero-replacement failure.

Cost, measured on Apple Silicon: 30 pages with a logo on every page and one screenshot per file went from 0.1s to 1.8s (3.1s without the cache); a page-sized photo is ~2s. Windows laptops are slower. Tests: `tests/test_image_ocr_detection.py` (mocked `text_extractor.pytesseract.image_to_data`, plus one real-Tesseract end-to-end that detects, redacts and OCR-verifies a pasted screenshot).

### 77. One unreadable document must not abort detection, and must never be silent

`DetectionService.detect_all` used to raise on the first document that failed to extract, so one damaged PDF stopped every other document in the folder. It now catches per document and records `(path, reason)` in `DetectionResults.failed_documents`; `documents` holds ONLY the scanned ones. `/api/pii/detect` passes the list through as `failed_documents: [{path, filename, reason}]` (schema default `[]`, so the paste endpoint needs no change).

The renderer shows it in `FailedDocumentsNotice` on BOTH `document_review` and `no_pii_found` — the second because a run where every readable document is clean lands there, and "your folder appears clean" above a silently dropped file is the exact lie this rule exists to prevent. When NOTHING was scanned, `useDetection` sets an error and returns `'failed'` instead of navigating (`allDocumentsFailed`), so the wizard stays on the conversion screen. Failed documents are never sent to redact: `FinalConfirmation` builds the request from `detectionResults.documents`. The extraction error string maps to a friendly message in `errorMessage.ts` because the raw one contains the file path, which contains the student's name.

### 78. `document_name` is not unique; key completion cards on `source_path`

`Report.docx` converts to `<temp>/001/Report.pdf` (rule #66), so it and a native `Report.pdf` in the same folder share a `document_name`, and `Completion.tsx` keyed its cards, category counts and before/after previews on the filename — one card, one preview, for two documents. `DocumentResult.source_path` (dataclass → `DocumentResultResponse` → `types.ts`) carries the input path the request named, and everything on the completion screen keys on it (`lib/documentSummary.ts`). `DeidentifyDocumentResult` has no such field; `DeidentifyCompletion` only lists names in text and does not key cards.

### 79. LibreOffice runs with a PRIVATE profile, and the failure message is never empty

Without `-env:UserInstallation`, `soffice --headless` hands the job to any LibreOffice window the user has open and exits with whatever that window did. Investigated on LibreOffice 26.8 (24 Sep 2026): a good document still converts that way — the feared "exit 0, no PDF, reported as success" does NOT happen, because `convert_to_pdf` already checks `output_file.exists()`. What does happen: a damaged file exits 0 with no PDF and **no error text at all**, so the user saw "Conversion failed:" and nothing after it. `_profile_dir()` under the existing `_temp_root()` gives the job its own process, which reports its own error (rc 1, "source file could not be loaded"); the `as_uri()` form is what soffice wants on both platforms. An empty message still falls back to a sentence. `tests/test_document_converter.py` mocks `document_converter.subprocess.run` and asserts both. The profile is created once per backend process, so the first conversion of a session is the only one that pays for it.

Also from the same session, too small for their own rule: `previousDocWithMatches` (`lib/reviewNavigation.ts`) returns null when no earlier document has matches and the review screen hides Previous — the old "one step back" fallback was immediately bounced forward by the auto-skip effect, remounting and wiping the manual-item form. And `App.tsx` renders the layout with a "Starting up…" placeholder rather than `null` until `/api/dependencies/check` answers; a blank window for the seconds the language model takes to load read as a crash.

---

### 82. LibreOffice opens Word files with a LOCKED profile: no macros, no active content, no remote links

The Word files come from outside the school, and a fresh LibreOffice profile has the defaults chosen for a person opening their own files: macros at medium security, OLE and DDE allowed, linked pictures and remote templates kept as links. The app's promise is that nothing leaves the machine, so a hostile `.docx` must not be able to make the conversion fetch a URL or run code.

`_profile_dir()` (rule #79's private profile) now calls `_write_locked_profile()`, which writes `<profile>/user/registrymodifications.xcu` before EVERY `soffice` call, not once: rewriting a few hundred bytes is cheaper than trusting LibreOffice left the file alone. The five settings, with paths taken from the installed schema (`main.xcd`):
- `/org.openoffice.Office.Common/Security/Scripting/DisableMacrosExecution` = `true`
- `/org.openoffice.Office.Common/Security/Scripting/MacroSecurityLevel` = `3` (very high; ignored while the first is true)
- `/org.openoffice.Office.Common/Security/Scripting/BlockUntrustedRefererLinks` = `true` (the profile has no trusted locations, so every document's links are blocked)
- `/org.openoffice.Office.Common/Security/Scripting/DisableActiveContent` = `true` (OLE objects and DDE)
- `/org.openoffice.Office.Writer/Content/Update/Link` = `0`, the value LibreOffice's source code documents as "never" (`LinkUpdateMode`: NEVER=0, MANUAL=1, AUTOMATIC=2). The schema gives no numeric mapping, and it cannot be observed in headless conversion: on LibreOffice 26.8 a section linked to a local file kept its cached text with this set to 0, 1 or 2, and even with the document's own `LinkUpdateMode` set to "always". `test_writer_link_never_does_not_update_linked_section` guards that the locked profile keeps the cached text.

Measured on LibreOffice 26.8 (25 Oct 2026): a `.docx` with an externally linked picture (`r:link`, `TargetMode="External"`) and a remote attached template made NO request during headless conversion even before this change, and not with Writer link update set to "always" either; LibreOffice keeps the link in the document but does not fetch it. So the lock is defence in depth for other versions and link types, not a fix for an observed leak. `tests/test_document_converter.py::test_no_remote_fetch_from_linked_image` is the guard: real LibreOffice converts that synthetic file with the "remote" URLs pointing at a listener on `127.0.0.1`, asserts the listener saw nothing, and checks the PDF still holds the text. It is skipped when LibreOffice is not installed. `test_profile_written_before_conversion` checks the five values are on disk when `subprocess.run` is called.

## Detection Confidence Values (Regex Engine)

| Category | Confidence | Rationale |
|----------|-----------|-----------|
| Student name | 0.95 | High — word-boundary matched against known name |
| Phone number | 0.95 | High — structured Australian pattern |
| Email address | 0.95 | High — standard pattern |
| Address | 0.95 | High — requires state + postcode |
| Address (street-only, no state/postcode) | 0.65 | Medium — capitalised street name + street type, no state/postcode anchor |
| Medicare number | 0.95 | High — contextual guard required |
| Date of birth | 0.95 | High — label required |
| Student ID (surname match) | 0.95 | High — prefix matches student surname |
| Student ID (no surname match) | 0.65 | Medium — pattern only, prefix mismatch |
| Centrelink CRN | 0.65 | Medium — contextual guard, pattern is broad |
| Family/parent (contextual) | 0.65 | Medium — inferred from keyword proximity |
| Parent/family (user-provided) | 0.95 | High — user explicitly named them |
| Organisation name | 0.95 | High — user-provided, word-level matching with generic word filter |
| NDIS number | 0.90 | High — 9-digit with keyword guard |
| ABN | 0.90 | High — 11-digit with keyword guard |
| Passport number | 0.65 | Medium — letter+7 digits, keyword guard |
| Student name (nickname) | 0.75 | Medium — bidirectional nickname map |
| Person name (NER) | 0.90 | High — spaCy PERSON entity |
| Person name (NER variation) | 0.85 | High — variation of NER-discovered name |
| Cross-line DOB/Medicare | 0.90 | High — label on previous line |
| Cross-line contextual name | 0.60 | Medium — family keyword on previous line |

---

## LibreOffice Path Discovery

`document_converter.py` and `binary_resolver.py` check paths in order:
1. `which soffice` / `where soffice` (system PATH)
2. `/opt/homebrew/bin/soffice` (Apple Silicon Homebrew)
3. `/usr/local/bin/soffice` (Intel Mac Homebrew)
4. `/Applications/LibreOffice.app/Contents/MacOS/soffice` (Mac app bundle)
5. `C:\Program Files\LibreOffice\program\soffice.exe` (Windows default)
6. `C:\Program Files (x86)\LibreOffice\program\soffice.exe` (Windows 32-bit)

---
