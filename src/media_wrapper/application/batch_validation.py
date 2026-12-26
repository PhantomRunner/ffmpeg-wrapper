"""Short-lived FFmpeg discovery and source inspection for one planning request."""
from dataclasses import replace
from functools import cached_property
from pathlib import Path
from threading import Event

from media_wrapper.application.media_service import MediaService
from media_wrapper.application.operation_service import prepare_operation
from media_wrapper.domain.inspection import OperationCancelled
from media_wrapper.domain.media import MediaFile
from media_wrapper.domain.operations import (
    OperationPlan,
    PlanValidationError,
    ValidationCode,
)
from media_wrapper.infrastructure.ffmpeg.binary_resolver import Binaries
from media_wrapper.infrastructure.ffmpeg.encoders import list_encoders
from media_wrapper.infrastructure.ffmpeg.muxers import check_muxer, list_muxers

Fingerprint = tuple[int, int]


def fingerprint(path: Path) -> Fingerprint:
    info = path.stat()
    return info.st_size, info.st_mtime_ns


class BatchValidation:
    """Worker-local cache. Execution always rechecks the files and the selected build."""

    def __init__(self, binaries: Binaries, event: Event | None = None):
        self.binaries = binaries
        self.event = event or Event()
        self._media = MediaService(binaries)
        self._inspections: dict[Path, tuple[MediaFile, Fingerprint]] = {}

    @cached_property
    def _muxers(self) -> frozenset[str]:
        return list_muxers(self.binaries.ffmpeg, self.event)

    @cached_property
    def _encoders(self) -> frozenset[str]:
        return list_encoders(self.binaries.ffmpeg, self.event)

    def encoders_for(self, plan: OperationPlan) -> frozenset[str]:
        if self.event.is_set():
            raise OperationCancelled('Validation cancelled.')
        check_muxer(plan.output.container, self._muxers)
        return self._encoders if any(s.profile.encoder != 'copy' for s in plan.streams) else frozenset()

    def inspect(self, path: Path, expected: Fingerprint | None = None) -> tuple[MediaFile, Fingerprint]:
        if self.event.is_set():
            raise OperationCancelled('Validation cancelled.')
        current = fingerprint(path)
        if expected is not None and current != expected:
            raise PlanValidationError(ValidationCode.INPUT, f'Source changed since inspection. Inspect it again: {path}')
        if path not in self._inspections:
            media = self._media.inspect(path, self.event)
            if fingerprint(path) != current:
                raise PlanValidationError(ValidationCode.INPUT, f'Source changed during validation: {path}')
            self._inspections[path] = media, current
        cached = self._inspections[path]
        if cached[1] != current:
            raise PlanValidationError(ValidationCode.INPUT, f'Source changed during validation: {path}')
        return cached

    def validate(self, plan: OperationPlan, expected: Fingerprint | None = None) -> OperationPlan:
        media, _ = self.inspect(plan.media.path, expected)
        return prepare_operation(replace(plan, media=media), staged=False, available_encoders=self.encoders_for(plan))
