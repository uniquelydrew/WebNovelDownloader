import os
import sys
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QTreeWidget

from gui.adapters.tree_adapter import TreeAdapter


class TreeAdapterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_export_ignores_checked_chapters_below_unchecked_volume(self):
        tree = QTreeWidget()
        adapter = TreeAdapter(tree)
        adapter.populate_from_payload(
            {
                "series_title": "Demo",
                "volumes": [
                    {"title": "Volume 1", "chapters": [{"title": "One", "url": "https://example.test/1"}]},
                    {"title": "Volume 2", "chapters": [{"title": "Two", "url": "https://example.test/2"}]},
                ],
            }
        )

        root = adapter.root_item()
        first_volume = root.child(0)
        second_volume = root.child(1)
        first_volume.setCheckState(0, Qt.Checked)
        first_volume.child(0).setCheckState(0, Qt.Checked)

        # Reproduce stale descendant state from an old workspace selection.
        second_volume.setCheckState(0, Qt.Unchecked)
        second_volume.child(0).setCheckState(0, Qt.Checked)

        payload = adapter.collect_export_payload()
        state = adapter.collect_selection_state()

        self.assertEqual(payload["total_chapters"], 1)
        self.assertEqual([chapter["url"] for chapter in payload["chapters"]], ["https://example.test/1"])
        self.assertEqual(state, {"selected_volume_indices": [1], "selected_chapter_urls": []})
