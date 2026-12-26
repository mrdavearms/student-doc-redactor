"""
Pydantic request/response models for the FastAPI backend.
These translate between JSON-friendly shapes and the service layer's dataclasses.
"""

import errno
import os

from pydantic import AfterValidator, BaseModel
from pydantic_core import PydanticCustomError
from typing import Annotated, Dict, List, Optional

UNUSABLE_PATH = "unusable_path"


def _usable_path(value: str) -> str:
    """
    Refuse what no file can be called: a NUL, half a character, too long a
    name. Each made some later step raise, a few of them half way through.
    Whether the file exists is for the route to say.
    """
    # Windows reports too long a name as "not found", so measure it here.
    if os.name == "nt" and any(
            len(part.encode("utf-16-le", "surrogatepass")) > 2 * 255
            for part in value.replace("/", "\\").split("\\")):
        raise PydanticCustomError(UNUSABLE_PATH, "unusable path")
    try:
        os.lstat(value)
    except ValueError:
        raise PydanticCustomError(UNUSABLE_PATH, "unusable path") from None
    except OSError as e:
        if e.errno == errno.ENAMETOOLONG:
            raise PydanticCustomError(UNUSABLE_PATH, "unusable path") from None
    return value


# For every path in a request. /api/preview keeps a plain string: it answers
# 403 to anything it did not offer.
RequestPath = Annotated[str, AfterValidator(_usable_path)]


# ── Dependency Check ──────────────────────────────────────────────────────

class DependencyStatusResponse(BaseModel):
    libreoffice_ok: bool
    libreoffice_message: str
    tesseract_ok: bool
    tesseract_message: str = ""
    can_convert_word: bool
    ner_ok: bool = False
    ner_message: str = ""


# ── Folder Processing (Conversion) ────────────────────────────────────────

class ProcessFolderRequest(BaseModel):
    folder_path: RequestPath


class ProcessFileRequest(BaseModel):
    """Single-document mode — one file instead of a whole folder."""
    file_path: RequestPath


class SkippedFile(BaseModel):
    """An entry in the folder that was not looked at."""
    name: str
    reason: str  # 'unsupported_type' | 'subfolder' | 'hidden_or_lock'


class PreparedDocument(BaseModel):
    """One entry of pdf_files or converted_files, and the file it came from."""
    path: str
    # Of the file in the user's folder, before it was read. A change in either
    # means it was edited since.
    source_size: Optional[int] = None
    source_mtime_ns: Optional[int] = None


class ConversionResultsResponse(BaseModel):
    pdf_files: List[str]
    converted_files: List[str]
    failed_conversions: List[Dict[str, str]]  # [{path, reason}]
    documents: List[PreparedDocument] = []
    password_protected: List[str]
    # Not in any of the counts below.
    skipped_files: List[SkippedFile] = []
    total_files: int
    processable_count: int
    flagged_count: int


# ── PII Detection ─────────────────────────────────────────────────────────

class DetectPIIRequest(BaseModel):
    pdf_paths: List[RequestPath]
    student_name: str
    parent_names: List[str] = []
    family_names: List[str] = []
    organisation_names: List[str] = []


class DetectTextRequest(BaseModel):
    """Detection over pasted text. No document, no folder."""
    text: str
    student_name: str
    parent_names: List[str] = []
    family_names: List[str] = []
    organisation_names: List[str] = []


class CleanTextRequest(BaseModel):
    """
    Shared body for the paste pathway's people, labels and clean endpoints.

    Carries no folder_path: a paste has no folder, and the renderer must never
    fabricate one. The endpoints build the synthetic request themselves.
    """
    mode: str  # 'redact' | 'deidentify'
    student_name: str
    selected_keys: List[str]  # ["<pasted-text>_<idx>", ...]
    parent_names: List[str] = []
    family_names: List[str] = []
    organisation_names: List[str] = []
    person_roles: Dict[str, str] = {}
    person_custom_labels: Dict[str, str] = {}
    ignored_people: List[str] = []


class KeyEntry(BaseModel):
    """One label-to-name row. RESPONSE ONLY — re-identifies a person."""
    label: str
    real_name: str


class CleanTextResponse(BaseModel):
    text: str
    replacements: int
    leftovers: List[str] = []
    key_entries: List[KeyEntry] = []
    ambiguity_notes: List[str] = []
    leftover_name_warnings: List[str] = []
    # A selected name may still stand there with its letters spaced out.
    check_by_eye: bool = True


class SaveTextRequest(BaseModel):
    """
    Write cleaned text to a path the user chose in a native dialog.

    The text comes back from the client rather than the cache so what is saved
    is byte-for-byte what the user was shown and approved.
    """
    text: str
    path: RequestPath
    kind: str  # 'pdf' | 'txt'


class SaveTextResponse(BaseModel):
    path: str
    # Distinct characters from the user's own text that the PDF's font could
    # not display (they show up as "?" in the saved file). Always empty for
    # .txt saves, which use UTF-8 directly and have no such limitation.
    unsupported_characters: List[str] = []


