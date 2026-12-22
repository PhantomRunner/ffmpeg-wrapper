"""Plain-language goals turned into complete encoding settings for one source.

The simple screen asks what the file is for. Everything here is pure: given the
inspected media and a few answers it returns tracks and settings, or explains why
the goal cannot be reached. Codec knowledge stays in this module, not in widgets.
"""
import math
from dataclasses import dataclass
from fractions import Fraction

from media_wrapper.domain.containers import CONTAINERS
from media_wrapper.domain.media import MediaFile, MediaStream
from media_wrapper.domain.operations import (
    EncodingProfile,
    MediaOperation,
    PreservationPolicy,
)
from media_wrapper.domain.remux import Container

GOALS = ('store', 'edit', 'chat', 'mp4')
# Every answer the interface can store, first value is the default.
OPTIONS: dict[str, tuple[str, ...]] = {
    'store_quality': ('balanced', 'high', 'small'),
    'store_device': ('gpu', 'cpu'),
    'edit_program': ('auto', 'resolve-linux', 'resolve', 'other'),
    'edit_size': ('full', 'light'),
    'chat_limit': ('10', '50', '500', '2000'),
}
_SUFFIX = {'store': 'compressed', 'edit': 'edit', 'chat': 'chat', 'mp4': 'mp4'}
_STORE_CRF = {'high': 20, 'balanced': 24, 'small': 28}
_LOSSLESS_AUDIO = ('pcm_', 'flac', 'alac', 'truehd', 'mlp', 'wavpack', 'ape', 'tta')
_TEXT_SUBTITLES = {'subrip', 'ass', 'ssa', 'webvtt', 'mov_text', 'text'}
# Published DNxHR data rates expressed per pixel, used to warn about disk space.
_DNXHR_BITS = {'dnxhr_lb': 0.75, 'dnxhr_sq': 2.35, 'dnxhr_hqx': 3.55}
CHAT_SIDES = (1080, 720, 540, 480, 360)
_CHAT_BITS, _CHAT_MINIMUM_BITS, _CHAT_GENEROUS_BITS = 0.05, 0.022, 0.11


class GoalError(ValueError):
    """The goal does not fit this file. ``code`` selects a translated explanation."""

    def __init__(self, code: str, **values: object) -> None:
        super().__init__(code)
        self.code, self.values = code, values


@dataclass(frozen=True)
class GoalPlan:
    operation: MediaOperation
    container: Container
    tracks: tuple[tuple[int, str], ...]
    settings: tuple[tuple[str, object], ...]
    template: str
    stream_profiles: tuple[tuple[int, EncodingProfile], ...] = ()
    copies_video: bool = False
    estimated_bytes: int | None = None
    height: int | None = None
    fps: int | None = None


def default_options() -> dict[str, str]:
    return {name: values[0] for name, values in OPTIONS.items()}


def clean_options(values: object) -> dict[str, str]:
    """Ignore unknown or damaged saved answers instead of failing to start."""
    result = default_options()
    if isinstance(values, dict):
        result.update({name: value for name, value in values.items() if value in OPTIONS.get(name, ())})
    return result


def main_video(media: MediaFile) -> MediaStream | None:
    return next((s for s in media.streams if s.kind == 'video' and not s.is_artwork and s.index is not None), None)


def audio_tracks(media: MediaFile) -> tuple[MediaStream, ...]:
    return tuple(s for s in media.streams if s.kind == 'audio' and s.index is not None)


def _lossless(stream: MediaStream) -> bool:
    return stream.codec.startswith(_LOSSLESS_AUDIO)


def _is_simple_video(stream: MediaStream, *codecs: str) -> bool:
    """8-bit 4:2:0, which every hardware decoder understands."""
    return stream.codec in codecs and (stream.pixel_format or 'yuv420p') in {'yuv420p', 'yuvj420p', 'nv12'}


