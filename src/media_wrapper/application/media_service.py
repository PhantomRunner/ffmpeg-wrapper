"""Inspection of a source, independent of Qt."""
from pathlib import Path
from threading import Event

from media_wrapper.application.errors import ApplicationError, normalize_error
from media_wrapper.domain.inspection import OperationCancelled
from media_wrapper.domain.media import MediaFile
from media_wrapper.infrastructure.ffmpeg.binary_resolver import Binaries
from media_wrapper.infrastructure.ffmpeg.probe_service import inspect_media


class MediaService:
    def __init__(self, binaries: Binaries) -> None:
        self.binaries = binaries

    def inspect(self, source: Path, cancel_event: Event | None = None) -> MediaFile:
        try:
            return inspect_media(self.binaries.ffprobe, source, cancel_event or Event())
        except (ApplicationError, OperationCancelled):
            raise
        except Exception as error:
            raise normalize_error('Inspection', error) from error
