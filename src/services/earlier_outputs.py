"""
Older outputs a run finds in its output folder, worded once for both pathways.

They are the user's files, so nothing here deletes one. They must not be taken
for this run's result.

Framework-agnostic: no FastAPI imports.
"""

import re
from pathlib import Path
from typing import List, Optional, Sequence

from src.core.redactor import is_same_file

# For the de-identify audit log, which can be shared: no file name, because a
# name typed into a Save As box may hold the student's.
OLDER_FILE_LOG_REASON = (
    "OLDER FILE LEFT IN PLACE: a file this run did not make is still in the "
    "output folder under a name this document's copy could have. It may be an "
    "older copy or belong to another document. It has not been checked, so do "
    "not share it as the de-identified copy."
)


def stale_warning(names: List[str], kind: str) -> str:
    """For the screen, when the document failed. kind: 'redacted', 'de-identified'."""
    if len(names) == 1:
        return (f"A file with a similar name, {names[0]}, was already in the output "
                "folder. It may be an older copy or belong to another document. "
                "It was NOT made by this run and has not been checked, so "
                f"do not share it as the {kind} copy.")
    return (f"Files with a similar name, {', '.join(names)}, were already in the "
            "output folder. They may be older copies or belong to another document. "
            "They were NOT made by this run and have not been checked, so "
            f"do not share them as the {kind} copy.")


class EarlierOutputs:
    """
    What was in the output folder when the run started. Made before the first
    document, so nothing in it was written by this run.
    """

    def __init__(self, folder: Path, sources: Sequence[Path]):
        self._sources = sources
        self._files = [p for p in folder.iterdir() if p.is_file()]

    def of(self, stem: str, suffix: str, chosen_name: Optional[str] = None) -> List[Path]:
        """
        Files still there under a name this document's output could have: the
        generated one, with or without a number, or the name the user chose.

        A name is all there is to go by: every file named only after a student
        becomes "document_redacted.pdf", so a hit may be somebody else's.
        """
        # Ignoring case: "Report" and "REPORT" are one file on Windows and macOS.
        pattern = re.compile(rf"{re.escape(stem)}(?:_(\d+))?{re.escape(suffix)}",
                             re.IGNORECASE)
        found = []
        for path in self._files:
            hit = pattern.fullmatch(path.name)
            chosen = bool(chosen_name) and path.name.lower() == chosen_name.lower()
            if not (hit or chosen) or not path.exists():
                continue
            if any(is_same_file(path, source) for source in self._sources):
                continue
            number = int(hit.group(1) or 0) if hit else 0
            found.append((not chosen, number, path.name, path))
        return [path for *_, path in sorted(found)]
