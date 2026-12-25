"""
Older outputs a run finds in its output folder, worded once for both pathways.

They are the user's files, so nothing here deletes one. They must not be taken
for this run's result.

Framework-agnostic: no FastAPI imports.
"""

from typing import List

# For the de-identify audit log, which can be shared: no file name, because a
# name typed into a Save As box may hold the student's.
OLDER_FILE_LOG_REASON = (
    "OLDER FILE LEFT IN PLACE: a file this run did not make is still in the "
    "output folder under a name this document's copy would have. It has not "
    "been checked, so do not share it as the de-identified copy."
)


def stale_warning(names: List[str], kind: str) -> str:
    """For the screen, when the document failed. kind: 'redacted', 'de-identified'."""
    if len(names) == 1:
        return (f"An older file named {names[0]} is still in the output folder. "
                "It was NOT made by this run and has not been checked, so "
                f"do not share it as the {kind} copy.")
    return (f"Older files named {', '.join(names)} are still in the output folder. "
            "They were NOT made by this run and have not been checked, so "
            f"do not share them as the {kind} copy.")
