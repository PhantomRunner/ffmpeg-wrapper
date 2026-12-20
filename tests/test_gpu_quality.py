"""GPU quality control, one-sided scaling and preset coverage for multitrack recordings."""
from dataclasses import replace
from fractions import Fraction
from pathlib import Path
from threading import Event

import pytest
from test_workflow_presets import drafts_for, obs_clip  # noqa: F401 - shared fixture

from media_wrapper.application.capability_service import scan_capabilities
from media_wrapper.application.conversion_service import resolve_dimensions
from media_wrapper.application.draft_service import prepare_draft, snapshot_draft
from media_wrapper.application.hardware_selection import cpu_retry_plan, select_hardware
from media_wrapper.domain.capabilities import (
    GPU_ENCODERS,
    BuildCapabilities,
    CapabilityReport,
    EncoderCapability,
    EncoderStatus,
)
from media_wrapper.domain.gpu_quality import gpu_rate_options, native_quality
from media_wrapper.domain.media import MediaStream
from media_wrapper.domain.named_presets import apply_named_preset, factory_presets
from media_wrapper.domain.operations import (
    EncodingProfile,
    MediaOperation,
    OutputTarget,
    StreamSelection,
)
from media_wrapper.domain.remux import Container
from media_wrapper.infrastructure.ffmpeg.command_builder import CommandBuilder
from media_wrapper.infrastructure.ffmpeg.encoders import list_encoders

BUILD = BuildCapabilities(('test', 1, 1, 'v'), 'v', '', frozenset(GPU_ENCODERS), (), ())


def report(*names):
    return CapabilityReport(BUILD, tuple(EncoderCapability(name, True, EncoderStatus.WORKING) for name in names))


def video_plan(plan, encoder, container=Container.MATROSKA, *, profile=None, **stream):
    source = MediaStream(0, 'video', 'h264', **{'width': 1920, 'height': 1080, 'average_frame_rate': Fraction(60),
                                                'pixel_format': 'yuv420p', 'bit_depth': 8} | stream)
    suffix = {Container.MP4: '.mp4', Container.MOV: '.mov'}.get(container, '.mkv')
    return replace(plan, operation=MediaOperation.CONVERT, media=replace(plan.media, streams=(source,)),
                   streams=(StreamSelection(0, profile or EncodingProfile(encoder)),),
                   output=OutputTarget(plan.output.path.with_suffix(suffix), container))


@pytest.mark.parametrize('encoder', GPU_ENCODERS)
def test_every_gpu_encoder_has_monotonic_quality_and_no_bare_default(encoder):
    values = [native_quality(encoder, crf) for crf in range(52)]
    assert values == sorted(values) and values[0] >= 0 and values[-1] > values[0]
    options = dict(gpu_rate_options(encoder, crf=None, bitrate=None))
    assert options.keys() & {'cq', 'qp_i', 'global_quality'}
    assert dict(gpu_rate_options(encoder, crf=None, bitrate=5_000_000))['b'] == 5_000_000


def test_nvenc_quality_command_lifts_the_level_bitrate_ceiling(sample):
    _, plan = sample
    plan = video_plan(plan, 'hevc_nvenc', profile=EncodingProfile('hevc_nvenc', crf=24))
    command = CommandBuilder().build(Path('ffmpeg'), plan, frozenset(GPU_ENCODERS))
    pairs = dict(zip(command, command[1:], strict=False))
    assert (pairs['-rc:0'], pairs['-cq:0'], pairs['-b:0'], pairs['-maxrate:0']) == ('vbr', '26', '0', '100000000')
    assert '-crf:0' not in pairs


def test_gpu_choice_and_cpu_retry_keep_the_requested_quality(sample):
    _, plan = sample
    plan = video_plan(plan, 'libsvtav1', profile=EncodingProfile('libsvtav1', crf=30))
    chosen = select_hardware(plan, report('av1_nvenc'), 'Prefer GPU')
    assert (chosen.streams[0].profile.encoder, chosen.streams[0].profile.crf) == ('av1_nvenc', 30)
    retried = cpu_retry_plan(chosen).streams[0].profile
    assert (retried.encoder, retried.crf, retried.preset) == ('libsvtav1', 30, None)


