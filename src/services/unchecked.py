"""
What a run could not check, worded once for both pathways.

Framework-agnostic: no FastAPI imports.
"""

from typing import Dict, Iterable, List

# Logged when a run does not know which files were left out (the app's engine
# restarted, say). Silence would read as "nothing was left out".
UNPROCESSED_UNKNOWN_NAME = "(other files)"
UNPROCESSED_UNKNOWN_REASON = (
    "NOT KNOWN: the list of files that could not be opened or read was not "
    "available for this run. Compare the output with the original folder."
)


def unread_pages(text_data: Dict) -> List[int]:
    """
    Pages (1-based) holding anything nobody could read: pictures, and pages
    with something on them where OCR found no words.
    """
    return sorted(set(text_data.get('unread_pages') or [])
                  | set(text_data.get('ocr_empty_pages') or [])
                  | set(text_data.get('unread_image_pages') or []))


def page_list(pages: Iterable[int]) -> str:
    """'page 2' or 'pages 2, 5'."""
    pages = list(pages)
    return f"page{'s' if len(pages) > 1 else ''} {', '.join(str(p) for p in pages)}"
