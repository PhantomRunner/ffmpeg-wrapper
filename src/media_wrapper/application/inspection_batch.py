"""Sequential inspection of the imported files; Qt adapters supply the callback."""
from collections.abc import Callable
from pathlib import Path
from threading import Event

from media_wrapper.application.errors import report_failure
from media_wrapper.application.media_service import MediaService
from media_wrapper.application.operation_validation import fingerprint
from media_wrapper.domain.inspection import (
    InspectionRecord,
    InspectionStatus,
    OperationCancelled,
)


def inspect_batch(service: MediaService, paths: tuple[Path, ...], cancel_event: Event,
                  on_result: Callable[[InspectionRecord], None]) -> None:
    """Report each file when its inspection starts and again with the outcome."""
    for path in paths:
        if not cancel_event.is_set():
            on_result(InspectionRecord(path, InspectionStatus.RUNNING))
            try:
                before = fingerprint(path)
                media = service.inspect(path, cancel_event)
                if fingerprint(path) != before:
                    raise ValueError('Source changed during inspection. Inspect it again.')
                result = InspectionRecord(path, InspectionStatus.COMPLETED, media, fingerprint=before)
            except OperationCancelled:
                cancel_event.set()
            except Exception as error:  # noqa: BLE001 - each file has an independent failure state
                if not cancel_event.is_set():
                    result = InspectionRecord(path, InspectionStatus.FAILED, error=report_failure('Inspection', error))
        on_result(InspectionRecord(path, InspectionStatus.CANCELLED) if cancel_event.is_set() else result)
