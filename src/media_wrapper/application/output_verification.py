"""Check output contracts against the actual FFprobe metadata and filesystem."""

from media_wrapper.domain.media import MediaFile, MediaStream
from media_wrapper.domain.operation_policy import COLOR_FIELDS, ENCODERS
from media_wrapper.domain.operations import (
    EncodingProfile,
    OperationPlan,
    PreservationPolicy,
)
from media_wrapper.domain.remux import Container


_QUICKTIME = {Container.MP4, Container.MOV}
_COVER_AT_END = {Container.MP4, Container.M4A, Container.MP3, Container.FLAC}
_METADATA_CONTAINERS = {*_QUICKTIME, Container.MATROSKA}
_PROBE_FORMATS = {
    Container.MP4: 'mov', Container.MOV: 'mov', Container.M4A: 'mov',
    Container.MATROSKA: 'matroska', Container.WEBM: 'webm', Container.OPUS: 'ogg',
}
# These user tags round-trip in both the QuickTime and Matroska muxers. Muxer
# identification, encoder statistics and codec-derived tags have their own rules.
_COMMON_TAGS = {'title', 'artist', 'album', 'genre', 'comment', 'copyright'}
# Encoders can consume semiplanar surfaces. The bitstream carries chroma and
# depth; software decoders commonly return the equivalent planar format.
_DECODED_PIXEL_FORMATS = {'nv12': 'yuv420p', 'p010le': 'yuv420p10le', 'p012le': 'yuv420p12le'}


class OutputVerificationError(ValueError):
    """The staged file failed a specific output contract."""


class OutputSizeLimitError(OutputVerificationError):
    def __init__(self, actual: int, maximum: int) -> None:
        super().__init__(f'Strict size limit failed: {actual:,} bytes exceeds {maximum:,} bytes')
        self.actual_bytes = actual


def _expected_streams(plan: OperationPlan) -> tuple[tuple[MediaStream, EncodingProfile], ...]:
    sources = {stream.index: stream for stream in plan.media.streams}
    mapped = tuple((sources[selection.index], selection.profile) for selection in plan.streams)
    if plan.output.container in _COVER_AT_END:
        # FFprobe enumerates embedded cover images after the mapped tracks.
        return tuple(sorted(mapped, key=lambda selection: selection[0].is_artwork))
    return mapped


def _expected_codec(source: MediaStream, profile: EncodingProfile) -> str:
    return source.codec if profile.encoder == 'copy' else ENCODERS[profile.encoder][1]


def _describe_stream(stream: MediaStream, codec: str) -> str:
    tag = f' ({stream.codec_tag})' if stream.kind == 'data' and stream.codec_tag else ''
    artwork = ' (cover artwork)' if stream.is_artwork else ''
    return f'{stream.kind}/{codec}{tag}{artwork}'


def stream_inventory(plan: OperationPlan, info: MediaFile) -> str:
    expected = [f'  Stream {position}: {_describe_stream(source, _expected_codec(source, profile))} '
                f'(input stream {source.index}, {profile.encoder})'
                for position, (source, profile) in enumerate(_expected_streams(plan))]
    actual = [f'  Stream {stream.index}: {_describe_stream(stream, stream.codec)}' for stream in info.streams]
    return '\n'.join(['Expected mapped streams in order:', *expected, 'Actual FFprobe streams:', *actual])


