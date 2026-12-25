"""
Conversion Service
Handles dependency checking and document conversion (Word -> PDF).
Framework-agnostic — no Streamlit imports.
"""

import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from src.core.document_converter import DocumentConverter
from src.core.text_extractor import TextExtractor

# Asking for the version takes well under a second. The rest is for a first
# start that a virus scanner holds up.
TESSERACT_CHECK_SECONDS = 15


@dataclass
class DependencyStatus:
    """Status of external dependencies"""
    libreoffice_ok: bool
    libreoffice_message: str
    tesseract_ok: bool
    tesseract_message: str = ""

    @property
    def can_convert_word(self) -> bool:
        return self.libreoffice_ok


@dataclass
class ConversionResults:
    """Results from processing a folder of documents"""
    pdf_files: List[Path] = field(default_factory=list)
    converted_files: List[Path] = field(default_factory=list)
    failed_conversions: List[Tuple[Path, str]] = field(default_factory=list)
    password_protected: List[Path] = field(default_factory=list)
    # Entries nobody looked at: [{'name': str, 'reason': 'unsupported_type' |
    # 'subfolder' | 'hidden_or_lock'}]. Not in any of the counts below.
    skipped_files: List[Dict[str, str]] = field(default_factory=list)
    # (size, time last changed) of the file the user chose, by the path in
    # pdf_files or converted_files. None if it could not be read.
    source_stats: Dict[Path, Optional[Tuple[int, int]]] = field(default_factory=dict)

    @property
    def total_files(self) -> int:
        return (
            len(self.pdf_files)
            + len(self.converted_files)
            + len(self.failed_conversions)
            + len(self.password_protected)
        )

    @property
    def processable_count(self) -> int:
        return len(self.pdf_files) + len(self.converted_files)

    @property
    def flagged_count(self) -> int:
        return len(self.failed_conversions) + len(self.password_protected)

    @property
    def all_processable_pdfs(self) -> List[Path]:
        return self.pdf_files + self.converted_files


class ConversionService:
    """Checks dependencies and converts documents in a folder."""

    def __init__(self):
        self._converter = DocumentConverter()

    def check_dependencies(self) -> DependencyStatus:
        """Check all external dependencies and return their status."""
        lo_ok, lo_msg = self._converter.check_libreoffice_installed()
        tess_ok, tess_msg = self._check_tesseract()

        return DependencyStatus(
            libreoffice_ok=lo_ok,
            libreoffice_message=lo_msg,
            tesseract_ok=tess_ok,
            tesseract_message=tess_msg,
        )

    @staticmethod
    def _check_tesseract() -> Tuple[bool, str]:
        """
        (available, message). TextExtractor asks Tesseract for its version with
        no time limit, so it is made on a thread this can stop waiting for.
        """
        answer = []
        thread = threading.Thread(
            target=lambda: answer.append(TextExtractor().tesseract_available), daemon=True)
        thread.start()
        thread.join(TESSERACT_CHECK_SECONDS)
        if thread.is_alive():
            return False, "Tesseract is not responding"
        if answer and answer[0]:
            return True, "Available"
        return False, "Not found"

    def process_file(self, file_path: Path) -> ConversionResults:
        """
        Process a single document: convert it if it is a Word file, check it if
        it is a PDF.

        Args:
            file_path: Path to the document

        Returns:
            ConversionResults with the one file in the appropriate list
        """
        raw = self._converter.process_file(file_path)

        return ConversionResults(
            pdf_files=raw['pdf_files'],
            converted_files=raw['converted_files'],
            failed_conversions=raw['failed_conversions'],
            password_protected=raw['password_protected'],
            skipped_files=raw['skipped_files'],
            source_stats=raw['source_stats'],
        )

    def process_folder(self, folder_path: Path) -> ConversionResults:
        """
        Process all documents in a folder: convert Word files, check PDFs.

        Args:
            folder_path: Path to the folder containing documents

        Returns:
            ConversionResults with categorised file lists
        """
        raw = self._converter.process_folder(folder_path)

        return ConversionResults(
            pdf_files=raw['pdf_files'],
            converted_files=raw['converted_files'],
            failed_conversions=raw['failed_conversions'],
            password_protected=raw['password_protected'],
            skipped_files=raw['skipped_files'],
            source_stats=raw['source_stats'],
        )
