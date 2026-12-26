"""Inspection of a source, independent of Qt."""
from pathlib import Path
from threading import Event

from media_wrapper.application.errors import use_case
from media_wrapper.domain.media import MediaFile
from media_wrapper.infrastructure.ffmpeg.binary_resolver import Binaries
from media_wrapper.infrastructure.ffmpeg.probe_service import inspect_media


class MediaService:
    def __init__(self, binaries: Binaries) -> None:
        self.binaries = binaries

    @use_case('Inspection')
    def inspect(self, source: Path, cancel_event: Event | None = None) -> MediaFile:
        if cancel_event is None:
            return inspect_media(self.binaries.ffprobe, source)
        return inspect_media(self.binaries.ffprobe, source, cancel_event)
