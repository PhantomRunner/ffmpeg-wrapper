"""Background adapters for application services."""
from collections.abc import Callable
from pathlib import Path
from threading import Event
from typing import Any

from PySide6.QtCore import QObject, Signal, Slot

from media_wrapper.application.errors import report_failure
from media_wrapper.application.inspection_batch import inspect_batch
from media_wrapper.application.media_service import MediaService
from media_wrapper.domain.inspection import OperationCancelled
from media_wrapper.infrastructure.download import DownloadError
from media_wrapper.infrastructure.ffmpeg.binary_resolver import Binaries


class InspectionWorker(QObject):
    """Every inspection record arrives through ``progress``."""
    finished = Signal(object)
    failed = Signal(str)
    progress = Signal(object)

    def __init__(self, binaries: Binaries, paths: tuple[Path, ...], cancel_event: Event) -> None:
        super().__init__()
        self.binaries, self.paths, self.cancel_event = binaries, paths, cancel_event

    @Slot()
    def run(self) -> None:
        try:
            inspect_batch(MediaService(self.binaries), self.paths, self.cancel_event, self.progress.emit)
            self.finished.emit(None)
        except Exception as error:  # noqa: BLE001 - worker boundary
            self.failed.emit(report_failure('Draft inspection', error))


class DownloadWorker(QObject):
    """Run ``action(event, progress)``; progress is reported once per percent, not once per block."""
    finished = Signal(object)
    failed = Signal(str)
    progress = Signal(object)

    def __init__(self, operation: str, event: Event, action: Callable[[Event, Callable[[float], None]], Any]) -> None:
        super().__init__()
        self.operation, self.cancel_event, self.action = operation, event, action
        self._percent = -1

    def _report(self, fraction: float) -> None:
        percent = int(fraction * 100)
        if percent != self._percent:
            self._percent = percent
            self.progress.emit(fraction)

    @Slot()
    def run(self) -> None:
        try:
            self.finished.emit(self.action(self.cancel_event, self._report))
        except OperationCancelled:
            self.failed.emit('')
        except DownloadError as error:
            self.failed.emit(str(error))
        except Exception as error:  # noqa: BLE001 - worker boundary
            self.failed.emit(report_failure(self.operation, error))


class ServiceWorker(QObject):
    """Short I/O/application work off the event loop, with the usual error boundary."""
    finished = Signal(object)
    failed = Signal(str)

    def __init__(self, action: Callable[[], Any], operation: str) -> None:
        super().__init__()
        self.action, self.operation = action, operation

    @Slot()
    def run(self) -> None:
        try:
            self.finished.emit(self.action())
        except OperationCancelled as error:
            self.failed.emit(str(error) or 'Operation cancelled.')
        except Exception as exc:  # noqa: BLE001 - worker boundary
            self.failed.emit(report_failure(self.operation, exc))
