from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)


class ChapterInspectionDialog(QDialog):
    """A compact, actionable audit trail for one chapter selection."""

    _ISSUE_LABELS = {
        "not_downloaded": "Not downloaded",
        "missing_file": "Missing cached file",
        "too_short": "Content looks incomplete",
        "paywall_artifact": "Paywall artifact",
    }

    def __init__(self, report: dict, remediate: Callable[[list[dict]], None], parent=None):
        super().__init__(parent)
        self._report = report
        self._remediate = remediate
        self.setWindowTitle("Chapter Inspection")
        self.setMinimumSize(720, 360)

        layout = QVBoxLayout(self)
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        layout.addWidget(self.summary)

        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["Issue", "Chapter", "Details"])
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setSelectionMode(QTableWidget.ExtendedSelection)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setColumnWidth(0, 170)
        self.table.setColumnWidth(1, 290)
        layout.addWidget(self.table, 1)

        actions = QHBoxLayout()
        self.retry_button = QPushButton("Re-download affected chapters")
        self.retry_button.clicked.connect(self._retry_affected)
        actions.addWidget(self.retry_button)
        actions.addStretch(1)
        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        buttons.rejected.connect(self.reject)
        actions.addWidget(buttons)
        layout.addLayout(actions)
        self._populate()

    def _populate(self) -> None:
        selected = int(self._report.get("selected") or 0)
        scanned = int(self._report.get("scanned") or 0)
        issues = list(self._report.get("issues") or [])
        resolved = int(self._report.get("resolved_since_last_inspection") or 0)
        if issues:
            self.summary.setText(
                f"Inspected {selected} selected chapter(s) ({scanned} cached). "
                f"{len(issues)} issue(s) need attention" + (f"; {resolved} resolved since the prior check." if resolved else ".")
            )
        else:
            self.summary.setText(f"Selection is healthy: {selected} selected chapter(s), {scanned} cached chapter(s) checked.")
        self.retry_button.setEnabled(bool(issues))
        self.table.setRowCount(len(issues))
        for row, issue in enumerate(issues):
            kind = str(issue.get("type") or "unknown")
            label = self._ISSUE_LABELS.get(kind, kind.replace("_", " ").title())
            detail = f"{int(issue['chars'])} characters" if kind == "too_short" and issue.get("chars") is not None else "Download again to refresh the cached chapter."
            for column, value in enumerate((label, str(issue.get("title") or "Untitled Chapter"), detail)):
                item = QTableWidgetItem(value)
                item.setData(Qt.UserRole, issue)
                if column == 0:
                    item.setForeground(QColor("#a65b00"))
                self.table.setItem(row, column, item)
        if issues:
            self.table.selectRow(0)

    def _retry_affected(self) -> None:
        issues = list(self._report.get("issues") or [])
        if issues:
            self._remediate(issues)
            self.accept()
