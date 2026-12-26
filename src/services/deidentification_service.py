"""
De-identification Service
Orchestrates the "de-identify for AI" pathway: replace PII in the extracted
document text with non-identifying labels and write plain-text output.

Framework-agnostic — no Streamlit imports.

Differs from redaction in what leaves the machine. The output here is meant to
be pasted into an AI tool, so nothing in the output folder may re-identify
anyone: the key file is written next to the ORIGINALS instead, and the audit
log records labels rather than the names they replaced.
"""

import os
import re
import stat
import tempfile
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path, PurePath
from typing import Dict, List, Optional, Set, Tuple

import fitz  # PyMuPDF

from src.core.filename_pii import holds_name, strip_names_from_filename
from src.core.logger import RedactionLogger, LogEntry
from case_rules import SCANNED_PAGE_NOTE, has_common_word_name  # bare: one copy of its per-request state
from src.core.pseudonym_map import (
    ASSIGNABLE_ROLES,
    IgnoredPeople,
    PseudonymMap,
    ROLE_LABELS,
    is_person_category,
)
from src.core.common_words import COMMON_WORDS
from src.core.role_labels import is_job_title
from src.core.role_suggester import suggest_role
from src.core.pii_orchestrator import find_person_entities
from src.services.output_names import CHANGED_SINCE_SCAN, changed_since_scan, fit_stem
from src.services.label_check import labels_naming_someone, uses_label
from src.core.redactor import (
    FOOTER_ZONE_FRACTION,
    HEADER_ZONE_FRACTION,
    folder_holds,
    is_same_file,
)
from src.core.text_deidentifier import (
    deidentify_text,
    fuzzy_leftovers,
    replace_in_original,
    strip_labels,
    verify_deidentified,
)
from src.services.earlier_outputs import (
    EarlierOutputs,
    OLDER_FILE_LOG_REASON,
    stale_warning,
)
from src.services.unchecked import (
    UNPROCESSED_UNKNOWN_NAME,
    UNPROCESSED_UNKNOWN_REASON,
    page_list,
    picture_note,
    spelt_out_message,
    spelt_out_pages,
    unread_pages,
)


# The warning lives in the FILENAME because the likeliest accident is a user
# dragging a whole folder into an AI chat, not reading a header first.
# Each run adds its own date and time, so no run replaces an earlier key.
KEY_FILE_PREFIX = "DO-NOT-UPLOAD-name-key"
LOG_FILE_NAME = "deidentification_log.txt"

# The audit log's header takes a student name. In this mode it takes the label.
LOG_STUDENT_PLACEHOLDER = "[Student]"

_PAGE_MARKER = "--- Page {} ---"

# Cell separator used while assembling a native page. It is WHITESPACE to the
# regex engine, so replacement and verification bridge it exactly like a
# newline — then it is swapped for " | " only AFTER substitution and
# verification. Decorating first would let a multi-word PII value straddle a
# " | " join, where it can neither be replaced nor caught by verification: a
# silent false pass, the one outcome the verify/quarantine mechanism exists to
# prevent.
_CELL_SEP = "\u2028"

# Blocks whose vertical midpoints are within this many points are one row.
_ROW_TOLERANCE_PT = 4.0
# A vertical gap this many times the typical row height is a paragraph break.
_PARAGRAPH_GAP_FACTOR = 1.4


class KeyFolderNotWritableError(Exception):
    """The name key could not be saved, so the run did not start."""


@dataclass
class DeidentifyRequest:
    """Everything needed to perform a de-identification run."""
    folder_path: Path
    student_name: str
    documents: List[Path]
    detected_pii: Dict[Path, dict]
    user_selections: Dict[str, bool]
    folder_action: Optional[str] = None
    custom_output_path: Optional[Path] = None
    custom_output_filename: Optional[str] = None
    parent_names: List[str] = field(default_factory=list)
    family_names: List[str] = field(default_factory=list)
    organisation_names: List[str] = field(default_factory=list)
    # Reinterpreted for this mode: drop header/footer-zone text from the output
    # rather than blanking those zones in a PDF.
    redact_header_footer: bool = False
    # The user's answers from the "Who's who?" screen, keyed by discovered full
    # name. Absent keys keep their default role, which is always safe.
    person_roles: Dict[str, str] = field(default_factory=dict)
    person_custom_labels: Dict[str, str] = field(default_factory=dict)
    # Names the user marked "not a person" (NER junk). Neither they nor their
    # parts are registered as people, so none is in the key. The ticked text is
    # still replaced: "[name]", or the label of someone else who has that name.
    ignored_people: List[str] = field(default_factory=list)
    # Files that never reached this run. They go into the audit log only.
    unprocessed_files: List[Path] = field(default_factory=list)
    # False when the caller cannot say which files were left out.
    unprocessed_files_known: bool = True


@dataclass
class DeidentifyDocumentResult:
    """Result of de-identifying a single document."""
    document_name: str
    output_path: Optional[Path]
    success: bool
    items_replaced: int
    verification_failures: List[str] = field(default_factory=list)
    ocr_warnings: List[str] = field(default_factory=list)
    image_warnings: List[str] = field(default_factory=list)
    # Names the post-run NER sweep found still readable in the output — real
    # names by construction, so UI-response only: never the audit log, never
    # any file in the output folder.
    leftover_name_warnings: List[str] = field(default_factory=list)
    error_message: Optional[str] = None
    quarantine_path: Optional[Path] = None
    # Pages (1-based) the scan could not read. `success` still means "a
    # checked file was written"; fully_successful is a clean result.
    unread_pages: List[int] = field(default_factory=list)
    not_fully_checked: bool = False
    # As on the redact service's DocumentResult: this document failed, and an
    # older file this run did not write is still there under a trusted name.
    stale_output_exists: bool = False
    stale_output_warning: Optional[str] = None

    # As on DocumentResult: older copies beside this run's good one.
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
class DeidentifyResults:
    """Complete results from a de-identification run."""
    output_folder: Path
    key_file_path: Optional[Path] = None
    # True when the user chose to write output into the folder that holds the
    # originals. The key file lands there too — but so do the unredacted source
    # documents, so the folder was never shareable wholesale. The UI must warn
    # instead of reassuring; see _output_shares_source_folder().
    output_folder_holds_originals: bool = False
    document_results: List[DeidentifyDocumentResult] = field(default_factory=list)
    log_content: str = ""
    log_path: Optional[Path] = None
    cancelled: bool = False
    requested_document_count: Optional[int] = None

    @property
    def total_documents(self) -> int:
        if self.requested_document_count is not None:
            return self.requested_document_count
        return len(self.document_results)

    @property
    def successfully_deidentified(self) -> int:
        """Clean results only: a document with unread pages is not one."""
        return sum(1 for r in self.document_results if r.fully_successful)

    @property
    def key_file_name(self) -> Optional[str]:
        return self.key_file_path.name if self.key_file_path else None

    @property
    def verification_failures(self) -> List[Tuple[str, str]]:
        return [(r.document_name, msg)
                for r in self.document_results
                for msg in r.verification_failures]

    @property
    def ocr_warnings(self) -> List[Tuple[str, int]]:
        return [(r.document_name, len(r.ocr_warnings))
                for r in self.document_results if r.ocr_warnings]


