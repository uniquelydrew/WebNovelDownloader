from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QThread, Signal

from workspaces.epub_project import WorkspaceTaskCancelled


class WorkspaceTaskWorker(QThread):
    """Runs cached-workspace maintenance without freezing the GUI."""

    progress = Signal(int, int, str)
    finished = Signal(bool, object)

    def __init__(self, task: Callable[[Callable[[int, int, str], None], Callable[[], bool]], dict]):
        super().__init__()
        self._task = task

    def cancel(self) -> None:
        """Request cancellation at the next safe checkpoint in the workspace job."""
        self.requestInterruption()

    def run(self) -> None:
        try:
            result = self._task(
                lambda done, total, message: self.progress.emit(done, total, message),
                self.isInterruptionRequested,
            )
        except Exception as exc:
            self.finished.emit(False, f"{type(exc).__name__}: {exc}")
            return
        self.finished.emit(True, result)