def verify_output(plan: OperationPlan, info: MediaFile) -> None:
    if info.size_bytes is None or info.size_bytes <= 0:
        raise OutputVerificationError('Invalid output size: FFprobe did not report a positive file size')
    container = plan.output.container
    probe_format = _PROBE_FORMATS.get(container, container.value)
    if probe_format not in info.format_name.split(','):
        _mismatch('Output container probe format', probe_format, info.format_name)
    expected = _expected_streams(plan)
    actual = info.streams
    chapter_track = False
    if (plan.output.container in _QUICKTIME and plan.chapter_policy == PreservationPolicy.PRESERVE
            and plan.media.chapters and info.chapters):
        # The muxer appends the chapter track to the mapped tracks, before cover art.
        track_end = len(actual)
        while track_end and actual[track_end - 1].is_artwork:
            track_end -= 1
        if track_end and _generated_chapter_track(info, actual[track_end - 1], expected):
            actual = actual[:track_end - 1] + actual[track_end:]
            chapter_track = True
    _verify_chapters(plan, info, chapter_track)
    if len(actual) != len(expected):
        reason = 'Missing selected streams' if len(actual) < len(expected) else 'Unexpected output streams'
        raise OutputVerificationError(f'{reason}: expected {len(expected)} mapped, found {len(actual)}')
    for (source, profile), stream in zip(expected, actual, strict=True):
        _verify_stream(plan, source, profile, stream)
    _verify_duration(plan, expected, actual, info)
    _verify_metadata(plan, info)
    if plan.target_size_bytes is not None and info.size_bytes > plan.target_size_bytes:
        raise OutputSizeLimitError(info.size_bytes, plan.target_size_bytes)


def _generated_chapter_track(info: MediaFile, stream: MediaStream,
                             expected: tuple[tuple[MediaStream, EncodingProfile], ...]) -> bool:
    if stream.dispositions or dict(stream.tags).get('handler_name') != 'SubtitleHandler':
        return False
    if info.is_chapter_track(stream):
        return True
    # Without a playable track referring to the chapter text, some QuickTime
    # files expose it as a subtitle instead.
    return (all(source.kind == 'data' or source.is_artwork for source, _ in expected)
            and (stream.kind, stream.codec, stream.codec_tag) == ('subtitle', 'mov_text', 'text'))


def _verify_chapters(plan: OperationPlan, info: MediaFile, has_chapter_track: bool) -> None:
    expected = plan.media.chapters if plan.chapter_policy == PreservationPolicy.PRESERVE else ()
    if len(info.chapters) != len(expected):
        raise OutputVerificationError(f'Chapter count: expected {len(expected)}, found {len(info.chapters)}')
    titled = sum(bool(chapter.title) for chapter in expected)
    shift = -(plan.media.start_time or 0)
    for position, (source, actual) in enumerate(zip(expected, info.chapters, strict=True), 1):
        for field in ('start', 'end'):
            requested, measured = getattr(source, field), getattr(actual, field)
            accepted = [requested] if requested is not None else []
            if plan.output.container in _QUICKTIME:
                # The QuickTime text track starts at zero. When no title samples
                # exist FFprobe reads chapter starts and infers their end times.
                if field == 'start' and has_chapter_track and source.title and (position == 1 or titled == 1):
                    accepted.append(0.0)
                if field == 'end' and position < len(expected) and expected[position].start is not None:
                    accepted.append(expected[position].start)
                if field == 'end' and has_chapter_track and source.title and titled == 1 and None not in (source.start, source.end):
                    accepted.append(source.end - source.start)
                if field == 'end' and position == len(expected) and not source.title and info.duration is not None:
                    accepted.append(info.duration)
            if accepted and (measured is None or all(
                min(abs(value - measured), abs(value + shift - measured)) > 0.002 for value in accepted
            )):
                _mismatch(f'Chapter {position} {field} time', requested, measured)
        if source.title != actual.title:
            _mismatch(f'Chapter {position} title', source.title, actual.title)


def _verify_metadata(plan: OperationPlan, info: MediaFile) -> None:
    if plan.output.container not in _METADATA_CONTAINERS:
        return
    supported = _COMMON_TAGS if plan.output.container == Container.MOV else _COMMON_TAGS | {'composer'}
    expected = {key.lower(): value for key, value in plan.media.tags if key.lower() in supported}
    actual = {key.lower(): value for key, value in info.tags}
    if plan.metadata_policy == PreservationPolicy.STRIP:
        retained = sorted(supported & actual.keys())
        if retained:
            raise OutputVerificationError(f'Global metadata removal failed: retained {", ".join(retained)}')
        return
    for key, value in expected.items():
        if actual.get(key) != value:
            _mismatch(f'Global metadata {key}', value, actual.get(key))