def _tracks(media: MediaFile, container: Container, video: str, audio) -> tuple[tuple[int, str], ...]:
    """Keep the main picture, all sound and whatever else the container can really hold."""
    spec, main = CONTAINERS[container], main_video(media)
    tracks = []
    for stream in media.streams:
        if stream.index is None:
            continue
        action = 'omit'
        if stream is main:
            action = video
        elif stream.is_artwork:
            action = 'copy' if stream.codec in spec.artwork else 'omit'
        elif stream.kind == 'audio':
            action = audio(stream)
        elif stream.kind == 'subtitle':
            text = {Container.MATROSKA: 'srt', Container.MP4: 'mov_text', Container.MOV: 'mov_text'}[container]
            action = ('copy' if stream.codec in spec.codecs.get('subtitle', ()) else
                      text if stream.codec in _TEXT_SUBTITLES else 'omit')
        elif stream.kind == 'attachment':
            action = 'copy' if stream.codec in spec.codecs.get('attachment', ()) else 'omit'
        tracks.append((stream.index, action))
    return tuple(tracks)


def _audio_policy(container: Container):
    allowed = CONTAINERS[container].codecs['audio']

    def choose(stream: MediaStream) -> str:
        if stream.codec in allowed:
            return 'copy'
        return 'flac' if _lossless(stream) and 'flac' in allowed else 'aac'
    return choose


def _store(media: MediaFile, video: MediaStream, options: dict[str, str], gpu_available: bool) -> GoalPlan:
    device = options['store_device'] if gpu_available else 'none'
    return GoalPlan(
        MediaOperation.COMPRESS, Container.MATROSKA, _tracks(media, Container.MATROSKA, 'libx265', _audio_policy(Container.MATROSKA)),
        (('mode', 'quality'), ('crf', _STORE_CRF[options['store_quality']]), ('audio_bitrate', 256_000),
         ('hardware_mode', 'Prefer GPU' if device == 'gpu' else 'CPU'),
         # Without a usable GPU nobody asked for the slowest path, so favour a little speed.
         ('preset', 'medium' if device == 'cpu' else 'fast')), _template('store'))


def edit_program(options: dict[str, str], platform: str) -> str:
    chosen = options['edit_program']
    return chosen if chosen != 'auto' else 'resolve-linux' if platform.startswith('linux') else 'resolve'


def _dnxhr(media: MediaFile, video: MediaStream, light: bool) -> GoalPlan:
    ten_bit = (video.bit_depth or 8) > 8
    codec_profile = 'dnxhr_hqx' if ten_bit else 'dnxhr_lb' if light else 'dnxhr_sq'
    width, height = video.width or 1920, video.height or 1080
    tracks = _tracks(media, Container.MOV, 'dnxhd', lambda _stream: 'pcm_s24le')
    size = None
    if media.duration:
        picture = _DNXHR_BITS[codec_profile] * width * height * float(video.frame_rate or 30)
        sound = sum((s.sample_rate or 48_000) * (s.channels or 2) * 24 for s in audio_tracks(media))
        size = int((picture + sound) * media.duration / 8)
    return GoalPlan(MediaOperation.CONVERT, Container.MOV, tracks,
                    (('mode', 'default'), ('codec_profile', codec_profile),
                     ('pixel_format', 'yuv422p10le' if ten_bit else 'yuv422p'), ('hardware_mode', 'CPU')),
                    _template('edit'), estimated_bytes=size)


