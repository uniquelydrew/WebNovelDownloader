import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from export.bundle import VolumeExportBundle
from export.service import ExportService
from models.chapter import Chapter
from models.metadata import SeriesMetadata
from models.volume import Volume


class ExportServiceTests(unittest.TestCase):
    def test_text_export_creates_single_document(self):
        bundle = VolumeExportBundle(
            metadata=SeriesMetadata(title="Demo Series"),
            volume=Volume(index=1, title="Volume 1"),
            chapters=[
                Chapter("Demo Series", 1, "Volume 1", 1, "Chapter 1", "https://example.test/ch1", "First paragraph."),
                Chapter("Demo Series", 1, "Volume 1", 2, "Chapter 2", "https://example.test/ch2", "Second paragraph."),
            ],
        )
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(ExportService().export_volume(bundle, tmp, "txt"))
            self.assertEqual(output.suffix, ".txt")
            self.assertTrue(output.is_file())
            text = output.read_text(encoding="utf-8")
            self.assertIn("Chapter 1", text)
            self.assertIn("Second paragraph.", text)
