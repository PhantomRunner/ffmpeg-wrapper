"""Immutable media metadata; independent of Qt and FFprobe's JSON shape."""
import json
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path


@dataclass(frozen=True)
class MediaStream:
    index: int | None
    kind: str = 'unknown'
    codec: str = 'unknown'
    codec_long_name: str | None = None
    language: str | None = None
    title: str | None = None
    bit_rate: int | None = None
    width: int | None = None
    height: int | None = None
    average_frame_rate: Fraction | None = None
    nominal_frame_rate: Fraction | None = None
    sample_rate: int | None = None
    channels: int | None = None
    channel_layout: str | None = None
    codec_tag: str | None = None
    profile: str | None = None
    pixel_format: str | None = None
    bit_depth: int | None = None
    sample_aspect_ratio: str | None = None
    display_aspect_ratio: str | None = None
    color_space: str | None = None
    color_transfer: str | None = None
    color_primaries: str | None = None
    color_range: str | None = None
    dispositions: tuple[str, ...] | None = None
    tags: tuple[tuple[str, str], ...] = ()
    side_data: tuple[str, ...] = ()
    duration: float | None = None
    frame_count: int | None = None

    @property
    def is_artwork(self) -> bool:
        return self.dispositions is not None and 'attached_pic' in self.dispositions

    @property
    def is_timecode(self) -> bool:
        return self.kind == 'data' and self.codec_tag == 'tmcd'

    @property
    def is_auxiliary_data(self) -> bool:
        return self.kind not in {'video', 'audio', 'subtitle', 'attachment'}

    @property
    def rotation(self) -> int:
        """Degrees stored by phones for portrait video. FFmpeg applies them when it re-encodes."""
        for item in self.side_data:
            try:
                value = json.loads(item).get('rotation')
            except (ValueError, AttributeError):
                continue
            if isinstance(value, int | float):
                return round(value) % 360
        return 0

    @property
    def display_size(self) -> tuple[int | None, int | None]:
        return (self.height, self.width) if self.rotation in (90, 270) else (self.width, self.height)

    @property
    def frame_rate(self) -> Fraction | None:
        return self.average_frame_rate or self.nominal_frame_rate


@dataclass(frozen=True)
class MediaChapter:
    start: float | None
    end: float | None
    title: str | None = None


@dataclass(frozen=True)
class MediaFile:
    path: Path
    format_name: str = 'unknown'
    duration: float | None = None
    size_bytes: int | None = None
    streams: tuple[MediaStream, ...] = ()
    bit_rate: int | None = None
    tags: tuple[tuple[str, str], ...] = ()
    chapters: tuple[MediaChapter, ...] = ()
    start_time: float | None = None

    def is_chapter_track(self, stream: MediaStream) -> bool:
        # FFprobe exposes the chapter representation of some MOV-family files as data.
        return (bool(self.chapters) and 'mov' in self.format_name.split(',')
                and (stream.kind, stream.codec, stream.codec_tag) == ('data', 'bin_data', 'text'))

    def stream_role(self, stream: MediaStream) -> str:
        if stream.is_artwork:
            return 'cover artwork'
        if stream.is_timecode:
            return 'timecode'
        if self.is_chapter_track(stream):
            return 'chapter data'
        if stream.is_auxiliary_data:
            return 'auxiliary data' if stream.kind == 'data' else 'unknown'
        return stream.kind