class PIIMatchResponse(BaseModel):
    text: str
    category: str
    confidence: float
    confidence_label: str
    page_num: int
    line_num: int
    context: str
    source: str
    bbox: Optional[List[float]] = None
    # A name that is also an ordinary word ("Young"): matched only when not
    # all lowercase (case_rules). The review screen badges it.
    common_word: bool = False
    # Typed in for another document and added to this one as well.
    added_everywhere: bool = False


class DocumentPIIResponse(BaseModel):
    path: str
    filename: str
    matches: List[PIIMatchResponse]
    ocr_pages: List[int]
    # Pages (1-based) holding something nobody could read. When there are any,
    # an empty `matches` does NOT mean the document is clean.
    unread_pages: List[int] = []
    not_fully_checked: bool = False


class FailedDocument(BaseModel):
    """A document detection could not read. Shown on the review screen."""
    path: str
    filename: str
    reason: str


class DetectionResultsResponse(BaseModel):
    documents: List[DocumentPIIResponse]
    total_matches: int
    failed_documents: List[FailedDocument] = []


class DiscardResponse(BaseModel):
    discarded: int
    # True: a run is still reading the data, which goes as soon as it ends.
    # Left out otherwise.
    pending: Optional[bool] = None


class AddManualPIIRequest(BaseModel):
    doc_path: str
    text: str
    page_num: int  # 1-indexed, matches PIIMatch.page_num convention
    category: str = "Manual"
    # The item was typed in for another document and added to this one as well.
    added_everywhere: bool = False


class AddManualPIIResponse(BaseModel):
    match: PIIMatchResponse
    index: int


# ── Redaction ─────────────────────────────────────────────────────────────

class RedactRequest(BaseModel):
    folder_path: RequestPath
    student_name: str
    documents: List[RequestPath]  # PDF paths
    selected_keys: List[str]  # ["<doc_path>_<idx>", ...]
    folder_action: Optional[str] = None  # 'overwrite' | 'new' | None
    custom_output_path: Optional[RequestPath] = None  # User-chosen output folder
    # User-chosen output filename from the Save As dialog (single document only)
    custom_output_filename: Optional[RequestPath] = None
    parent_names: List[str] = []
    family_names: List[str] = []
    organisation_names: List[str] = []
    redact_header_footer: bool = False


class DocumentResultResponse(BaseModel):
    document_name: str
    # The input path, as sent in RedactRequest.documents. document_name is
    # not unique across a folder (Report.docx converts to Report.pdf).
    source_path: str
    output_path: Optional[str]
    success: bool
    items_redacted: int
    verification_failures: List[str]
    ocr_warnings: List[str]
    error_message: Optional[str] = None
    quarantine_path: Optional[str] = None
    # `success` can be True while this is True: a verified file was written,
    # but the pages listed were never read.
    not_fully_checked: bool = False
    unread_pages: List[int] = []
    # Selected items nothing was removed for. More than 0 also sets
    # not_fully_checked.
    unmatched_selections: int = 0
    # The output file's own name may still name somebody who was ticked.
    name_may_be_in_file_name: bool = False
    # The document failed and an older file, not made by this run, is still
    # there under a name its copy could have had. The warning names the file.
    stale_output_exists: bool = False
    stale_output_warning: Optional[str] = None
    # The document succeeded, and older copies of it, not made by this run, are
    # in the same folder. earlier_output_name is the first of the names.
    earlier_output_exists: bool = False
    earlier_output_name: Optional[str] = None
    earlier_output_names: List[str] = []
    # Why the copy has another name than expected: a file with that name
    # appeared in the output folder during the run.
    output_name_note: Optional[str] = None


class OcrWarning(BaseModel):
    """
    One document's count of PII items that sat on scanned (image-only) pages.

    A typed model, NOT Dict[str, int]: the dict form claimed both values were
    ints, so the str filename failed validation and every redaction of a
    scanned document returned a 500 instead of its results.
    """
    filename: str
    count: int


class RedactionResultsResponse(BaseModel):
    redacted_folder: str
    document_results: List[DocumentResultResponse]
    log_content: str
    log_path: Optional[str] = None
    total_documents: int
    successfully_redacted: int
    verification_failures: List[Dict[str, str]]  # [{filename, message}]
    ocr_warnings: List[OcrWarning]
    cancelled: bool = False
    output_folder_holds_originals: bool = False
    # Set when the log could not be saved (log_path is None).
    log_warning: Optional[str] = None
    # Names of half-checked copies an earlier run left in the output folder.
    leftover_unverified_files: List[str] = []


# ── De-identification ────────────────────────────────────────────────────

