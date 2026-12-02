from __future__ import annotations

from export.base import BaseExporter
from export.bundle import VolumeExportBundle


class TextExporter(BaseExporter):
    """Write one portable plain-text document per exported volume."""

    def export(self, bundle: VolumeExportBundle, output_path: str) -> None:
        title = f"{bundle.metadata.title} - {bundle.volume.title}"
        parts = [title, "=" * len(title), ""]
        for chapter in bundle.chapters:
            parts.extend([chapter.chapter_title, "-" * len(chapter.chapter_title), chapter.text.strip(), ""])
        with open(output_path, "w", encoding="utf-8", newline="\n") as handle:
            handle.write("\n".join(parts).rstrip() + "\n")