class DeidentificationService:
    """Runs the de-identification pipeline over a set of documents."""

    @staticmethod
    def build_map(request: 'DeidentifyRequest'):
        """
        Build the PseudonymMap for a run and apply the user's role answers.

        Shared by execute() and the classification endpoints so all three see
        the identical set of people and labels. Registers ONLY selected matches:
        a person whose sole occurrence the user deselected is never replaced, so
        offering them for classification would be misleading.
        """
        pmap = PseudonymMap(
            student_name=request.student_name,
            parent_names=request.parent_names,
            family_names=request.family_names,
            organisation_names=request.organisation_names,
        )

        pmap.ignored = ignored = IgnoredPeople(request.ignored_people)

        selected_by_doc = {
            doc: DeidentificationService._selected_matches(
                doc, request.detected_pii, request.user_selections)
            for doc in request.documents
        }
        for doc in request.documents:
            for match in selected_by_doc[doc]:
                if not is_person_category(getattr(match, 'category', '')):
                    continue
                if match.text in ignored:
                    continue
                pmap.register_person(match.text)

        for name, role in (request.person_roles or {}).items():
            pmap.assign_role(name, role, (request.person_custom_labels or {}).get(name))

        return pmap, selected_by_doc

    @staticmethod
    def describe_people(request: 'DeidentifyRequest') -> List[dict]:
        """
        Everyone the run will label, with a proposed role and the evidence for
        it, for the "Who's who?" screen.

        Carries real names by construction — response only, never written to
        disk or into the audit log.
        """
        pmap, selected_by_doc = DeidentificationService.build_map(request)

        contexts: Dict[str, List[str]] = {}
        counts: Dict[str, int] = {}
        for doc in request.documents:
            for match in selected_by_doc[doc]:
                if not is_person_category(getattr(match, 'category', '')):
                    continue
                owner_name = pmap.resolve_owner_name(match.text)
                if not owner_name:
                    continue
                counts[owner_name] = counts.get(owner_name, 0) + 1
                if getattr(match, 'context', ''):
                    contexts.setdefault(owner_name, []).append(match.context)

        people = []
        for info in pmap.people():
            if info.source == 'entered':
                # Which box the user typed this name into IS the answer; don't
                # second-guess it with a keyword scan.
                suggested, confidence, evidence, snippet = info.role, 'entered', '', ''
            else:
                s = suggest_role(info.full_name, contexts.get(info.full_name, []))
                suggested, confidence = s.role_key, s.confidence
                evidence, snippet = s.evidence, s.snippet
            people.append({
                'full_name': info.full_name,
                'label': info.label,
                'role': info.role,
                'custom_label': info.custom_label,
                'suggested_role': suggested,
                'confidence': confidence,
                'evidence': evidence,
                'snippet': snippet,
                'occurrences': counts.get(info.full_name, 0),
                'source': info.source,
            })
        return people

    @staticmethod
    def preview_labels(request: 'DeidentifyRequest') -> Dict[str, str]:
        """
        Label each person would get under the proposed assignment.

        Exists so the screen's live preview is computed by this one Python
        implementation rather than a TypeScript reimplementation of the
        stem-and-numbering rules, which would drift (see CLAUDE.md rule 45).
        Returns EVERY person because reassigning one can renumber the others.
        """
        pmap, _ = DeidentificationService.build_map(request)
        return {info.full_name: info.label for info in pmap.people()}

    def execute(self, request: DeidentifyRequest, should_cancel=None,
                on_progress=None, on_output=None) -> DeidentifyResults:
        """
        Run the pathway over every document in the request.

        should_cancel is called between documents; True stops the run.
        on_progress is called with (phase, document number from 1, page
        number from 1, page count). on_output is called with the path of each
        file written to the output folder.
        """
        # Before _prepare_output_folder, which can delete the last run's output.
        self._check_key_folder(request.folder_path)

        # Registering every person up front keeps labels consistent across all
        # documents in the run — the same teacher must not be [Teacher 2] in one
        # file and [Teacher 5] in the next.
        pmap, selected_by_doc = self.build_map(request)

        # The key goes down first, with every label in it: no output is ever
        # written that cannot be decoded.
        key_path = self._create_key_file(request.folder_path, self._key_text(pmap))
        written: List[Path] = []

        def record(path: Path) -> None:
            written.append(path)
            if on_output is not None:
                on_output(path)

        # Folders that were there before are never removed again.
        had = {folder for folder in (request.custom_output_path,
                                     request.folder_path / "deidentified")
               if folder and folder.exists()}
        output_folder = None
        try:
            output_folder = self._prepare_output_folder(
                request.folder_path, request.folder_action, request.custom_output_path
            )
            return self._run(request, pmap, selected_by_doc, output_folder, key_path,
                             should_cancel, on_progress, record)
        except BaseException:
            self._remove_run(written, key_path,
                             output_folder if output_folder not in had else None)
            raise

    @staticmethod
    def _remove_run(written: List[Path], key_path: Path, new_folder: Optional[Path]) -> None:
        """A run that could not finish leaves none of its files behind."""
        for path in [*written, key_path]:
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass   # held open elsewhere; the clean-up screen still lists it
        if new_folder is not None:
            try:
                new_folder.rmdir()
            except OSError:
                pass   # not empty, so something in it is not this run's

    def _run(self, request: DeidentifyRequest, pmap: PseudonymMap, selected_by_doc: Dict,
             output_folder: Path, key_path: Path, should_cancel, on_progress,
             on_output) -> DeidentifyResults:
        """Every document, then the log. execute() has made the key."""

        # The log header would otherwise carry the real student name — and call
        # this a redaction run, which it is not.
        logger = RedactionLogger(
            request.folder_path, LOG_STUDENT_PLACEHOLDER,
            operation="DE-IDENTIFICATION", verb="de-identified",
        )

        # A folder is routinely named after the student, and the log sits in
        # the open. Name-stripping misses classmates, accents and spacing
        # variants, so the log carries no folder text at all.
        logger.display_folder = "(folder name withheld)"

        # Once for the run: a label in one document may name somebody who is
        # only in another.
        named_labels = labels_naming_someone(pmap, [
            m.text for matches in selected_by_doc.values() for m in matches
            if is_person_category(getattr(m, 'category', ''))
            and pmap.should_replace(m.text, m.category)])

        # A file is as likely to be named after somebody found in a document
        # as after the student, and not only in that person's own document.
        found_names = [
            m.text for matches in selected_by_doc.values() for m in matches
            if is_person_category(getattr(m, 'category', ''))
            and pmap.should_replace(m.text, m.category) and not is_job_title(m.text)
        ] + [p.full_name for p in pmap.people() if not is_job_title(p.full_name)]
        # Added by hand, so nothing says whether it is a name: all of it goes.
        by_hand = [m.text for matches in selected_by_doc.values() for m in matches
                   if getattr(m, 'source', '') == 'manual' or m.category == 'Manual']
        found_names += [text for text in by_hand if self._may_be_a_name(text)]
        # Numbers and dates, whatever they are: a file is named after those too.
        values = [m.text for matches in selected_by_doc.values() for m in matches]
        unverified = {doc for doc in request.documents if not self._was_read(
            request.detected_pii.get(doc, {}).get('text_data', {}))}
        # Then the check on that: a name still standing in one after all this
        # is not trusted. Any word added by hand counts, however ordinary.
        people = [
            request.student_name, *request.parent_names, *request.family_names,
            *request.organisation_names, *found_names]
        unverified |= {doc for doc in request.documents if holds_name(
            self._safe_stem(doc, request, found_names, by_hand, values), people, by_hand, values)}
        stems = {
            # Nobody knows who is in a document that was not fully read, so its
            # name may hold anybody's.
            doc: "document" if doc in unverified
            else fit_stem(self._safe_stem(doc, request, found_names, by_hand, values), output_folder)
            for doc in request.documents}

        # What the log calls a file whose name might say who it is about. Only
        # the key file says which file each number is.
        files = [*request.documents, *map(Path, request.unprocessed_files)]
        used_references: Set[int] = set()

        def reference(number: int) -> str:
            used_references.add(number)
            return self._reference(files[number - 1], number, len(files))

        filename_override = None
        replace_chosen = False
        if request.custom_output_filename and len(request.documents) == 1:
            filename_override = self._sanitise_output_filename(
                request.custom_output_filename
            )
            # The Save dialog asked before letting an existing file be picked,
            # but only about the name as it was typed.
            replace_chosen = filename_override == PurePath(
                request.custom_output_filename.replace("\\", "/")).name.strip()

        results = DeidentifyResults(
            output_folder=output_folder,
            requested_document_count=len(request.documents),
        )

        # Output names claimed by earlier documents in THIS run. A document that
        # fails verification never writes its _deidentified.txt, so `.exists()`
        # sees nothing and the next document with the same stripped stem reuses
        # the name — then overwrites the first one's .UNVERIFIED.txt. Two
        # documents, one file, no warning. A fresh set per run keeps a RE-run
        # overwriting its own quarantine rather than accumulating copies.
        claimed_names: Set[str] = set()
        earlier = EarlierOutputs(output_folder, request.documents)

        for number, doc in enumerate(request.documents, start=1):
            if should_cancel is not None and should_cancel():
                results.cancelled = True
                break
            all_matches = request.detected_pii.get(doc, {}).get('matches', [])
            selected_ids = {id(m) for m in selected_by_doc[doc]}
            deselected_texts = {
                (m.text or '').strip().lower()
                for m in all_matches if id(m) not in selected_ids
            } - {(m.text or '').strip().lower() for m in selected_by_doc[doc]}
            log_name = reference(number) if doc in unverified else f"{stems[doc]}.pdf"
            try:
                doc_result = self._process_document(
                    doc=doc,
                    selected_matches=selected_by_doc[doc],
                    deselected_texts=deselected_texts,
                    text_data=request.detected_pii.get(doc, {}).get('text_data', {}),
                    pmap=pmap,
                    named_labels=named_labels,
                    output_folder=output_folder,
                    logger=logger,
                    safe_stem=stems[doc],
                    log_name=log_name,
                    drop_header_footer=request.redact_header_footer,
                    output_filename_override=filename_override,
                    replace_chosen=replace_chosen,
                    output_log_name=(reference(number) if filename_override or doc in unverified
                                     else None),
                    claimed_names=claimed_names,
                    on_phase=(lambda phase, page=None, page_count=None, n=number:
                              on_progress(phase, n, page, page_count))
                    if on_progress else None,
                    on_output=on_output,
                )
            except Exception as e:  # noqa: BLE001 — one document must not sink the run
                unread = unread_pages(request.detected_pii.get(doc, {}).get('text_data', {}))
                # Every earlier document's output is already on disk; without
                # the key file that follows, none of it can be decoded.
                doc_result = DeidentifyDocumentResult(
                    document_name=doc.name, output_path=None, success=False,
                    items_replaced=0, error_message=f"De-identification failed: {e}",
                    unread_pages=unread, not_fully_checked=bool(unread),
                )
                # The log is shareable, so it gets the name-stripped file name
                # and no exception text (which can quote the path).
                logger.add_flagged_file(
                    log_name, f"De-identification failed ({type(e).__name__})"
                )
            self._note_earlier_outputs(
                earlier.of(self._output_stem(stems[doc]), "_deidentified.txt", filename_override),
                log_name, logger, doc_result)
            results.document_results.append(doc_result)

        first = len(request.documents) + 1
        self._log_unprocessed(
            [reference(first + i) for i in range(len(request.unprocessed_files))],
            request.unprocessed_files_known, logger)

        # The key file goes next to the ORIGINALS, never into the output folder:
        # the originals are already sensitive, so it adds no new exposure there,
        # and it leaves every file in the output folder safe to upload.
        results.output_folder_holds_originals = folder_holds(
            output_folder, request.folder_path
        )
        # The output filenames have the names stripped, so the key is the only
        # place the two can be matched up — and it belongs there, in the file
        # that is already private, rather than in the shareable audit log.
        produced = [r.output_path or r.quarantine_path for r in results.document_results]
        rows = []
        for number, file in enumerate(files, start=1):
            out = produced[number - 1] if number <= len(produced) else None
            is_document = number <= len(request.documents)
            if number in used_references or (is_document and number <= len(produced)):
                rows.append((file.name, out.name if out else "(not produced)",
                             reference(number) if number in used_references else None))
        results.key_file_path = self._finish_key_file(
            key_path, pmap, rows, bool(used_references),
            results.output_folder_holds_originals)

        logger.set_totals(len(request.documents), results.successfully_deidentified)
        if results.cancelled:
            logger.set_cancelled(True)
        results.log_content = logger.generate_log()
        try:
            results.log_path = logger.save_log(LOG_FILE_NAME)
        except OSError:
            # A read-only source folder (a network share, say) must not turn a
            # finished run into "failed". The log is still in log_content.
            results.log_path = None

        return results

    @staticmethod
    def _note_earlier_outputs(earlier: List[Path], safe_name: str, logger: RedactionLogger,
                              result: DeidentifyDocumentResult) -> None:
        """
        Say which older copies of this document are in the output folder. The
        screen names them; the shareable log does not.
        """
        if result.success:
            result.earlier_output_names = [
                p.name for p in earlier if not is_same_file(p, result.output_path)]
        elif earlier:
            result.stale_output_exists = True
            result.stale_output_warning = stale_warning(
                [p.name for p in earlier], "de-identified")
            logger.add_flagged_file(safe_name, OLDER_FILE_LOG_REASON)

    # ── Setup helpers ────────────────────────────────────────────────────

    @staticmethod
    def _selected_matches(doc: Path, detected_pii: Dict, user_selections: Dict) -> List:
        matches = detected_pii.get(doc, {}).get('matches', [])
        return [m for idx, m in enumerate(matches)
                if user_selections.get(f"{doc}_{idx}", False)]

    @staticmethod
    def _was_read(text_data: Dict) -> bool:
        """Whether every page was read and there was something on them."""
        return not unread_pages(text_data) and any(
            (page.get('text') or '').strip()
            for page in (text_data.get('pages') or {}).values())

    @staticmethod
    def _may_be_a_name(text: str) -> bool:
        """Up to three words, not all everyday ones in lowercase: worth taking
        out of a file name word by word. A guess, so holds_name() has the last
        word, and a file name it finds one in is not used at all."""
        words = (text or '').split()
        return 0 < len(words) <= 3 and not all(
            w.islower() and w in COMMON_WORDS for w in words)

    @staticmethod
    def _safe_stem(file: Path, request: DeidentifyRequest, found_names: List[str],
                   exact: List[str], values: List[str]) -> str:
        """The file name with every name entered, or found in the run, taken out."""
        return strip_names_from_filename(
            file.stem, request.student_name, request.parent_names,
            request.family_names, request.organisation_names, found_names, exact, values,
        )

    @staticmethod
    def _reference(file: Path, number: int, total: int) -> str:
        kind = {'.pdf': 'a PDF', '.doc': 'a Word document', '.docx': 'a Word document'}
        return f"File {number} of {total}, {kind.get(file.suffix.lower(), 'a file')}"

    @staticmethod
    def _output_stem(safe_stem: str) -> str:
        """
        Files named purely after the student ("Billy Bob.pdf") strip to the
        generic 'document'. Say whose document it is instead — the label
        vocabulary already made "Student" safe to write.
        """
        return 'Student document' if safe_stem == 'document' else safe_stem

    @staticmethod
    def _log_unprocessed(references: List[str], all_known: bool,
                         logger: RedactionLogger) -> None:
        """
        List the files that never reached this run. Nobody read them, so a name
        in a file name could be anyone's, and the reasons can quote a path: the
        log gets a number and fixed words. The key says which file it is.
        """
        for reference in references:
            logger.add_flagged_file(
                reference,
                "NOT CHECKED: this file could not be opened or read, so there "
                "is no de-identified copy of it",
            )
        if not all_known:
            logger.add_flagged_file(
                UNPROCESSED_UNKNOWN_NAME, UNPROCESSED_UNKNOWN_REASON)

    @staticmethod
    def _check_key_folder(folder: Path) -> None:
        """
        Prove the key file can be saved, by writing. Asked before the first
        document: without the key, none of the output can be decoded.
        """
        try:
            with tempfile.NamedTemporaryFile(dir=folder, prefix=".key-check-"):
                pass
        except OSError as e:
            raise KeyFolderNotWritableError(
                "Saving failed: the name key cannot be written to the folder "
                "that holds the original documents. Nothing was processed."
            ) from e

    @staticmethod
    def _sanitise_output_filename(name: str) -> Optional[str]:
        """
        Reduce a user-supplied filename to a bare, safe .txt filename. Strips
        any directory component so a crafted name cannot write outside the
        chosen folder.
        """
        bare = PurePath(name.replace("\\", "/")).name.strip()
        if not bare or bare in (".", ".."):
            return None
        if not bare.lower().endswith(".txt"):
            bare = f"{PurePath(bare).stem}.txt"
        if bare.lower() == LOG_FILE_NAME:   # the log would be written over it
            bare = f"{PurePath(bare).stem} copy.txt"
        return bare

    def _prepare_output_folder(
        self, folder_path: Path, folder_action: Optional[str],
        custom_output_path: Optional[Path] = None,
    ) -> Path:
        if custom_output_path:
            custom_output_path.mkdir(parents=True, exist_ok=True)
            return custom_output_path

        output_folder = folder_path / "deidentified"

        if folder_action == "overwrite":
            # Never by emptying it: the user may keep files of their own there.
            output_folder.mkdir(exist_ok=True)
        elif folder_action == "new":
            counter = 2
            while (folder_path / f"deidentified_{counter}").exists():
                counter += 1
            output_folder = folder_path / f"deidentified_{counter}"
            output_folder.mkdir()
        else:
            output_folder.mkdir(exist_ok=True)

        return output_folder

    # ── Text assembly ────────────────────────────────────────────────────

    @staticmethod
    def _format_native_page(page, drop_header_footer: bool) -> str:
        """
        Rebuild a native page's text from LINE geometry ("dict" mode — blocks
        merge too aggressively to tell a table row from a paragraph).

        - Lines sharing a row (y-midpoints within tolerance) are table cells:
          sorted by x, joined with _CELL_SEP (decorated to " | " later).
        - A single wide line followed closely by another at the same left edge
          is wrapped prose: joined into a paragraph. Width matters — stacked
          narrow lines (headings, single-column cells) stay separate.
        - A vertical gap much larger than the typical line height becomes a
          blank line.
        - Header/footer lines are dropped by GEOMETRY when requested — strictly
          more precise than matching strings, which deleted body lines that
          merely repeated a letterhead line.

        Known limits (cosmetic only): genuinely multi-column layouts and
        rotated stamps can get pipe-joined onto shared rows.
        """
        height = page.rect.height
        header_y = height * HEADER_ZONE_FRACTION
        footer_y = height * (1 - FOOTER_ZONE_FRACTION)

        items = []
        for block in page.get_text("dict")["blocks"]:
            if block.get("type") != 0:
                continue
            for line in block.get("lines", []):
                x0, y0, x1, y1 = line["bbox"]
                if drop_header_footer and (y1 <= header_y or y0 >= footer_y):
                    continue
                text = " ".join(
                    "".join(span.get("text", "") for span in line.get("spans", [])).split()
                )
                if text:
                    items.append((y0, y1, x0, x1, text))
        if not items:
            return ""
        items.sort(key=lambda t: (t[0], t[2]))

        rows = []
        for y0, y1, x0, x1, text in items:
            mid = (y0 + y1) / 2
            if rows and abs(mid - rows[-1]["mid"]) <= _ROW_TOLERANCE_PT:
                rows[-1]["cells"].append((x0, x1, text))
                rows[-1]["y1"] = max(rows[-1]["y1"], y1)
            else:
                rows.append({"mid": mid, "y0": y0, "y1": y1,
                             "cells": [(x0, x1, text)]})

        heights = sorted(r["y1"] - r["y0"] for r in rows)
        typical = heights[len(heights) // 2] or 12.0
        max_width = max(x1 - x0 for _, _, x0, x1, _ in [
            (0, 0, c[0], c[1], c[2]) for r in rows for c in r["cells"]
        ]) or 1.0

        # units: list of [text, is_multicell, y0, y1, x0, width_of_last_line]
        units = []
        for row in rows:
            cells = sorted(row["cells"])
            multi = len(cells) > 1
            text = _CELL_SEP.join(c[2] for c in cells)
            x0, x1 = cells[0][0], cells[-1][1]
            gap = row["y0"] - units[-1][3] if units else None

            # Wrapped prose: previous unit is a single WIDE line, this row is a
            # single line starting at the same left edge, tightly below it.
            if (units and not multi and not units[-1][1]
                    and gap is not None and gap < 0.5 * typical
                    and abs(x0 - units[-1][4]) < 3
                    and units[-1][5] > 0.5 * max_width):
                units[-1][0] += " " + text
                units[-1][3] = row["y1"]
                units[-1][5] = x1 - x0
                continue

            if units and gap is not None and gap > _PARAGRAPH_GAP_FACTOR * typical:
                units.append(["", False, row["y0"], row["y0"], x0, 0])

            units.append([text, multi, row["y0"], row["y1"], x0, x1 - x0])

        return "\n".join(u[0] for u in units)

    def _formatted_pages(self, doc_path: Path, pages: Dict, ocr_pages: Set[int],
                         drop_header_footer: bool) -> Dict[int, str]:
        """
        Text per page for the OUTPUT file.

        Native pages come from block geometry, with AcroForm widget values
        appended — they live outside the content stream, so a geometry rebuild
        alone would silently drop content (and PII) the extractor was
        specifically taught to catch. OCR pages keep their cached text: no
        geometry. ANY failure falls back to the cached raw text for that page —
        formatting must never fail a run.
        """
        from src.core.text_extractor import TextExtractor
        extractor = TextExtractor()

        out: Dict[int, str] = {}
        pdf = None
        try:
            pdf = fitz.open(str(doc_path))
        except Exception:
            pdf = None
        try:
            for page_num in sorted(pages):
                cached = pages[page_num].get('text', '') or ''
                if page_num in ocr_pages or pdf is None or page_num > len(pdf):
                    out[page_num] = cached
                    continue
                try:
                    page = pdf[page_num - 1]
                    text = self._format_native_page(page, drop_header_footer)
                    widget_text = extractor._extract_widget_values(page)
                    if widget_text:
                        text = (text.rstrip() + '\n' + widget_text) if text else widget_text
                    out[page_num] = text if text else cached
                except Exception:
                    out[page_num] = cached
        finally:
            if pdf is not None:
                pdf.close()
        return out

    @staticmethod
    def _count_embedded_images(doc_path: Path, native_pages: Set[int]) -> int:
        """
        Raster images embedded in text-layer pages.

        Their content never reaches the text output — which is protective, but
        also silent information loss the user should be told about. Image-only
        (scanned) pages are excluded: there the page IS the image and its text
        did come through, via OCR.
        """
        total = 0
        try:
            with fitz.open(str(doc_path)) as pdf:
                for page_index in range(len(pdf)):
                    if (page_index + 1) not in native_pages:
                        continue
                    total += len(pdf[page_index].get_images(full=True))
        except Exception:
            return 0
        return total

    # ── Per-document processing ──────────────────────────────────────────

    def _process_document(
        self,
        doc: Path,
        selected_matches: List,
        deselected_texts: Set[str],
        text_data: Dict,
        pmap: PseudonymMap,
        output_folder: Path,
        logger: RedactionLogger,
        safe_stem: str,
        drop_header_footer: bool,
        output_filename_override: Optional[str],
        claimed_names: Optional[Set[str]] = None,
        on_phase=None,
        on_output=None,
        named_labels: Optional[List[str]] = None,
        log_name: Optional[str] = None,
        output_log_name: Optional[str] = None,
        replace_chosen: bool = False,
    ) -> DeidentifyDocumentResult:
        on_phase = on_phase or (lambda phase, page=None, page_count=None: None)
        on_output = on_output or (lambda path: None)

        # The result's document_name is the source filename because the UI shows
        # it to the user locally. Everything written to DISK uses safe_name —
        # documents are routinely called "Billy Bob Support Report.pdf", so the
        # source filename in a shareable artifact leaks the very name being
        # removed.
        safe_name = log_name or f"{safe_stem}.pdf"

        result = DeidentifyDocumentResult(
            document_name=doc.name,
            output_path=None,
            success=False,
            items_replaced=0,
        )
        if changed_since_scan(doc, text_data):
            logger.add_flagged_file(safe_name, CHANGED_SINCE_SCAN)
            result.error_message = CHANGED_SINCE_SCAN
            return result

        # A page nobody could read may hold a name nobody was shown.
        result.unread_pages = unread_pages(text_data)
        result.not_fully_checked = bool(result.unread_pages)
        picture_pages = set(text_data.get('unread_image_pages') or [])
        text_unread = [n for n in result.unread_pages if n not in picture_pages]
        messages = []
        if text_unread:
            messages.append(
                f"{page_list(text_unread)} could not be read in full, so text there may be "
                f"missing and names there may not have been found.")
        if picture_pages:
            messages.append(
                f"a picture on {page_list(sorted(picture_pages))} could not be read. "
                f"Pictures are left out of the text copy, but names in them were "
                f"not found, so they may remain elsewhere in the document.")
        messages = [f"{message} Check by eye before sharing." for message in messages]
        spelt_out = spelt_out_pages(text_data, (m.text for m in selected_matches))
        if spelt_out:
            result.not_fully_checked = True
            messages.append(spelt_out_message(spelt_out))
        for message in messages:
            logger.add_flagged_file(safe_name, f"NOT FULLY CHECKED: {message}")
            result.ocr_warnings.append(f"Not fully checked: {message}")

        pages = text_data.get('pages') or {}
        if not pages:
            result.error_message = (
                "No extracted text available for this document. Run detection again."
            )
            logger.add_flagged_file(safe_name, result.error_message)
            return result

        ocr_pages = set(text_data.get('ocr_pages', []))
        # An unread page is neither. A page where only a picture was unread is
        # still native: its own text was read.
        native_pages = {n for n in pages
                        if n not in ocr_pages and n not in text_unread}

        # Names given out in this run, lowercased: "Report" and "REPORT" are one
        # file on Windows and macOS.
        claimed = claimed_names if claimed_names is not None else set()
        replace = False
        if output_filename_override:
            out_stem, out_suffix = PurePath(output_filename_override).stem, ".txt"
            chosen = output_folder / output_filename_override
            # A link is not the file the dialog asked about.
            replace = replace_chosen and chosen.is_file() and not chosen.is_symlink()
        else:
            out_stem, out_suffix = self._output_stem(safe_stem), "_deidentified.txt"
        output_filename = (output_filename_override if replace else
                           self._free_name(output_folder, out_stem, out_suffix, claimed))
        claimed.add(output_filename.lower())
        output_path = output_folder / output_filename

        if is_same_file(output_path, doc):
            message = (
                "Cannot save the de-identified copy over the original document. "
                "Choose a different filename or folder."
            )
            logger.add_flagged_file(safe_name, message)
            result.error_message = message
            return result

        # Layout-aware text for the output (cells joined with _CELL_SEP for
        # now). Replace page by page so OCR-sourced output can be verified
        # separately. Every selected match is applied to every page: a name
        # detected on page one must also go from page five.
        formatted = self._formatted_pages(doc, pages, ocr_pages, drop_header_footer)
        page_outputs: Dict[int, str] = {}
        total_replacements = 0
        for position, page_num in enumerate(sorted(pages), start=1):
            on_phase("deidentifying", position, len(pages))
            cleaned, count = deidentify_text(formatted[page_num], selected_matches, pmap)
            page_outputs[page_num] = cleaned
            total_replacements += count

        result.items_replaced = total_replacements

        if ocr_pages:
            warning = (
                f"{len(ocr_pages)} scanned "
                f"{'page was' if len(ocr_pages) == 1 else 'pages were'} read from the picture. "
                f"Check the text is complete and correct."
            )
            if has_common_word_name(m.text for m in selected_matches):
                warning += " " + SCANNED_PAGE_NOTE
            warning += " " + picture_note(text_data)
            result.ocr_warnings.append(warning)
            if drop_header_footer and ocr_pages:
                result.ocr_warnings.append(
                    f"Headers and footers could not be removed from "
                    f"{'the scanned page' if len(ocr_pages) == 1 else 'the scanned pages'}. "
                    f"Look for letterheads there."
                )

        elif picture_note(text_data):
            result.ocr_warnings.append(picture_note(text_data))

        image_count = self._count_embedded_images(doc, native_pages)
        if image_count:
            result.image_warnings.append(
                f"{image_count} {'picture was' if image_count == 1 else 'pictures were'} not "
                f"included in the text output. Any information in "
                f"{'it' if image_count == 1 else 'them'} is absent, not de-identified."
            )

        on_phase("checking")
        # Verify before writing. Exact check everywhere; the fuzzy check only on
        # OCR text and pages that could not be read in full, where a misread
        # name would otherwise ship readable.
        # Only items the replacer will actually act on. Verification must stay
        # symmetric with replacement: a form-label word deliberately left alone
        # would otherwise be reported as "still visible" and quarantine a
        # perfectly good file.
        replaced_matches = [
            m for m in selected_matches
            if (m.text or '').strip()
            and pmap.should_replace(m.text, getattr(m, 'category', ''))
        ]
        selected_texts = list({m.text.strip() for m in replaced_matches})
        labels = pmap.all_labels()
        # Verification runs BEFORE decoration: the pages still use the
        # whitespace cell separator, so the verify patterns bridge cell joins
        # exactly as the replace pass did. Decorating first would blind both
        # passes to a PII value straddling a table-cell boundary.
        # Page by page, so the words the app adds between pages are never taken
        # for the document's: "--- Page 1 ---" is not a student called Page.
        leftovers: List[str] = []
        for page_num in sorted(page_outputs):
            # And in the page as extracted, with the same items gone, so one
            # fault in reading the text cannot blind both steps.
            original = replace_in_original(formatted[page_num], selected_matches, pmap)
            for checked in (page_outputs[page_num], original):
                for item in verify_deidentified(checked, selected_texts, labels):
                    if item not in leftovers:
                        leftovers.append(item)
        # Near misses on OCR text are WARNINGS, not quarantine. Ordinary words
        # sit one letter from common names — "than"/Ethan, "grade"/Grace,
        # "names"/James, "carry"/Harry — so quarantining on them set aside most
        # scanned reports whose output was in fact clean. The names are shown
        # on screen for the user to check; see leftover_name_warnings.
        fuzzy_hits: List[str] = []
        doubtful_pages = ocr_pages | set(result.unread_pages)
        for page_num in sorted(doubtful_pages & set(page_outputs)):
            for item in fuzzy_leftovers(page_outputs[page_num], selected_texts, labels):
                if item not in leftovers and item not in fuzzy_hits:
                    fuzzy_hits.append(item)

        full_output = "\n\n".join(
            f"{_PAGE_MARKER.format(n)}\n\n{page_outputs[n]}"
            for n in sorted(page_outputs)
        )
        # Only now do cell separators become visible table dividers.
        full_output = full_output.replace(_CELL_SEP, ' | ')

        def named_label(match) -> Optional[str]:
            label = pmap.label_for(match.text, match.category)
            return next((n for n in named_labels or [] if uses_label(label, n)), None)

        used_named_labels = sorted({n for n in map(named_label, replaced_matches) if n})

        entries = []
        for match in replaced_matches:
            entries.append(LogEntry(
                # The stripped output name, never the source filename: documents
                # are routinely named after the student. A name typed into the
                # Save dialog may hold one too, so that is a number here.
                document_name=output_log_name or output_filename,
                output_name=output_log_name or output_filename,
                page_num=match.page_num,
                line_num=match.line_num,
                # The LABEL, never the real value: this log sits alongside the
                # documents and must not become a second copy of the key file.
                text=('[name]' if named_label(match)
                      else pmap.label_for(match.text, match.category)),
                category=self._log_category(match),
                confidence=match.confidence,
            ))
            logger.add_entry(entries[-1])

        if leftovers or used_named_labels:
            try:
                quarantine = self._save_new(
                    output_folder, PurePath(output_filename).stem, ".UNVERIFIED.txt", claimed,
                    full_output, total_replacements, on_output)
            except Exception as e:
                # A locked or read-only target used to escape as an exception
                # and abort the whole run — no key file, no audit log.
                result.error_message = f"Could not write output file: {e}"
                # The log is shareable: the exception text can quote the path.
                logger.add_flagged_file(
                    safe_name, f"Could not write output file ({type(e).__name__})"
                )
                return result
            result.quarantine_path = quarantine
            result.verification_failures = [
                f"Possible remaining reference to \"{item}\"" for item in leftovers
            ] + [
                f"The role \"{label}\" seems to contain a name. Go back and choose "
                f"a role that names no one." for label in used_named_labels
            ]
            shown = output_log_name or quarantine.name
            logger.add_flagged_file(
                shown,
                f"Verification found {len(result.verification_failures)} possible remaining reference(s); "
                f"saved as {'an UNVERIFIED file' if output_log_name else quarantine.name} for manual review",
            )
            return result

        try:
            if replace:
                self._replace_output(output_path, full_output, total_replacements, on_output)
            else:
                claimed.discard(output_filename.lower())
                output_path = self._save_new(
                    output_folder, out_stem, out_suffix, claimed,
                    full_output, total_replacements, on_output)
                for entry in entries:
                    # Another program can take the name while the run is going.
                    entry.document_name = entry.output_name = output_log_name or output_path.name
        except Exception as e:
            result.error_message = f"Could not write output file: {e}"
            logger.add_flagged_file(
                safe_name, f"Could not write output file ({type(e).__name__})"
            )
            return result

        result.output_path = output_path
        result.success = True
        result.leftover_name_warnings.extend(fuzzy_hits)

        # The net under everything: sweep the finished output for anything NER
        # still reads as a person. Catches names DETECTION missed, which the
        # string verifier structurally cannot. Warnings, not quarantine — NER
        # false positives are common enough that quarantining correct output
        # would erode trust; strings the user deliberately deselected are
        # excluded because their choice stands.
        sweep_source = strip_labels(
            "\n".join(page_outputs[n] for n in sorted(page_outputs)), labels
        )
        for name in find_person_entities(sweep_source):
            if name.lower() in deselected_texts:
                continue
            result.leftover_name_warnings.append(name)
            if len(result.leftover_name_warnings) >= 10:
                break
        return result

    @staticmethod
    def _log_category(match) -> str:
        """The category of an item added by hand is free text, so never logged."""
        return 'Manual' if getattr(match, 'source', '') == 'manual' else match.category

    @staticmethod
    def _free_name(folder: Path, stem: str, suffix: str, claimed: Set[str]) -> str:
        name, counter = f"{stem}{suffix}", 2
        # lexists: a link to nowhere is taken too.
        while name.lower() in claimed or os.path.lexists(folder / name):
            name = f"{stem}_{counter}{suffix}"
            counter += 1
        return name

    def _save_new(self, folder: Path, stem: str, suffix: str, claimed: Set[str],
                  body: str, replacements: int, on_output) -> Path:
        """Write a file under the next free name, never over one that exists."""
        while True:
            path = folder / self._free_name(folder, stem, suffix, claimed)
            try:
                self._write_text(path, body, replacements)
            except FileExistsError:
                if not os.path.lexists(path):
                    raise
                continue   # it appeared since the name was chosen
            except Exception:
                # The name was free, so a half-written file is this run's.
                self._remove_partial(path, on_output)
                raise
            claimed.add(path.name.lower())
            on_output(path)
            return path

    def _replace_output(self, path: Path, body: str, replacements: int, on_output) -> None:
        """Swap in a file the user agreed to replace. It stays until the new one is whole."""
        partial = path.with_name(f".{uuid.uuid4().hex}.partial")
        try:
            self._write_text(partial, body, replacements)
            os.replace(partial, path)
        except Exception:
            self._remove_partial(partial, on_output)
            raise
        on_output(path)

    @staticmethod
    def _remove_partial(path: Path, on_output) -> None:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            on_output(path)   # so the clean-up screen can offer it

    @staticmethod
    def _write_text(path: Path, body: str, replacements: int = 0) -> None:
        # Deliberately no source filename: documents are routinely named after
        # the student ("Billy Bob Support Report.pdf"), so naming the original
        # here would print the very name the rest of the file removed. The
        # original-to-output mapping lives in the key file instead.
        if replacements:
            header = (
                "De-identified copy — names and personal details have been "
                "replaced with labels such as [Student] and [Teacher 1].\n"
            )
        else:
            # Claiming a de-identified copy when nothing was replaced would be a
            # lie the filename already half-tells. Say so plainly instead.
            header = (
                "WARNING — NOTHING WAS REPLACED IN THIS FILE.\n"
                "No personal information was detected, so this is the document's "
                "text exactly as it was.\n"
                "Read it before sharing it or pasting it anywhere.\n"
            )
        header += f"{'=' * 70}\n\n"
        # 'x' refuses a name that is taken, a link included.
        with open(path, 'x', encoding='utf-8') as f:
            f.write(header + body)

    # ── Key file ─────────────────────────────────────────────────────────

    @staticmethod
    def _key_text(pmap: PseudonymMap, rows: List[Tuple[str, str, Optional[str]]] = (),
                  shares_output_folder: bool = False) -> str:
        """rows: original file name, what it became, what the log calls it."""
        entries = pmap.key_entries()
        now = datetime.now()
        lines = [
            "DO NOT UPLOAD THIS FILE",
            "=" * 70,
            "This file turns the labels in the de-identified documents back into",
            "real names. Keep it private. Never upload it, paste it into an AI",
            "tool, or store it with the de-identified copies.",
            "",
        ]

        if shares_output_folder:
            lines.extend([
                "!! Your output folder also holds your ORIGINAL documents and",
                "!! this key. Do not share the folder itself.",
                "!! Send the individual .txt files instead.",
                "",
            ])

        lines.extend([
            f"Created: {now.strftime('%Y-%m-%d %H:%M:%S')}",
        ])
        if entries:
            lines.extend(["", "LABEL  ->  REAL NAME", "-" * 70])
        width = max((len(label) for label, _ in entries), default=0)
        for label, real_name in entries:
            lines.append(f"{label.ljust(width)}  ->  {real_name}")

        notes = pmap.ambiguity_notes()
        if notes:
            lines.extend([
                "",
                "NAMES SHARED BY MORE THAN ONE PERSON",
                "-" * 70,
                "Where a name on its own could mean more than one person, this is",
                "how it was labelled. Worth checking if the AI's reading looks odd.",
                "",
            ])
            lines.extend(f"- {note}" for note in notes)

        if rows:
            lines.extend([
                "",
                "WHICH FILE CAME FROM WHICH",
                "-" * 70,
            ])
            width = max(len(original) for original, _, _ in rows)
            for original, produced, reference in rows:
                called = f"   (in the log: {reference})" if reference else ""
                lines.append(f"{original.ljust(width)}  ->  {produced}{called}")

        lines.append("")
        lines.append("END OF KEY")

        return "\n".join(lines)

    @staticmethod
    def _create_key_file(folder_path: Path, text: str) -> Path:
        stem = f"{KEY_FILE_PREFIX} {datetime.now().strftime('%Y-%m-%d %H%M%S')}"
        key_path = folder_path / f"{stem}.txt"
        counter = 2
        while True:
            created = False
            try:
                # 'x' never replaces a file: two runs can share a second.
                with open(key_path, 'x', encoding='utf-8') as f:
                    created = True
                    f.write(text)
                return key_path
            except FileExistsError:
                key_path = folder_path / f"{stem} ({counter}).txt"
                counter += 1
            except OSError as e:
                if created:
                    key_path.unlink(missing_ok=True)
                raise KeyFolderNotWritableError(
                    "Saving failed: the name key cannot be written to the folder "
                    "that holds the original documents. Nothing was processed."
                ) from e

    @classmethod
    def _finish_key_file(cls, key_path: Path, pmap: PseudonymMap, rows: List,
                         has_references: bool, shares_output_folder: bool) -> Optional[Path]:
        """Add which file became which, or drop a key that would say nothing."""
        try:
            if not pmap.key_entries() and not has_references:
                key_path.unlink(missing_ok=True)
                return None
            text = cls._key_text(pmap, rows, shares_output_folder)
            RedactionLogger._replace_file(
                key_path, text.replace("\n", os.linesep).encode('utf-8'),
                stat.S_IMODE(key_path.stat().st_mode))
        except OSError as e:
            raise KeyFolderNotWritableError(
                "Saving failed: the name key could not be finished, so the "
                "de-identified copies made in this run were removed. Check that "
                "the folder holding the originals has space and try again."
            ) from e
        return key_path