class DeidentifyRequestBody(BaseModel):
    """
    Same inputs as a redaction run. redact_header_footer is kept and
    reinterpreted: it drops header/footer-zone text from the output instead of
    blanking those zones in a PDF.
    """
    folder_path: RequestPath
    student_name: str
    documents: List[RequestPath]
    selected_keys: List[str]  # ["<doc_path>_<idx>", ...]
    folder_action: Optional[str] = None
    custom_output_path: Optional[RequestPath] = None
    custom_output_filename: Optional[RequestPath] = None
    parent_names: List[str] = []
    family_names: List[str] = []
    organisation_names: List[str] = []
    redact_header_footer: bool = False
    # Answers from the "Who's who?" screen, keyed by discovered full name.
    person_roles: Dict[str, str] = {}
    person_custom_labels: Dict[str, str] = {}
    ignored_people: List[str] = []


class PersonInfoResponse(BaseModel):
    """One person for the classification screen.

    Carries a REAL NAME by construction — response only. Never written to disk,
    never into the audit log.
    """
    full_name: str
    label: str
    role: str
    custom_label: Optional[str] = None
    suggested_role: str
    confidence: str          # 'likely' | 'possible' | 'unknown' | 'entered'
    evidence: str = ""
    snippet: str = ""
    occurrences: int = 0
    source: str              # 'entered' | 'detected'


class PeopleResponse(BaseModel):
    people: List[PersonInfoResponse]
    roles: List[Dict[str, str]]   # [{key, label}] for the dropdown, in order


class LabelPreviewResponse(BaseModel):
    labels: Dict[str, str]        # full_name -> label under the proposal


class DeidentifyDocumentResultResponse(BaseModel):
    document_name: str
    output_path: Optional[str]
    success: bool
    items_replaced: int
    verification_failures: List[str]
    ocr_warnings: List[str]
    # Images can't carry into a text output, so their content is absent rather
    # than de-identified — surfaced so the omission isn't silent.
    image_warnings: List[str] = []
    # Real names by construction (post-run NER sweep) — response-only, never
    # logged or written to any file.
    leftover_name_warnings: List[str] = []
    error_message: Optional[str] = None
    quarantine_path: Optional[str] = None
    # As on DocumentResultResponse: can be True while success is True.
    not_fully_checked: bool = False
    unread_pages: List[int] = []
    # As on DocumentResultResponse.
    stale_output_exists: bool = False
    stale_output_warning: Optional[str] = None
    earlier_output_exists: bool = False
    earlier_output_name: Optional[str] = None
    earlier_output_names: List[str] = []


class DeidentifyResultsResponse(BaseModel):
    output_folder: str
    # Written next to the ORIGINALS, never into output_folder — everything in
    # the output folder must stay safe to upload.
    key_file_path: Optional[str] = None
    key_file_name: Optional[str] = None  # unique per run
    # True when the user chose to write output into the folder holding the
    # originals. The folder then contains the originals and the key too, so the
    # UI must warn instead of reassuring.
    output_folder_holds_originals: bool = False
    document_results: List[DeidentifyDocumentResultResponse]
    log_content: str
    log_path: Optional[str] = None
    total_documents: int
    successfully_deidentified: int
    verification_failures: List[Dict[str, str]]  # [{filename, message}]
    ocr_warnings: List[OcrWarning]
    cancelled: bool = False


class RunProgressResponse(BaseModel):
    """How far the current redact or de-identify run has got. No names."""
    running: bool
    # 'idle' | 'starting' | 'redacting' | 'deidentifying' | 'checking'
    phase: str
    document_index: int   # from 1; 0 before the first document
    document_count: int
    page: Optional[int] = None        # from 1; None when not known
    page_count: Optional[int] = None


class ReadOutputRequest(BaseModel):
    output_folder: RequestPath
    file_path: RequestPath


class ReadOutputResponse(BaseModel):
    content: str


# ── Preview ──────────────────────────────────────────────────────────────

class PreviewRequest(BaseModel):
    pdf_path: str
    page_num: int  # 0-indexed


class PreviewResponse(BaseModel):
    image_base64: str
    total_pages: int
    page_num: int


# ── Utility ───────────────────────────────────────────────────────────────

class OpenFolderRequest(BaseModel):
    folder_path: RequestPath


class HealthResponse(BaseModel):
    status: str
    version: str
    # HMAC-SHA256(token, X-Health-Nonce), hex. Lets the Electron launcher tell
    # its own freshly-spawned backend apart from an orphan (or a second copy of
    # the app) already holding the port, without ever sending the token. None
    # when no token is configured or the nonce is missing or malformed.
    proof: Optional[str] = None


# ── Cleanup ──────────────────────────────────────────────────────────────

class CleanupListRequest(BaseModel):
    output_path: RequestPath


class CleanupListResponse(BaseModel):
    files: List[str]


class CleanupRequest(BaseModel):
    output_folder: RequestPath
    file_paths: List[RequestPath]


class CleanupFailure(BaseModel):
    path: str
    reason: str


class CleanupResponse(BaseModel):
    deleted: List[str]
    failed: List[CleanupFailure]