def _edit(media: MediaFile, video: MediaStream, options: dict[str, str], platform: str, gpu_available: bool) -> GoalPlan:
    program = edit_program(options, platform)
    if program == 'resolve-linux':
        # Free Resolve on Linux decodes neither H.264/H.265 nor AAC.
        return _dnxhr(media, video, options['edit_size'] == 'light')
    container = Container.MOV if program == 'resolve' else Container.MP4
    copies = _is_simple_video(video, 'h264') or video.codec == 'hevc' or (
        container == Container.MOV and video.codec in {'prores', 'dnxhd'})

    def audio(stream: MediaStream) -> str:
        if container == Container.MOV:
            return 'copy' if stream.codec in {'pcm_s16le', 'pcm_s24le', 'pcm_s32le', 'pcm_f32le'} else 'pcm_s24le'
        return 'copy' if stream.codec in {'aac', 'mp3', 'ac3'} else 'aac'

    settings = (('mode', 'default'),) if copies else (
        ('mode', 'quality'), ('crf', 16), ('preset', 'fast'), ('pixel_format', 'yuv420p'))
    return GoalPlan(MediaOperation.CONVERT, container, _tracks(media, container, 'copy' if copies else 'libx264', audio),
                    (*settings, ('hardware_mode', 'Prefer GPU' if gpu_available and not copies else 'CPU'), ('audio_bitrate', 320_000)),
                    _template('edit'), copies_video=copies, estimated_bytes=media.size_bytes if copies else None)


def _mp4(media: MediaFile, video: MediaStream, gpu_available: bool) -> GoalPlan:
    copies = _is_simple_video(video, 'h264')
    settings = (('mode', 'default'),) if copies else (
        ('mode', 'quality'), ('crf', 20), ('preset', 'medium'), ('pixel_format', 'yuv420p'))
    return GoalPlan(MediaOperation.CONVERT, Container.MP4,
                    _tracks(media, Container.MP4, 'copy' if copies else 'libx264',
                            lambda s: 'copy' if s.codec in {'aac', 'mp3'} else 'aac'),
                    (*settings, ('hardware_mode', 'Prefer GPU' if gpu_available and not copies else 'CPU'), ('audio_bitrate', 192_000)),
                    _template('mp4'), copies_video=copies, estimated_bytes=media.size_bytes if copies else None)


def _scaled(size: tuple[int, int], side: int) -> tuple[int, int]:
    """Limit the shorter side, so portrait clips keep the detail of landscape ones."""
    short = min(size)
    if short <= side:
        return tuple(value - value % 2 for value in size)
    return tuple(max(2, 2 * round(value * side / short / 2)) for value in size)