def _mismatch(field: str, expected: object, actual: object) -> None:
    raise OutputVerificationError(f'{field}: expected {expected!r}, found {actual!r}')


def _verify_stream(plan: OperationPlan, source: MediaStream, profile: EncodingProfile, actual: MediaStream) -> None:
    codec = _expected_codec(source, profile)
    label = f'Output stream {actual.index} (mapped input {source.index})'
    if (actual.kind, actual.codec) != (source.kind, codec):
        _mismatch(f'{label} type or codec', _describe_stream(source, codec), _describe_stream(actual, actual.codec))
    if source.is_artwork != actual.is_artwork:
        _mismatch(f'{label} cover artwork disposition', source.is_artwork, actual.is_artwork)
    if source.kind == 'data' and source.codec_tag != actual.codec_tag:
        _mismatch(f'{label} data format', source.codec_tag, actual.codec_tag)
    if source.kind == 'attachment':
        for key in ('filename', 'mimetype'):
            requested, measured = dict(source.tags).get(key), dict(actual.tags).get(key)
            if requested is not None and requested != measured:
                _mismatch(f'{label} attachment {key}', requested, measured)
    if source.is_timecode:
        timecode = dict(source.tags).get('timecode')
        if timecode is not None and dict(actual.tags).get('timecode') != timecode:
            _mismatch(f'{label} timecode', timecode, dict(actual.tags).get('timecode'))
    if source.kind == 'video' and not source.is_artwork:
        _verify_video(source, profile, actual, label)
    if source.kind == 'audio':
        _verify_audio(source, profile, actual, label)
    if plan.metadata_policy == PreservationPolicy.STRIP:
        if plan.output.container in _METADATA_CONTAINERS:
            if source.title and actual.title == source.title and dict(actual.tags).get('title') == source.title:
                raise OutputVerificationError(f'{label} retained its title after metadata removal')
            if actual.language not in {None, 'und'}:
                raise OutputVerificationError(f'{label} retained language {actual.language!r} after metadata removal')
        return
    if plan.output.container in _METADATA_CONTAINERS:
        if source.title and actual.title != source.title:
            _mismatch(f'{label} title', source.title, actual.title)
        if source.language and len(source.language) == 3 and (actual.language or 'und') != source.language:
            _mismatch(f'{label} language', source.language, actual.language)
    if plan.output.container == Container.MATROSKA and source.dispositions is not None:
        # Compare persistent flags known to the Matroska muxer.
        known = {'default', 'forced', 'hearing_impaired', 'visual_impaired', 'original', 'comment'}
        if set(source.dispositions) & known != set(actual.dispositions or ()) & known:
            _mismatch(f'{label} dispositions', sorted(set(source.dispositions) & known),
                      sorted(set(actual.dispositions or ()) & known))


def _same_copied_timing(source: MediaStream, actual: MediaStream) -> bool:
    # QuickTime edit lists can shift the duration by a fraction of a frame.
    # Accept a different average only with independent evidence of the same frames and cadence.
    rate = source.nominal_frame_rate
    return bool(
        rate and rate == actual.nominal_frame_rate
        and source.frame_count and source.frame_count == actual.frame_count
        and source.duration and actual.duration and abs(source.duration - actual.duration) * rate < 1
        and all(stream.average_frame_rate
                and abs(stream.average_frame_rate * stream.duration - stream.frame_count) < 0.01
                for stream in (source, actual))
    )


