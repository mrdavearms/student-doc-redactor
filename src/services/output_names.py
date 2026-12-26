"""
What both pathways need to know about the files a run reads and writes.

Framework-agnostic: no FastAPI imports.
"""

import hashlib
import os
from pathlib import Path
from typing import Optional

# The longest ending a generated stem can be given.
LONGEST_ENDING = len("_999_redacted.CHECKING_99.UNVERIFIED.pdf")

CHANGED_SINCE_SCAN = (
    "This file was changed after it was scanned, so no copy was made. "
    "Start again so the new version is scanned."
)


def fit_stem(stem: str, folder: Path, ending: int = LONGEST_ENDING,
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


def file_digest(path: Path) -> Optional[str]:
    """What is in the file now, or None when it cannot be read. Not its date:
    a sync program can change that and nothing else."""
    try:
        with open(path, "rb") as f:
            return hashlib.file_digest(f, "sha256").hexdigest()
    except OSError:
        return None


def changed_since_scan(path: Path, text_data: dict) -> bool:
    """Nobody reviewed what was added since. A file that cannot be read is
    left for the run itself to report."""
    scanned, now = text_data.get("source_digest"), file_digest(path)
    return bool(scanned and now) and scanned != now
