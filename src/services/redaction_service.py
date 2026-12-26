"""
Redaction Service
Orchestrates the full redaction pipeline: folder setup, redaction, verification, logging.
Framework-agnostic — no Streamlit imports.
"""

import hashlib
import os
import re
import shutil
from dataclasses import dataclass, field
from functools import partial
from itertools import count
from pathlib import Path, PurePath
from typing import Dict, Iterator, List, Optional, Sequence, Set, Tuple, Union

from src.core.filename_pii import holds_name, strip_names_from_filename
from src.core.pseudonym_map import is_person_category
from src.core.pii_detector import PIIMatch
from src.core.redactor import (
    PDFRedactor,
    RedactionItem,
    folder_holds,
    is_same_file,
    match_key,
)
from src.core.logger import RedactionLogger, LogEntry
from src.services.earlier_outputs import EarlierOutputs, stale_warning
from src.services.unchecked import (
    UNPROCESSED_UNKNOWN_NAME, UNPROCESSED_UNKNOWN_REASON, picture_note, spelt_out_message,
    spelt_out_pages, unread_pages,
)
from case_rules import SCANNED_PAGE_NOTE, has_common_word_name  # bare: one copy of its per-request state

# The longest endings a generated stem and a finished name can be given.
_LONGEST_ENDING = len("_999_redacted.CHECKING_99.UNVERIFIED.pdf")
_LONGEST_CHECKING_ENDING = len(".CHECKING_99.UNVERIFIED.pdf")
# A copy still being checked, or left that way by a crash.
_CHECKING_NAME = re.compile(r".*\.CHECKING(_\d+)?\.UNVERIFIED\.pdf", re.IGNORECASE)


def _fit_stem(stem: str, folder: Path, ending: int = _LONGEST_ENDING,
              whole_path: bool = os.name == "nt") -> str:
    """
    `stem`, cut if the file system could not hold it with `ending` more
    characters. The same stem is always cut the same way, and a short code made
    from the whole of it keeps two long names that start alike apart.
    """
    room = 255 - ending               # bytes in one name
    if whole_path:                    # Windows also limits the path, to 259
        room = min(room, 259 - len(str(folder.absolute())) - 1 - ending)
    room = max(room, 20)
    data = os.fsencode(stem)
    if len(data) <= room:
        return stem
    kept = data[:room - 9].decode("utf-8", "ignore").rstrip(" ._-")
    return f"{kept}_{hashlib.sha256(data).hexdigest()[:8]}"


@dataclass
class RedactionRequest:
    """Everything needed to perform a redaction run"""
    folder_path: Path
    student_name: str
    documents: List[Path]
    # Per-document PII data: {doc_path: {'matches': [...], 'text_data': {...}}}
    detected_pii: Dict[Path, dict]
    # User selections: {f"{doc_path}_{match_idx}": True/False}
    user_selections: Dict[str, bool]
    # How to handle existing 'redacted' folder: 'overwrite' | 'new' | None (no existing)
    folder_action: Optional[str] = None
    # Optional user-chosen output folder (overrides default subfolder)
    custom_output_path: Optional[Path] = None
    # Optional user-chosen output filename. Single-document runs only — the
    # Save As dialog names one file, so it is ignored when several documents
    # are being redacted (they would all collide on the one name).
    custom_output_filename: Optional[str] = None
    parent_names: List[str] = field(default_factory=list)
    family_names: List[str] = field(default_factory=list)
    organisation_names: List[str] = field(default_factory=list)
    redact_header_footer: bool = False
    # Files that never reached this run, as (path or name, reason): failed
    # conversions, password-protected PDFs, documents detection could not read.
    # They go into the audit log only.
    unprocessed_files: List[Tuple[Union[str, Path], str]] = field(default_factory=list)
    # False when the caller cannot say which files were left out; the log
    # then says that instead of listing none.
    unprocessed_files_known: bool = True


