"""
What a run could not check, worded once for both pathways.

Framework-agnostic: no FastAPI imports.
"""

from typing import Dict, Iterable, List

from src.core.redactor import may_be_spelt_out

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


def picture_note(text_data: Dict) -> str:
    """
    One line about scanned pages and pictures bigger than a logo, or "". What
    OCR missed there cannot be known, so this is said whenever there is one.
    It does not make a document "not fully checked".
    """
    pages = sorted(set(text_data.get('ocr_pages') or [])
                   | set(text_data.get('picture_pages') or []))
    if not pages:
        return ""
    return (f"Look at the pictures on {page_list(pages)}: words in them that are slanted, "
            f"upside down, pale or handwritten may have been missed.")


def spelt_out_pages(text_data: Dict, selected_texts: Iterable[str]) -> List[int]:
    """Pages where a selected name may stand in a form no stage removes."""
    texts = list(dict.fromkeys(selected_texts))
    return [number for number, page in sorted((text_data.get('pages') or {}).items())
            if may_be_spelt_out(
                texts, f"{page.get('text') or ''}\n{page.get('image_text') or ''}")]


def spelt_out_message(pages: List[int]) -> str:
    # No name: the de-identify log must not hold one.
    return (f"a selected name may still be readable on {page_list(pages)}, with its letters "
            f"spaced out or split over two boxes. Check by eye before sharing.")
