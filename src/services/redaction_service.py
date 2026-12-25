"""
Redaction Service
Orchestrates the full redaction pipeline: folder setup, redaction, verification, logging.
Framework-agnostic — no Streamlit imports.
"""

import os
import shutil
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path, PurePath
from typing import Dict, List, Optional, Sequence, Set, Tuple, Union

from src.core.filename_pii import strip_names_from_filename
from src.core.pii_detector import PIIMatch
from src.core.redactor import (
    PDFRedactor,
    RedactionItem,
    folder_holds,
    is_same_file,
)
from src.core.logger import RedactionLogger, LogEntry
from src.services.earlier_outputs import EarlierOutputs, stale_warning
from src.services.unchecked import UNPROCESSED_UNKNOWN_NAME, UNPROCESSED_UNKNOWN_REASON
from case_rules import SCANNED_PAGE_NOTE, has_common_word_name  # bare: one copy of its per-request state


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
    # This document failed, and an older file this run did not write is still
    # in the output folder under a name the result could have had.
    stale_output_exists: bool = False
    stale_output_warning: Optional[str] = None

    # The document succeeded, and older copies of it that this run did not
    # write are in the output folder too. The name is the first of the names.
    earlier_output_names: List[str] = field(default_factory=list)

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

        # 2b. How to take the names out of an output filename
        def safe_stem(doc: Path) -> str:
            return strip_names_from_filename(
                doc.stem, request.student_name, request.parent_names,
                request.family_names, request.organisation_names,
            )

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

        for number, doc in enumerate(request.documents, start=1):
            # Cooperative cancel: the API layer flips a flag when the user
            # clicks Cancel; we stop cleanly between documents.
            if should_cancel is not None and should_cancel():
                results.cancelled = True
                break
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
                on_output=on_output,
            )
            self._note_earlier_outputs(
                earlier.of(safe_stem(doc), "_redacted.pdf", filename_override),
                doc, logger, doc_result)
            results.document_results.append(doc_result)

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
        except OSError:
            # A read-only source folder (a network share, say) must not turn a
            # finished run — every redacted file already written — into
            # "Redaction failed". The log is still returned in log_content.
            results.log_path = None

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
        result.unread_pages = list(
            doc_data.get('text_data', {}).get('unread_pages', []))
        if result.unread_pages:
            result.not_fully_checked = True
            numbers = ", ".join(str(n) for n in result.unread_pages)
            plural = "s" if len(result.unread_pages) > 1 else ""
            message = (f"page{plural} {numbers} could not be read, so names there "
                       f"may not have been found. Check by eye before sharing.")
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
        if ocr_item_count > 0 or common_word:
            if ocr_item_count > 0:
                warning_msg = (
                    f"Contains {ocr_item_count} item(s) on image-only (scanned) pages "
                    f"redacted via OCR — manual review recommended"
                )
            else:
                warning_msg = "Contains image-only (scanned) pages — manual review recommended"
            if common_word:
                warning_msg += ". " + SCANNED_PAGE_NOTE
            result.ocr_warnings.append(warning_msg)

        if output_filename_override:
            # The user named this file in a Save As dialog, which already asked
            # them about replacing an existing file — so no collision guard.
            output_filename = output_filename_override
        else:
            # safe_stem already has the names taken out
            output_filename = f"{safe_stem}_redacted.pdf"

            # Collision guard: another document may strip to the same name,
            # either on disk or earlier in this run (see claimed_names).
            claimed = claimed_names if claimed_names is not None else set()
            counter = 2
            # Lowercased: "Report" and "REPORT" are one file on Windows and macOS.
            while (output_filename.lower() in claimed
                   or (redacted_folder / output_filename).exists()
                   or self._would_replace_a_source(
                       redacted_folder / output_filename, source_documents)):
                output_filename = f"{safe_stem}_{counter}_redacted.pdf"
                counter += 1
            claimed.add(output_filename.lower())

        output_path = redacted_folder / output_filename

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

        # Build redaction items and log entries
        redaction_items = []
        for match in selected_matches:
            redaction_items.append(RedactionItem(
                page_num=match.page_num,
                text=match.text,
                bbox=match.bbox,
            ))
            logger.add_entry(LogEntry(
                document_name=doc.name,
                output_name=output_filename,
                page_num=match.page_num,
                line_num=match.line_num,
                text=match.text,
                category=match.category,
                confidence=match.confidence,
            ))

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
            os.replace(working_path, output_path)
        except OSError as e:
            # The usual cause is an older copy open in another program.
            result.error_message = (
                "The redacted copy passed its checks but could not be saved "
                f"as {output_path.name}: {e}"
            )
            logger.add_flagged_file(doc.name, f"Redaction failed: {result.error_message}")
            self._discard(working_path, doc, logger, "could not be given its final name")
            return result

        on_output(output_path)
        result.output_path = output_path
        result.success = True
        return result

    @staticmethod
    def _quarantine_path(output_path: Path) -> Path:
        return output_path.with_suffix('.UNVERIFIED.pdf')

    @staticmethod
    def _working_path(output_path: Path) -> Path:
        """
        The name a file has while it is being checked. It ends in
        .UNVERIFIED.pdf so /api/cleanup can remove one a crash left behind.
        """
        return output_path.with_suffix('.CHECKING.UNVERIFIED.pdf')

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