@dataclass
class DocumentResult:
    """Result of redacting a single document"""
    document_name: str
    output_path: Optional[Path]
    success: bool
    items_redacted: int
    verification_failures: List[str] = field(default_factory=list)
    ocr_warnings: List[str] = field(default_factory=list)
    # Selected items on image-only (scanned) pages. Can be 0 while
    # ocr_warnings is not empty: the common-word note warns without one.
    ocr_item_count: int = 0
    error_message: Optional[str] = None
    quarantine_path: Optional[Path] = None
    # The input document this result is for. document_name alone is not
    # unique: Report.docx (converted to Report.pdf) and Report.pdf in one
    # folder share a name, so the UI keys on this instead.
    source_path: Optional[Path] = None
    # Pages (1-based) the scan could not read, so nothing on them was offered
    # for review. `success` still means "a verified file was written";
    # fully_successful is the one to call a clean result.
    unread_pages: List[int] = field(default_factory=list)
    not_fully_checked: bool = False
    # How many selected items nothing was removed for, though they were said to
    # be in the document. Any makes it not_fully_checked.
    unmatched_selections: int = 0
    # This document failed, and an older file this run did not write is still
    # in the output folder under a name the result could have had.
    stale_output_exists: bool = False
    stale_output_warning: Optional[str] = None

    # The document succeeded, and older copies of it that this run did not
    # write are in the output folder too. The name is the first of the names.
    earlier_output_names: List[str] = field(default_factory=list)
    # Set when the copy could not have the name it was going to get, because
    # another file took that name while the run was under way.
    output_name_note: Optional[str] = None
    # The name of the file written may still name somebody who was ticked, or
    # hold a ticked number. Only said: the file keeps its name.
    name_may_be_in_file_name: bool = False

    @property
    def earlier_output_exists(self) -> bool:
        return bool(self.earlier_output_names)

    @property
    def earlier_output_name(self) -> Optional[str]:
        return self.earlier_output_names[0] if self.earlier_output_names else None

    @property
    def fully_successful(self) -> bool:
        return self.success and not self.not_fully_checked


@dataclass
class RedactionResults:
    """Complete results from a redaction run"""
    redacted_folder: Path
    document_results: List[DocumentResult] = field(default_factory=list)
    log_content: str = ""
    log_path: Optional[Path] = None
    cancelled: bool = False
    # How many documents the run was asked to process. Set by execute() so a
    # cancelled run (which stops early and appends fewer document_results) still
    # reports the intended total, matching the audit log. None → fall back to
    # the processed count for callers that construct results directly.
    requested_document_count: Optional[int] = None
    # True when the output folder is, or contains, the folder holding the
    # originals and redaction_log.txt (which lists every removed name).
    output_folder_holds_originals: bool = False
    # Why there is no log file (log_path is None). The text is in log_content.
    log_warning: Optional[str] = None
    # Copies an earlier run left half checked in the output folder. Nobody
    # knows whether the names in them are gone. They are reported, not deleted.
    leftover_unverified_files: List[str] = field(default_factory=list)

    @property
    def total_documents(self) -> int:
        if self.requested_document_count is not None:
            return self.requested_document_count
        return len(self.document_results)

    @property
    def successfully_redacted(self) -> int:
        """Clean results only: a document with unread pages is not one."""
        return sum(1 for r in self.document_results if r.fully_successful)

    @property
    def verification_failures(self) -> List[Tuple[str, str]]:
        """All verification failures as (filename, message) tuples"""
        failures = []
        for r in self.document_results:
            for msg in r.verification_failures:
                failures.append((r.document_name, msg))
        return failures

    @property
    def ocr_warnings(self) -> List[Tuple[str, int]]:
        """Documents with OCR warnings, as (filename, items on scanned pages)."""
        warnings = []
        for r in self.document_results:
            if r.ocr_warnings:
                warnings.append((r.document_name, r.ocr_item_count))
        return warnings


