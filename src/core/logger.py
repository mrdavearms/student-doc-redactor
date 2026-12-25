"""
Redaction Logger
Generates detailed audit logs of all redaction operations.
"""

import os
import stat
import tempfile
from pathlib import Path
from datetime import datetime
from typing import List, Dict, Optional
from dataclasses import dataclass

@dataclass
class LogEntry:
    """Single redaction log entry"""
    document_name: str
    output_name: str
    page_num: int
    line_num: int
    text: str
    category: str
    confidence: float
    notes: str = ""

class RedactionLogger:
    """Creates detailed audit logs for redaction operations"""

    def __init__(self, folder_path: Path, student_name: str,
                 operation: str = "REDACTION", verb: str = "redacted"):
        self.folder_path = folder_path
        self.student_name = student_name
        # De-identification reuses this logger. Defaults keep the redact log
        # byte-for-byte as it was; only the two words that would otherwise be
        # wrong in the other pathway are parameterised.
        self.operation = operation
        self.verb = verb
        # When set, shown on the "Folder:" line instead of the real path.
        # folder_path stays the real location, because save_log writes there.
        self.display_folder: Optional[str] = None
        self.log_entries: List[LogEntry] = []
        self.flagged_files: List[tuple] = []
        self.total_documents = 0
        self.successfully_redacted = 0
        self.cancelled = False

    def add_entry(self, entry: LogEntry):
        """Add a log entry"""
        self.log_entries.append(entry)

    def add_flagged_file(self, filename: str, reason: str):
        """Add a file flagged for manual review"""
        self.flagged_files.append((filename, reason))

    def set_totals(self, total: int, successful: int):
        """Set document totals"""
        self.total_documents = total
        self.successfully_redacted = successful

    def set_cancelled(self, cancelled: bool = True):
        """Mark the run as user-cancelled so the audit log says so."""
        self.cancelled = cancelled

    def generate_log(self) -> str:
        """
        Generate the complete log file content

        Returns:
            Log file content as string
        """
        lines = []

        # The redact log lists every removed name word for word and sits beside
        # the originals. De-identification's log holds labels only, so it does
        # not get this line (rule 43).
        if self.operation == "REDACTION":
            lines.append(
                "PRIVATE: this log contains the names that were removed. "
                "Do not share it."
            )
            lines.append("")

        # Header
        lines.append(f"STUDENT DOC REDACTOR - {self.operation} LOG")
        lines.append("=" * 61)
        lines.append(f"Folder: {self.display_folder or self.folder_path}")
        lines.append(f"Student: {self.student_name}")
        lines.append(f"Processed: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
        lines.append(f"Total documents: {self.total_documents}")
        lines.append(f"Successfully {self.verb}: {self.successfully_redacted}")
        lines.append(f"Flagged for manual review: {len(self.flagged_files)}")
        if self.cancelled:
            lines.append(
                f"RUN CANCELLED BY USER — {self.successfully_redacted} of "
                f"{self.total_documents} documents were processed"
            )
        lines.append("")

        # Group entries by document
        docs = {}
        for entry in self.log_entries:
            key = (entry.document_name, entry.output_name)
            if key not in docs:
                docs[key] = []
            docs[key].append(entry)

        # Write document sections
        for (doc_name, output_name), entries in docs.items():
            lines.append(f"DOCUMENT: {doc_name} → {output_name}")
            lines.append("─" * 76)

            # Sort entries by page and line
            entries.sort(key=lambda e: (e.page_num, e.line_num))

            for entry in entries:
                conf_label = 'high' if entry.confidence >= 0.8 else ('medium' if entry.confidence >= 0.5 else 'low')
                line = f"Page {entry.page_num}, Line {entry.line_num}: \"{entry.text}\" [{entry.category}] [{conf_label} confidence]"
                lines.append(line)

                if entry.notes:
                    lines.append(f"    Note: {entry.notes}")

            lines.append("")

        # Flagged files section
        if self.flagged_files:
            lines.append("FLAGGED FOR MANUAL REVIEW")
            lines.append("─" * 25)
            for filename, reason in self.flagged_files:
                lines.append(f"- {filename}: {reason}")
            lines.append("")

        # Footer
        lines.append("END OF LOG")

        return "\n".join(lines)

    def save_log(self, filename: str = "redaction_log.txt") -> Path:
        """
        Save the log to a file.

        The redact log keeps earlier runs: this run goes on top, so the file
        always opens with the PRIVATE line (rule 50). De-identification's log
        still holds one run.

        Args:
            filename: Name of log file

        Returns:
            Path to saved log file
        """
        log_path = self.folder_path / filename
        log_content = self.generate_log()

        # lexists: a dangling link must not be written through either.
        if self.operation == "REDACTION" and os.path.lexists(log_path):
            self._write_above_earlier_runs(log_path, log_content.encode('utf-8'))
            return log_path

        with open(log_path, 'w', encoding='utf-8') as f:
            f.write(log_content)

        return log_path

    @staticmethod
    def _write_above_earlier_runs(log_path: Path, new_run: bytes) -> None:
        """
        Replace the log with this run followed by what it already held.

        Bytes, so an old log in any encoding is carried over untouched.
        Written to a temporary file and swapped in, so a failure part-way
        leaves the earlier record as it was. mkstemp makes that file private
        to this user under a name nobody can guess: it holds real names.

        A log that is a symlink (or anything but an ordinary file) is not
        read, since that would copy some other file into the log, and not
        written through: os.replace swaps out the link itself.
        """
        earlier, mode = b"", None
        if stat.S_ISREG(os.lstat(log_path).st_mode):
            # O_NOFOLLOW and the second check cover a swap since lstat.
            # Windows has no O_NOFOLLOW, and needs O_BINARY.
            fd = os.open(log_path, os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0)
                         | getattr(os, 'O_BINARY', 0))
            with os.fdopen(fd, 'rb') as f:
                info = os.fstat(f.fileno())
                if stat.S_ISREG(info.st_mode):
                    earlier = b"\n\n\n" + f.read()
                    mode = stat.S_IMODE(info.st_mode)

        fd, partial = tempfile.mkstemp(
            dir=log_path.parent, prefix=".redaction_log.", suffix=".partial")
        try:
            with os.fdopen(fd, 'wb') as f:
                f.write(new_run + earlier)
            if mode is not None:
                os.chmod(partial, mode)
            os.replace(partial, log_path)
        except BaseException:
            try:
                os.unlink(partial)
            except OSError:
                pass
            raise

    def get_summary_stats(self) -> Dict:
        """
        Get summary statistics for the log

        Returns:
            Dictionary with summary statistics
        """
        # Count by category
        category_counts = {}
        for entry in self.log_entries:
            category_counts[entry.category] = category_counts.get(entry.category, 0) + 1

        # Count by confidence (bucket into high/medium/low)
        confidence_counts = {}
        for entry in self.log_entries:
            label = 'high' if entry.confidence >= 0.8 else ('medium' if entry.confidence >= 0.5 else 'low')
            confidence_counts[label] = confidence_counts.get(label, 0) + 1

        return {
            'total_redactions': len(self.log_entries),
            'total_documents': self.total_documents,
            'successful_documents': self.successfully_redacted,
            'flagged_files': len(self.flagged_files),
            'category_breakdown': category_counts,
            'confidence_breakdown': confidence_counts
        }