@pytest.mark.parametrize(('stream', 'profile', 'reason'), [
    ({'pixel_format': 'yuv444p'}, EncodingProfile('libx265', crf=20), 'color detail'),
    ({'pixel_format': 'yuv420p10le', 'bit_depth': 10}, EncodingProfile('libx264', crf=20), '10-bit'),
    ({}, EncodingProfile('libx264', codec_profile='high'), 'profile'),
])
def test_requests_a_gpu_would_degrade_stay_on_the_cpu(sample, stream, profile, reason):
    _, plan = sample
    plan = video_plan(plan, profile.encoder, profile=profile, **stream)
    working = report('h264_nvenc', 'hevc_nvenc')
    result = select_hardware(plan, working, 'Prefer GPU')
    assert result.streams == plan.streams and reason in result.hardware_note
    with pytest.raises(ValueError, match=reason):
        select_hardware(plan, working, 'GPU')


@pytest.mark.parametrize(('size', 'limit', 'expected'), [
    ((2560, 1440), {'height': 1080}, (1920, 1080)), ((1920, 1080), {'height': 1080}, (None, None)),
    ((1280, 720), {'height': 1080}, (None, None)), ((3440, 1440), {'width': 1920}, (1920, 804)),
    ((1366, 768), {'height': 720}, (1280, 720)), ((1920, 1080), {'width': 640, 'height': 480}, (640, 480)),
])
def test_one_dimension_is_a_limit_that_keeps_the_aspect_ratio(size, limit, expected):
    stream = MediaStream(0, 'video', 'h264', width=size[0], height=size[1])
    result = resolve_dimensions(stream, EncodingProfile('libx264', **limit))
    assert (result.width, result.height) == expected


@pytest.mark.parametrize(('container', 'encoder', 'tagged', 'faststart'), [
    (Container.MP4, 'libx265', True, True), (Container.MOV, 'libx265', True, False),
    (Container.MP4, 'libx264', False, True), (Container.MATROSKA, 'libx265', False, False),
])
def test_mp4_is_streamable_and_hevc_opens_in_apple_players(sample, container, encoder, tagged, faststart):
    _, plan = sample
    command = CommandBuilder().build(Path('ffmpeg'), video_plan(plan, encoder, container), frozenset({encoder}))
    assert ('hvc1' in command) is tagged and ('+faststart' in command) is faststart


def test_every_factory_preset_accepts_a_multitrack_recording(obs_clip):  # noqa: F811 - fixture
    binaries, source = obs_clip
    available = list_encoders(binaries.ffmpeg, Event()) | {'copy', 'omit'}
    failures = []
    for name, preset in factory_presets().items():
        if not {encoder for _, encoder in preset.streams} <= available:
            continue
        draft, _ = drafts_for(source)
        selected = tuple(s.index for s in source.streams if s.kind == 'audio') if preset.extraction == 'selected' else ()
        apply_named_preset(draft, preset, selected_streams=selected)
        failures += [f'{name}: {item.validation.error}' for item in prepare_draft(snapshot_draft(draft), binaries).items
                     if not item.validation.ready]
        if name in {'Lossless Audio Conversion', 'Compatible Audio Conversion'}:
            assert [output.label for output in draft.outputs.values()] == ['Game', 'Microphone']
    assert not failures


def test_vaapi_scan_uses_the_first_render_node_that_encodes(monkeypatch):
    build = replace(BUILD, encoders=frozenset({'hevc_vaapi'}))
    monkeypatch.setattr('media_wrapper.application.capability_service.discover_build', lambda *a, **k: build)
    monkeypatch.setattr('media_wrapper.application.capability_service.render_devices', lambda: ('/dev/dri/renderD128', '/dev/dri/renderD129'))
    tested = []

    def probe(_ffmpeg, encoder, _event, device):
        tested.append(device)
        status = EncoderStatus.WORKING if device.endswith('129') else EncoderStatus.UNAVAILABLE
        return EncoderCapability(encoder, True, status, device=device)

    monkeypatch.setattr('media_wrapper.application.capability_service.test_gpu_encoder', probe)
    result = scan_capabilities(Path('ffmpeg'), Event(), test_gpu=True)
    assert result.working() == {'hevc_vaapi'} and tested == ['/dev/dri/renderD128', '/dev/dri/renderD129']