class RedactionService:
    """Runs the full redaction pipeline on a set of documents."""

    def __init__(self):
        self._redactor = PDFRedactor()

    def execute(self, request: RedactionRequest, should_cancel=None,
                on_progress=None, on_output=None) -> RedactionResults:
        """
        Execute a full redaction run.

        Args:
            request: RedactionRequest with all inputs
            should_cancel: called between documents; True stops the run
            on_progress: called with (phase, document number from 1, page
                number from 1, page count); the page is None until known
            on_output: called with the path of each file this run writes

        Returns:
            RedactionResults with per-document outcomes and audit log
        """
        # 1. Prepare output folder
        redacted_folder = self._prepare_output_folder(
            request.folder_path, request.folder_action, request.custom_output_path
        )

        # 2. Initialise logger
        logger = RedactionLogger(request.folder_path, request.student_name)

        # 2b. How to take the names and ticked numbers out of an output filename
        # Everything ticked in the run: a file can be named after somebody who
        # is only in another one.
        ticked = [match for doc in request.documents
                  for i, match in enumerate(request.detected_pii.get(doc, {}).get('matches', []))
                  if request.user_selections.get(f"{doc}_{i}", False)]
        values = [m.text for m in ticked]
        people = [request.student_name, *request.parent_names, *request.family_names,
                  *request.organisation_names,
                  *(m.text for m in ticked if is_person_category(m.category))]
        by_hand = [m.text for m in ticked if getattr(m, 'source', '') == 'manual']

        def safe_stem(doc: Path) -> str:
            return _fit_stem(strip_names_from_filename(
                doc.stem, request.student_name, request.parent_names,
                request.family_names, request.organisation_names, values=values,
            ), redacted_folder)

        # 2c. Resolve a user-chosen output filename, if any. Only honoured for a
        # single document — see RedactionRequest.custom_output_filename.
        filename_override = None
        if request.custom_output_filename and len(request.documents) == 1:
            filename_override = self._sanitise_output_filename(
                request.custom_output_filename
            )

        # 3. Process each document
        results = RedactionResults(
            redacted_folder=redacted_folder,
            requested_document_count=len(request.documents),
        )

        # Output names claimed by earlier documents in THIS run. `.exists()`
        # alone is not enough: a document that fails verification has its output
        # renamed to .UNVERIFIED.pdf, so the plain name is free again and the
        # next document with the same stripped stem takes it — and then
        # overwrites the first document's quarantined file. Two different
        # documents, one file on disk, no warning. A fresh set per run means a
        # RE-run of the same document still overwrites its own quarantine
        # rather than accumulating copies.
        claimed_names: Set[str] = set()
        earlier = EarlierOutputs(redacted_folder, request.documents)
        results.leftover_unverified_files = sorted(
            p.name for p in redacted_folder.iterdir()
            if _CHECKING_NAME.fullmatch(p.name)
            and not any(is_same_file(p, d) for d in request.documents))

        for number, doc in enumerate(request.documents, start=1):
            # Cooperative cancel: the API layer flips a flag when the user
            # clicks Cancel; we stop cleanly between documents.
            if should_cancel is not None and should_cancel():
                results.cancelled = True
                break
            written: List[Path] = []

            def note_output(path: Path) -> None:
                written.append(path)
                if on_output:
                    on_output(path)

            try:
                doc_result = self._process_document(
                    doc=doc,
                    detected_pii=request.detected_pii,
                    user_selections=request.user_selections,
                    redacted_folder=redacted_folder,
                    logger=logger,
                    safe_stem=safe_stem(doc),
                    redact_header_footer=request.redact_header_footer,
                    output_filename_override=filename_override,
                    claimed_names=claimed_names,
                    source_documents=request.documents,
                    on_phase=(lambda phase, page=None, page_count=None, n=number:
                              on_progress(phase, n, page, page_count))
                    if on_progress else None,
                    on_output=note_output,
                )
            except Exception as e:  # one document must not sink the run
                doc_result = self._unexpected_failure(doc, e, written, logger)
            results.document_results.append(doc_result)
            if doc_result.output_path:
                doc_result.name_may_be_in_file_name = holds_name(
                    doc_result.output_path.stem.removesuffix("_redacted"), people, by_hand, values)
            try:
                self._note_earlier_outputs(
                    earlier.of(safe_stem(doc), "_redacted.pdf", filename_override),
                    doc, logger, doc_result)
            except Exception as e:
                logger.add_flagged_file(
                    doc.name, f"Could not look for older copies ({type(e).__name__})")

        # 4. Files that never got this far still belong in the record
        for file, reason in request.unprocessed_files:
            # One line each: LibreOffice's error text can run over several.
            logger.add_flagged_file(
                Path(file).name, f"NOT CHECKED: {' '.join(reason.split())}"
            )
        if not request.unprocessed_files_known:
            logger.add_flagged_file(
                UNPROCESSED_UNKNOWN_NAME, UNPROCESSED_UNKNOWN_REASON)

        results.output_folder_holds_originals = folder_holds(
            redacted_folder, request.folder_path
        )

        # 5. Finalise log
        logger.set_totals(
            len(request.documents),
            results.successfully_redacted,
        )
        if results.cancelled:
            logger.set_cancelled(True)
        results.log_content = logger.generate_log()
        try:
            results.log_path = logger.save_log()
        except Exception as e:
            # A read-only source folder (a network share, say) must not turn a
            # finished run — every redacted file already written — into
            # "Redaction failed". The log is still returned in log_content.
            results.log_path = None
            results.log_warning = (
                "The log of what was removed could not be saved beside your "
                f"documents ({type(e).__name__}). It is shown here only."
            )

        return results

    @staticmethod
    def _sanitise_output_filename(name: str) -> Optional[str]:
        """
        Reduce a user-supplied output filename to a bare, safe PDF filename.

        Strips any directory component (so a crafted name cannot write outside
        the chosen output folder) and forces a .pdf extension. Returns None if
        nothing usable is left, which falls back to the generated name.
        """
        bare = PurePath(name.replace("\\", "/")).name.strip()
        if not bare or bare in (".", ".."):
            return None
        if not bare.lower().endswith(".pdf"):
            bare += ".pdf"
        return bare

    def _prepare_output_folder(
        self, folder_path: Path, folder_action: Optional[str],
        custom_output_path: Optional[Path] = None,
    ) -> Path:
        """Create or resolve the output folder for redacted files."""
        # If user chose a custom output location, use that directly
        if custom_output_path:
            custom_output_path.mkdir(parents=True, exist_ok=True)
            return custom_output_path

        redacted_folder = folder_path / "redacted"

        if folder_action == "overwrite":
            if redacted_folder.exists():
                shutil.rmtree(redacted_folder)
            redacted_folder.mkdir()
        elif folder_action == "new":
            counter = 2
            while (folder_path / f"redacted_{counter}").exists():
                counter += 1
            redacted_folder = folder_path / f"redacted_{counter}"
            redacted_folder.mkdir()
        else:
            redacted_folder.mkdir(exist_ok=True)

        return redacted_folder

    def _process_document(
        self,
        doc: Path,
        detected_pii: Dict[Path, dict],
        user_selections: Dict[str, bool],
        redacted_folder: Path,
        logger: RedactionLogger,
        safe_stem: str = "document",
        redact_header_footer: bool = False,
        output_filename_override: Optional[str] = None,
        claimed_names: Optional[Set[str]] = None,
        source_documents: Sequence[Path] = (),
        on_phase=None,
        on_output=None,
    ) -> DocumentResult:
        """Process a single document: filter selections, redact, verify."""
        # Page reports are asked for only when someone is listening.
        pages_of = (lambda phase: partial(on_phase, phase)) if on_phase else (lambda phase: None)
        on_phase = on_phase or (lambda phase: None)
        on_output = on_output or (lambda path: None)
        doc_data = detected_pii.get(doc, {})
        matches = doc_data.get('matches', [])
        ocr_pages = doc_data.get('text_data', {}).get('ocr_pages', [])

        # Filter to user-selected matches
        selected_matches = []
        for idx, match in enumerate(matches):
            key = f"{doc}_{idx}"
            if user_selections.get(key, False):
                selected_matches.append(match)

        result = DocumentResult(
            document_name=doc.name,
            output_path=None,
            success=False,
            items_redacted=len(selected_matches),
            source_path=doc,
        )

        # A page nobody could read may hold a name nobody was shown.
        result.unread_pages = unread_pages(doc_data.get('text_data', {}))
        if result.unread_pages:
            result.not_fully_checked = True
            numbers = ", ".join(str(n) for n in result.unread_pages)
            plural = "s" if len(result.unread_pages) > 1 else ""
            message = (f"page{plural} {numbers} could not be read, so names there "
                       f"may not have been found. Check by eye before sharing.")
            logger.add_flagged_file(doc.name, f"NOT FULLY CHECKED: {message}")
            result.ocr_warnings.append(f"Not fully checked: {message}")

        spelt_out = spelt_out_pages(
            doc_data.get('text_data', {}), (m.text for m in selected_matches))
        if spelt_out:
            result.not_fully_checked = True
            message = spelt_out_message(spelt_out)
            logger.add_flagged_file(doc.name, f"NOT FULLY CHECKED: {message}")
            result.ocr_warnings.append(f"Not fully checked: {message}")

        # Also warn with no item on a scanned page: a lowercase misread of a
        # common-word name is exactly what detection skips (case_rules).
        common_word = bool(ocr_pages) and has_common_word_name(
            m.text for m in selected_matches)

        # Note OCR pages — these are redacted via image-level redaction
        # (PIL ImageDraw) rather than text-layer redaction, so flag for
        # awareness but do NOT skip them from redaction.
        ocr_item_count = sum(
            1 for m in selected_matches if m.page_num in ocr_pages
        )
        result.ocr_item_count = ocr_item_count
        look = picture_note(doc_data.get('text_data', {}))
        if ocr_item_count > 0 or common_word or look:
            if ocr_item_count > 0:
                warning_msg = (
                    f"Contains {ocr_item_count} item(s) on image-only (scanned) pages "
                    f"redacted via OCR — manual review recommended"
                )
            elif ocr_pages:
                warning_msg = "Contains image-only (scanned) pages — manual review recommended"
            else:
                warning_msg = ""
            if common_word:
                warning_msg += ". " + SCANNED_PAGE_NOTE
            if look:
                warning_msg += (" " if warning_msg.endswith(".") else ". ") + look
            result.ocr_warnings.append(warning_msg.removeprefix(". "))

        if output_filename_override:
            # The user named this file in a Save As dialog, which already asked
            # them about replacing an existing file — so no collision guard.
            output_filename = output_filename_override
            next_names = (f"{Path(output_filename).stem}_{n}.pdf" for n in count(2))
        else:
            # safe_stem already has the names taken out
            output_filename = f"{safe_stem}_redacted.pdf"

            # Collision guard: another document may strip to the same name,
            # either on disk or earlier in this run (see claimed_names).
            claimed = claimed_names if claimed_names is not None else set()
            next_names = (f"{safe_stem}_{n}_redacted.pdf" for n in count(2))
            # Lowercased: "Report" and "REPORT" are one file on Windows and macOS.
            while (output_filename.lower() in claimed
                   or (redacted_folder / output_filename).exists()
                   or self._would_replace_a_source(
                       redacted_folder / output_filename, source_documents)):
                output_filename = next(next_names)
            claimed.add(output_filename.lower())

        output_path = redacted_folder / output_filename
        # Only a file the user was asked about in the Save As dialog may be
        # replaced. One that turns up later may not.
        replace_existing = bool(output_filename_override) and output_path.exists()

        # The redacted copy must never be written over the source document.
        # A Save As dialog opens in the source document's own folder, so the
        # original is one click away — and redacting in place cannot work:
        # PyMuPDF rejects a non-incremental save over the file it has open, and
        # the failure would leave the user with no original AND no redacted
        # copy. Refuse before any file operation happens.
        # The same goes for the two other names this document's output can have.
        working_path = self._working_path(output_path)
        quarantine_path = self._quarantine_path(output_path)
        if any(is_same_file(p, doc)
               for p in (output_path, working_path, quarantine_path)):
            message = (
                "Cannot save the redacted copy over the original document. "
                "Choose a different filename or folder."
            )
            logger.add_flagged_file(doc.name, message)
            result.error_message = message
            return result
        working_path = self._free_checking_path(working_path)

        # Build redaction items and log entries
        redaction_items = []
        log_entries = []
        for match in selected_matches:
            redaction_items.append(RedactionItem(
                page_num=match.page_num,
                text=match.text,
                bbox=match.bbox,
            ))
            log_entries.append(LogEntry(
                document_name=doc.name,
                output_name=output_filename,
                page_num=match.page_num,
                line_num=match.line_num,
                text=match.text,
                category=match.category,
                confidence=match.confidence,
            ))
            logger.add_entry(log_entries[-1])

        # Perform redaction, under a name that does not claim to be redacted.
        # The trusted name is given only after every check has passed, so a
        # crash part-way can never leave an unchecked file that looks safe.
        on_phase("redacting")
        on_output(working_path)
        success, message = self._redactor.redact_pdf(
            doc, working_path, redaction_items,
            redact_header_footer=redact_header_footer,
            on_page=pages_of("redacting"),
        )
        if not success:
            logger.add_flagged_file(doc.name, f"Redaction failed: {message}")
            result.error_message = message
            return result

        result.unmatched_selections = self._count_unmatched(
            doc, selected_matches, bool(ocr_pages or result.unread_pages))
        if result.unmatched_selections:
            result.not_fully_checked = True
            n = result.unmatched_selections
            message = (f"{n} selected item{'s' if n > 1 else ''} could not be found when "
                       "redacting, so nothing was removed for "
                       f"{'them' if n > 1 else 'it'}. Check by eye before sharing.")
            logger.add_flagged_file(doc.name, f"NOT FULLY CHECKED: {message}")
            result.ocr_warnings.append(f"Not fully checked: {message}")

        redacted_texts = [m.text for m in selected_matches]
        on_phase("checking")
        failures = self._verify(working_path, redacted_texts, pages_of("checking"))
        if failures:
            for failure_msg in failures:
                logger.add_flagged_file(
                    doc.name, f"VERIFICATION FAILED: {failure_msg}"
                )
            result.verification_failures = failures

            # Quarantine the suspect file.
            #
            # os.replace, not Path.rename: on Windows rename raises
            # FileExistsError when the target exists, and it does exist the
            # SECOND time a document fails verification (rule 67). POSIX
            # rename replaces silently, so macOS never showed it.
            try:
                os.replace(working_path, quarantine_path)
                result.quarantine_path = quarantine_path
                on_output(quarantine_path)
            except OSError as e:
                # Last resort: if it cannot be set aside it goes.
                result.error_message = (
                    "This document could not be verified, and the "
                    f"unverified copy could not be set aside: {e}"
                )
                self._discard(working_path, doc, logger, "failed verification")
            return result

        try:
            final_path = self._give_final_name(
                working_path, output_path, next_names, replace_existing)
        except OSError as e:
            # The usual cause is an older copy open in another program.
            result.error_message = (
                "The redacted copy passed its checks but could not be saved "
                f"as {output_path.name}: {e}"
            )
            logger.add_flagged_file(doc.name, f"Redaction failed: {result.error_message}")
            self._discard(working_path, doc, logger, "could not be given its final name")
            return result

        if final_path != output_path:
            result.output_name_note = (
                f"Saved as {final_path.name}, because a file named "
                f"{output_path.name} appeared in the output folder during the run."
            )
            for entry in log_entries:
                entry.output_name = final_path.name
            if claimed_names is not None:
                claimed_names.add(final_path.name.lower())
        on_output(final_path)
        result.output_path = final_path
        result.success = True
        return result

    def _count_unmatched(self, doc: Path, selected: List[PIIMatch],
                         hard_to_read: bool) -> int:
        """
        How many selected items nothing was removed for. A detected one must
        have been found on the page it was detected on. A typed one can be
        anywhere: its page number is only what the teacher put in the box.
        """
        nowhere = {match_key(t) for t in self._redactor.unmatched_texts}
        places = self._redactor.unmatched_places
        unmatched, only_added = set(), set()
        for m in selected:
            key = match_key(m.text)
            if m.source != "manual":
                if (m.page_num, key) in places:
                    unmatched.add(key)
            elif key in nowhere:
                (only_added if m.added_everywhere else unmatched).add(key)
        # Added to every document at once, so nobody has said it is in this
        # one. It counts only if something here had to be read by OCR, or was
        # not read: it may be handwriting only the teacher can see.
        if only_added - unmatched and (hard_to_read or self._redactor.has_pictures(doc)):
            unmatched |= only_added
        return len(unmatched)

    def _unexpected_failure(self, doc: Path, error: Exception, written: List[Path],
                            logger: RedactionLogger) -> DocumentResult:
        """
        The result for a document that hit an error nobody planned for. Its
        half-checked copy goes. The error's own text can quote a path or a
        name, so only its type is passed on.
        """
        logger.add_flagged_file(doc.name, f"Redaction failed ({type(error).__name__})")
        for path in written:
            if _CHECKING_NAME.fullmatch(path.name) and path.exists():
                self._discard(path, doc, logger, "was not fully checked")
        return DocumentResult(
            document_name=doc.name, output_path=None, success=False,
            items_redacted=0, source_path=doc,
            error_message=(
                "This document could not be processed because of an unexpected "
                f"error ({type(error).__name__}). No redacted copy was saved."
            ),
        )

    @staticmethod
    def _give_final_name(working_path: Path, output_path: Path,
                         next_names: Iterator[str], replace_existing: bool) -> Path:
        """
        Move a checked copy to its final name, or to the next free one if
        another file has taken that name since the run began.
        """
        if replace_existing:
            os.replace(working_path, output_path)
            return output_path
        while True:
            try:
                # Making the file is the only test for a free name that
                # nothing can slip past. The copy then replaces it.
                os.close(os.open(output_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
                break
            except FileExistsError:
                output_path = output_path.with_name(next(next_names))
        try:
            os.replace(working_path, output_path)
        except OSError:
            output_path.unlink(missing_ok=True)
            raise
        return output_path

    @staticmethod
    def _quarantine_path(output_path: Path) -> Path:
        stem = _fit_stem(output_path.stem, output_path.parent, _LONGEST_CHECKING_ENDING)
        return output_path.with_name(f"{stem}.UNVERIFIED.pdf")

    @staticmethod
    def _working_path(output_path: Path) -> Path:
        """
        The name a file has while it is being checked. It ends in
        .UNVERIFIED.pdf so /api/cleanup can remove one a crash left behind.
        """
        stem = _fit_stem(output_path.stem, output_path.parent, _LONGEST_CHECKING_ENDING)
        return output_path.with_name(f"{stem}.CHECKING.UNVERIFIED.pdf")

    @staticmethod
    def _free_checking_path(path: Path) -> Path:
        """Not one an earlier run left behind: that file is reported, so it stays."""
        base = path.name.removesuffix(".CHECKING.UNVERIFIED.pdf")
        for n in count(2):
            if not path.exists():
                return path
            path = path.with_name(f"{base}.CHECKING_{n}.UNVERIFIED.pdf")

    def _would_replace_a_source(self, output_path: Path, sources: Sequence[Path]) -> bool:
        """Whether checking or quarantining this output would land on an original."""
        return any(
            is_same_file(p, source)
            for p in (self._working_path(output_path), self._quarantine_path(output_path))
            if p.exists()
            for source in sources
        )

    def _verify(self, pdf_path: Path, redacted_texts: List[str],
                on_page=None) -> List[str]:
        """Every post-redaction check. Returns the failures; empty means clean."""
        if not redacted_texts:
            return []
        check = (pdf_path, redacted_texts) + ((on_page,) if on_page else ())
        try:
            # The file's own text, which holds names OCR cannot read
            text_clean, text_failures = self._redactor.verify_text_layer(
                pdf_path, redacted_texts)
            # Includes image-only pages, since they are redacted via PIL
            # ImageDraw in _redact_ocr_page()
            ocr_clean, ocr_failures = self._redactor.verify_redaction_ocr(*check)
            # The render cannot see image bytes under a black box,
            # attachments, document properties or thumbnails.
            residue_clean, residue_failures = (
                self._redactor.verify_no_hidden_residue(*check)
            )
        except Exception as e:
            # Fail closed: a check that did not finish has not passed.
            return [f"Verification could not be completed: {e}"]
        if text_clean and ocr_clean and residue_clean:
            return []
        return (list(text_failures) + list(ocr_failures) + list(residue_failures)
                or ["Verification failed and gave no reason"])

    @staticmethod
    def _note_earlier_outputs(earlier: List[Path], doc: Path, logger: RedactionLogger,
                              result: DocumentResult) -> None:
        """
        Say which older copies of this document are in the output folder. They
        are the user's files, so they stay; when the document failed, one must
        not be taken for this run's result.
        """
        if result.success:
            result.earlier_output_names = [
                p.name for p in earlier if not is_same_file(p, result.output_path)]
        elif earlier:
            result.stale_output_exists = True
            result.stale_output_warning = stale_warning(
                [p.name for p in earlier], "redacted")
            logger.add_flagged_file(
                doc.name, f"OLDER FILE LEFT IN PLACE: {result.stale_output_warning}")

    @staticmethod
    def _discard(path: Path, doc: Path, logger: RedactionLogger, why: str) -> None:
        """Delete an unusable output, or say in the log that it is still there."""
        try:
            path.unlink()
        except OSError:
            logger.add_flagged_file(
                doc.name,
                f"UNVERIFIED FILE LEFT ON DISK: {path.name} {why} and could "
                "not be renamed or deleted — remove it manually.",
            )
