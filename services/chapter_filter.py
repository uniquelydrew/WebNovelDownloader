from __future__ import annotations

import re


_TEASER_MARKER = re.compile(r"\bteaser\b", re.IGNORECASE)


def is_teaser_chapter_title(title: object) -> bool:
    """Return whether a chapter label denotes content not yet available to read."""
    return bool(_TEASER_MARKER.search(str(title or "")))


__all__ = ["is_teaser_chapter_title"]