def _verify_video(source: MediaStream, profile: EncodingProfile, actual: MediaStream, label: str) -> None:
    resolution = ((profile.width, profile.height) if profile.width is not None
                  else (source.width, source.height) if profile.encoder == 'copy' else source.display_size)
    if None not in resolution and (actual.width, actual.height) != resolution:
        _mismatch(f'{label} resolution', resolution, (actual.width, actual.height))
    fps = profile.fps or source.frame_rate
    if (fps is not None
            and (actual.frame_rate is None or abs(actual.frame_rate - fps) > max(0.1, float(fps) * 0.015))
            and not (profile.encoder == 'copy' and profile.fps is None and _same_copied_timing(source, actual))):
        _mismatch(f'{label} frame rate', str(fps), str(actual.frame_rate))
    if profile.pixel_format:
        requested = _pixel_format(profile.pixel_format)
        measured = _pixel_format(actual.pixel_format or '')
        if measured != requested:
            _mismatch(f'{label} pixel format', profile.pixel_format, actual.pixel_format)
    if not profile.pixel_format and source.bit_depth and (actual.bit_depth or 0) < source.bit_depth:
        _mismatch(f'{label} minimum bit depth', source.bit_depth, actual.bit_depth)
    for field in COLOR_FIELDS:
        expected = getattr(profile, field) or getattr(source, field)
        observed = getattr(actual, field)
        if (
            field == 'color_range' and profile.color_range is None and expected == 'tv' and observed is None
            and (source.pixel_format or '').startswith('yuv') and source.pixel_format == actual.pixel_format
        ):
            # Some muxers omit limited-range tagging for ordinary YUV.
            observed = 'tv'
        if expected and observed != expected:
            _mismatch(f'{label} {field.replace("_", " ")}', expected, observed)


def _pixel_format(pixel_format: str) -> str:
    return _DECODED_PIXEL_FORMATS.get(pixel_format, pixel_format).replace('yuvj', 'yuv', 1)


def _verify_audio(source: MediaStream, profile: EncodingProfile, actual: MediaStream, label: str) -> None:
    rate = profile.sample_rate or source.sample_rate
    if rate is not None and rate != actual.sample_rate:
        _mismatch(f'{label} sample rate', rate, actual.sample_rate)
    channels = profile.channels or (None if profile.channel_layout else source.channels)
    if channels is not None and channels != actual.channels:
        _mismatch(f'{label} channel count', channels, actual.channels)
    layout = profile.channel_layout or (None if profile.channels else source.channel_layout)
    if (actual.channel_layout is None and profile.channel_layout is None and layout == 'mono'
            and actual.channels == 1 and actual.codec.startswith('pcm_')):
        # QuickTime stores no layout for PCM when a file has several mono tracks.
        # A single channel has only one meaning, so the matching count is sufficient.
        return
    if layout is not None and layout != actual.channel_layout:
        _mismatch(f'{label} channel layout', layout, actual.channel_layout)


def _verify_duration(plan: OperationPlan, expected: tuple[tuple[MediaStream, EncodingProfile], ...],
                     actual: tuple[MediaStream, ...], info: MediaFile) -> None:
    selected = [(source, stream) for (source, _), stream in zip(expected, actual, strict=True)
                if source.kind in {'audio', 'video'} and not source.is_artwork]
    if not selected:
        return
    frame_intervals = [1 / source.frame_rate for source, _ in selected if source.frame_rate]
    tolerance = max(0.25, 2 * max(frame_intervals, default=0))
    measured = [(source, stream) for source, stream in selected if None not in (source.duration, stream.duration)]
    for source, stream in measured:
        if abs(source.duration - stream.duration) > tolerance:
            _mismatch(f'Output stream {stream.index} (mapped input {source.index}) duration',
                      source.duration, stream.duration)
    if len(measured) == len(selected):
        # An excluded data or subtitle track can outlast the selected program.
        return
    source_av_count = sum(stream.kind in {'audio', 'video'} and not stream.is_artwork for stream in plan.media.streams)
    duration = (
        plan.media.duration if source_av_count == len(selected)
        else max((source.duration for source, _ in selected if source.duration is not None), default=None)
    )
    if duration is None:
        return
    if info.duration is None or abs(info.duration - duration) > tolerance:
        raise OutputVerificationError(f'Output duration: expected {duration:.2f}s, found {info.duration}s')