def _chat(media: MediaFile, video: MediaStream, options: dict[str, str], audio_ordinal: int) -> GoalPlan:
    duration = media.duration
    size = video.display_size
    if not duration or not math.isfinite(duration) or duration <= 0 or None in size:
        raise GoalError('unknown_duration')
    limit = int(options['chat_limit']) * 1_000_000
    tracks = audio_tracks(media)
    audio = tracks[min(audio_ordinal, len(tracks) - 1)] if tracks else None
    chosen = tuple((s.index, 'omit') for s in media.streams if s.index is not None and s not in (video, audio))
    if (_is_simple_video(video, 'h264') and (audio is None or audio.codec == 'aac') and len(tracks) <= 1
            and media.size_bytes and media.size_bytes <= limit * 0.97):
        copied = tuple((s.index, 'copy') for s in (video, audio) if s is not None)
        return GoalPlan(MediaOperation.CONVERT, Container.MP4, tuple(sorted(copied + chosen)),
                        (('mode', 'default'), ('hardware_mode', 'CPU')), _template('chat'), copies_video=True,
                        estimated_bytes=media.size_bytes)
    source_fps = float(video.frame_rate or 30)
    rates = (source_fps, 30.0) if source_fps > 31 else (source_fps,)
    total = limit * 8 * 0.97 / duration
    audio_rate = 0 if audio is None else 128_000 if total > 900_000 else 96_000 if total > 450_000 else 64_000
    available = total - audio_rate
    # Largest picture first; at each size try the source frame rate, then 30 fps.
    largest = min(min(size), CHAT_SIDES[0])
    candidates = [(_scaled(size, side), fps) for side in (largest, *(s for s in CHAT_SIDES if s < largest)) for fps in rates]

    def bits(candidate):
        (width, height), fps = candidate
        return available / (width * height * fps)

    picked = next((c for c in candidates if bits(c) >= _CHAT_BITS), candidates[-1])
    (width, height), fps = picked
    if bits(picked) < _CHAT_MINIMUM_BITS:
        shortest = _CHAT_MINIMUM_BITS * width * height * fps + (64_000 if audio else 0)
        raise GoalError('too_long', minutes=max(1, int(limit * 8 * 0.97 / shortest // 60)))
    # A generous limit is not a target: more bits than this would be invisible.
    wanted = (min(available, _CHAT_GENEROUS_BITS * width * height * fps) + audio_rate) * duration / 8 / 0.97
    target = int(min(limit, wanted, media.size_bytes or limit))
    encoded = ((video.index, 'libx264'),) + (((audio.index, 'aac'),) if audio else ())
    return GoalPlan(
        MediaOperation.COMPRESS, Container.MP4, tuple(sorted(encoded + chosen)),
        (('mode', 'target'), ('target_size_bytes', target), ('width', width), ('height', height),
         ('fps', '' if fps == source_fps else '30'), ('preset', 'medium' if duration <= 300 else 'fast'),
         ('pixel_format', 'yuv420p'), ('audio_bitrate', audio_rate or 64_000), ('hardware_mode', 'CPU'),
         ('chapter_policy', PreservationPolicy.STRIP)),
        _template('chat'), estimated_bytes=target, height=min(width, height), fps=round(fps))


def _template(goal: str) -> str:
    return '{name}_' + _SUFFIX[goal]


def plan_goal(goal: str, media: MediaFile, options: dict[str, str], *, platform: str, gpu_available: bool = False,
              audio_ordinal: int = 0) -> GoalPlan:
    video = main_video(media)
    if video is None:
        raise GoalError('no_video')
    if goal == 'store':
        return _store(media, video, options, gpu_available)
    if goal == 'edit':
        return _edit(media, video, options, platform, gpu_available)
    if goal == 'chat':
        return _chat(media, video, options, audio_ordinal)
    if goal == 'mp4':
        return _mp4(media, video, gpu_available)
    raise ValueError('Unknown goal')


def is_already_compact(media: MediaFile) -> bool:
    """Another pass over an efficiently compressed file mostly costs quality."""
    video = main_video(media)
    if video is None or video.codec not in {'hevc', 'av1', 'vp9'} or not (media.duration and media.size_bytes):
        return False
    pixels = (video.width or 0) * (video.height or 0) * float(video.frame_rate or Fraction(30))
    return bool(pixels) and media.size_bytes * 8 / media.duration / pixels < 0.06


def apply_goal(draft, source_id: str, plan: GoalPlan, folder: str):
    """Write the plan into the source's first output, where the expert editor also finds it."""
    from dataclasses import replace
    output = draft.outputs_for(source_id)[0]
    options = output.defaults[plan.operation]
    settings = {'mode': 'default', 'width': None, 'height': None, 'fps': '', 'codec_profile': None, 'pixel_format': None,
                'target_size': None, 'target_size_bytes': None, 'audio_quality': None, 'gpu_encoder': 'auto',
                'track_order': (), 'stream_profiles': plan.stream_profiles, 'custom_arguments': '',
                'metadata_policy': PreservationPolicy.PRESERVE, 'chapter_policy': PreservationPolicy.PRESERVE,
                'deep_verify': False, **dict(plan.settings)}
    if not CONTAINERS[plan.container].chapters:
        settings['chapter_policy'] = PreservationPolicy.STRIP
    request = replace(options.request, container=plan.container, tracks=plan.tracks, **settings)
    output.operation, output.included = plan.operation, True
    output.options[plan.operation] = replace(options, request=request, folder=folder, template=plan.template,
                                             auto_number=True, output_override='')
    # The same settings may be run again on purpose; the file name is numbered.
    output.queued.pop(plan.operation, None)
    output.revision += 1
    draft.revision += 1
    return output
