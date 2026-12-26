"""Background adapters for application services."""
from collections.abc import Callable
from pathlib import Path
from threading import Event
from typing import Any

from PySide6.QtCore import QObject, Signal, Slot

from media_wrapper.application.binary_service import detect_binaries
from media_wrapper.application.errors import report_failure
from media_wrapper.application.inspection_batch import InspectionBatch
from media_wrapper.domain.inspection import OperationCancelled
from media_wrapper.infrastructure.ffmpeg.binary_resolver import Binaries


class DetectionWorker(QObject):
    finished = Signal(object)
    failed = Signal(str)

    def __init__(self, mode: str, directory: str | Path | None) -> None:
        super().__init__()
        self.mode, self.directory = mode, directory

    @Slot()
    def run(self) -> None:
        try:
            self.finished.emit(detect_binaries(self.mode, self.directory))
        except Exception as exc:  # noqa: BLE001 - report failures across the Qt worker boundary
            self.failed.emit(report_failure('Binary detection', exc))


class DraftInspectionWorker(QObject):
    """Pair each inspection result with the fingerprint captured around FFprobe."""
    finished = Signal(object)
    failed = Signal(str)
    progress = Signal(object)

    def __init__(self, binaries, paths, cancel_event):
        super().__init__()
        self.binaries, self.paths, self.cancel_event = binaries, paths, cancel_event

    @Slot()
    def run(self):
        from media_wrapper.application.draft_inspection import DraftProbeService
        service = DraftProbeService(self.binaries)
        try:
            results = InspectionBatch(service).run(self.paths, self.cancel_event,
                          lambda record: self.progress.emit((record, service.fingerprints.get(record.path))))
            self.finished.emit(tuple((record, service.fingerprints.get(record.path)) for record in results))
        except Exception as error:  # noqa: BLE001 - worker boundary
            self.failed.emit(report_failure('Draft inspection', error))


class CapabilityWorker(QObject):
    finished = Signal(object)
    failed = Signal(str)

    def __init__(self, binaries: Binaries, event: Event, test_gpu: bool, device: str | None,
                 *, include_encoder_help: bool = True) -> None:
        super().__init__()
        self.binaries, self.cancel_event, self.test_gpu, self.device = binaries, event, test_gpu, device
        self.include_encoder_help = include_encoder_help

    @Slot()
    def run(self) -> None:
        from media_wrapper.application.capability_service import scan_capabilities
        try:
            self.finished.emit(scan_capabilities(self.binaries.ffmpeg, self.cancel_event, refresh=True,
                                                test_gpu=self.test_gpu, device=self.device,
                                                include_encoder_help=self.include_encoder_help))
        except OperationCancelled:
            self.failed.emit('Capability scan cancelled.')
        except Exception as exc:  # noqa: BLE001 - worker boundary
            self.failed.emit(report_failure('Capability scan', exc))


class InstallWorker(QObject):
    """Download FFmpeg; progress is reported once per percent, not once per block."""
    finished = Signal(object)
    failed = Signal(str)
    progress = Signal(object)

    def __init__(self, tools_dir: Path, event: Event, package) -> None:
        super().__init__()
        self.tools_dir, self.cancel_event, self.package = tools_dir, event, package
        self._percent = -1

    def _report(self, fraction: float) -> None:
        percent = int(fraction * 100)
        if percent != self._percent:
            self._percent = percent
            self.progress.emit(fraction)

    @Slot()
    def run(self) -> None:
        from media_wrapper.infrastructure.ffmpeg.installer import InstallError, install_ffmpeg
        try:
            self.finished.emit(install_ffmpeg(self.tools_dir, self.cancel_event, self._report, self.package))
        except OperationCancelled:
            self.failed.emit('')
        except InstallError as error:
            self.failed.emit(str(error))
        except Exception as error:  # noqa: BLE001 - worker boundary
            self.failed.emit(report_failure('FFmpeg download', error))


class ServiceWorker(QObject):
    """Short I/O/application work off the event loop, with the usual error boundary."""
    finished = Signal(object)
    failed = Signal(str)

    def __init__(self, action: 'Callable[[], Any]', operation: str) -> None:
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
