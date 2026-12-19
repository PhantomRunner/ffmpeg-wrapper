from dataclasses import replace
from fractions import Fraction
from pathlib import Path

import pytest

from media_wrapper.application.output_verification import (
    OutputSizeLimitError,
    OutputVerificationError,
    stream_inventory,
    verify_output,
)
from media_wrapper.domain.media import MediaChapter, MediaFile, MediaStream
from media_wrapper.domain.operations import (
    EncodingProfile,
    MediaOperation,
    OperationPlan,
    OutputTarget,
    PreservationPolicy,
    StreamSelection,
)
from media_wrapper.domain.remux import Container


@pytest.fixture
def contract(tmp_path):
    streams = (
        MediaStream(0, 'video', 'h264', width=1920, height=1080, average_frame_rate=Fraction(24),
                    bit_depth=10, pixel_format='yuv420p10le', color_space='bt709'),
        MediaStream(1, 'audio', 'aac', sample_rate=48000, channels=2, channel_layout='stereo'),
        MediaStream(2, 'audio', 'aac', sample_rate=44100, channels=1, channel_layout='mono'),
    )
    source = MediaFile(tmp_path / 'clip.mov', 'mov,mp4', 2, 20_000, streams,
                       tags=(('title', 'Film'),), chapters=(MediaChapter(0, 2, 'Intro'),))
    plan = OperationPlan(MediaOperation.REMUX, source, tuple(StreamSelection(i) for i in range(3)),
                         OutputTarget(tmp_path / 'clip.mp4', Container.MP4))
    return plan, replace(source, path=plan.output.path)


def chapter_track(index=3):
    return MediaStream(index, 'data', 'bin_data', codec_tag='text', tags=(('handler_name', 'SubtitleHandler'),))


def test_chapter_track_is_the_only_recognized_generated_track(contract):
    plan, output = contract
    output = replace(output, streams=(*output.streams, chapter_track()))
    verify_output(plan, output)
    with pytest.raises(OutputVerificationError, match='Unexpected output streams'):
        verify_output(plan, replace(output, streams=(*output.streams, chapter_track(4))))
    for extra in (MediaStream(4, 'data', 'unknown', codec_tag='tmcd'), MediaStream(4, 'audio', 'aac')):
        with pytest.raises(OutputVerificationError, match='Unexpected output streams'):
            verify_output(plan, replace(output, streams=(*output.streams, extra)))
    with pytest.raises(OutputVerificationError, match='Missing selected streams'):
        verify_output(plan, replace(output, streams=(*output.streams[:2], chapter_track(2))))
    with pytest.raises(OutputVerificationError, match='Unexpected output streams'):
        verify_output(plan, replace(output, streams=(chapter_track(0), *output.streams[:3])))


def test_wrong_selected_data_tag_fails_even_with_same_codec(contract):
    plan, output = contract
    source_data = MediaStream(3, 'data', 'bin_data', codec_tag='gpmd')
    plan = replace(plan, media=replace(plan.media, streams=(*plan.media.streams, source_data)),
                   streams=(*plan.streams, StreamSelection(3)))
    output = replace(output, streams=(*output.streams, replace(source_data, codec_tag='junk')))
    with pytest.raises(OutputVerificationError, match="data format: expected 'gpmd', found 'junk'"):
        verify_output(plan, output)


@pytest.mark.parametrize(('index', 'patch', 'rule'), [
    (0, {'codec': 'hevc'}, 'type or codec'),
    (0, {'width': 1280}, 'resolution'),
    (0, {'average_frame_rate': Fraction(30)}, 'frame rate'),
    (0, {'average_frame_rate': None}, 'frame rate'),
    (0, {'bit_depth': 8}, 'bit depth'),
    (0, {'color_space': 'bt2020nc'}, 'color space'),
    (1, {'sample_rate': 44100}, 'sample rate'),
    (1, {'channels': 1}, 'channel count'),
    (1, {'channel_layout': None}, 'channel layout'),
])
def test_selected_stream_properties_have_specific_errors(contract, index, patch, rule):
    plan, output = contract
    streams = list(output.streams)
    streams[index] = replace(streams[index], **patch)
    with pytest.raises(OutputVerificationError, match=rf'Output stream {index} .*{rule}'):
        verify_output(plan, replace(output, streams=tuple(streams)))


def test_short_copied_clip_with_quicktime_edit_list(contract):
    plan, output = contract
    source = replace(plan.media.streams[0], average_frame_rate=Fraction(8000, 333),
                     nominal_frame_rate=Fraction(24), frame_count=24, duration=.999)
    plan = replace(plan, media=replace(plan.media, streams=(source, *plan.media.streams[1:])))
    copied = replace(source, average_frame_rate=Fraction(1500, 61), duration=.976)
    output = replace(output, streams=(copied, *output.streams[1:]))
    verify_output(plan, output)
    for bad in (replace(copied, frame_count=23), replace(copied, frame_count=None),
                replace(copied, nominal_frame_rate=Fraction(25)), replace(copied, duration=.8),
                replace(copied, average_frame_rate=Fraction(30))):
        with pytest.raises(OutputVerificationError, match='frame rate'):
            verify_output(plan, replace(output, streams=(bad, *output.streams[1:])))
    encoded = replace(plan, streams=(StreamSelection(0, EncodingProfile('libx264', fps=Fraction(24))),
                                     *plan.streams[1:]))
    with pytest.raises(OutputVerificationError, match='frame rate'):
        verify_output(encoded, output)


def test_requested_pixel_format_and_stream_order(contract):
    plan, output = contract
    profile = EncodingProfile('libx264', pixel_format='yuv420p')
    plan = replace(plan, streams=(StreamSelection(0, profile), *plan.streams[1:]))
    with pytest.raises(OutputVerificationError, match='pixel format'):
        verify_output(plan, output)
    video, first, second = output.streams
    video = replace(video, pixel_format='yuv420p', bit_depth=8)
    verify_output(plan, replace(output, streams=(video, first, second)))
    with pytest.raises(OutputVerificationError, match='sample rate'):
        verify_output(plan, replace(output, streams=(video, second, first)))


def test_output_size_and_duration_are_independent_rules(contract):
    plan, output = contract
    with pytest.raises(OutputVerificationError, match='Invalid output size'):
        verify_output(plan, replace(output, size_bytes=0))
    with pytest.raises(OutputVerificationError, match='Output duration'):
        verify_output(plan, replace(output, duration=0.1))
    with pytest.raises(OutputSizeLimitError, match='20,000 bytes exceeds 19,999 bytes'):
        verify_output(replace(plan, target_size_bytes=19_999), output)
    with pytest.raises(OutputVerificationError, match='Output container probe format'):
        verify_output(plan, replace(output, format_name='matroska,webm'))


def test_selected_program_duration_excludes_auxiliary_overhang(contract):
    plan, output = contract
    program = tuple(replace(stream, duration=2.0) for stream in plan.media.streams)
    telemetry = MediaStream(3, 'data', 'bin_data', codec_tag='gpmd', duration=10.0)
    plan = replace(plan, media=replace(plan.media, duration=10.0, streams=(*program, telemetry)))
    output = replace(output, streams=program)
    verify_output(plan, output)
    truncated = (*program[:2], replace(program[2], duration=0.25))
    with pytest.raises(OutputVerificationError, match=r'Output stream 2 .*duration'):
        verify_output(plan, replace(output, streams=truncated))


def test_metadata_and_chapter_policies_are_independent(contract):
    plan, output = contract
    strip = replace(plan, metadata_policy=PreservationPolicy.STRIP)
    verify_output(strip, replace(output, tags=()))
    with pytest.raises(OutputVerificationError, match='Global metadata removal'):
        verify_output(strip, output)
    with pytest.raises(OutputVerificationError, match='Global metadata title'):
        verify_output(plan, replace(output, tags=()))
    with pytest.raises(OutputVerificationError, match='Chapter 1 title'):
        verify_output(plan, replace(output, chapters=(MediaChapter(0, 2, 'Other'),)))
    with pytest.raises(OutputVerificationError, match='Chapter 1 end time'):
        verify_output(plan, replace(output, chapters=(MediaChapter(0, 1, 'Intro'),)))
    strip_chapters = replace(plan, chapter_policy=PreservationPolicy.STRIP)
    with pytest.raises(OutputVerificationError, match='Chapter count: expected 0'):
        verify_output(strip_chapters, output)
    with pytest.raises(OutputVerificationError, match='Unexpected output streams'):
        verify_output(strip_chapters, replace(output, chapters=(), streams=(*output.streams, chapter_track())))


def test_inventory_reports_mapped_source_indices_and_actual_codec_tags(contract):
    plan, output = contract
    plan = replace(plan, streams=(StreamSelection(2), StreamSelection(0)))
    output = replace(output, path=Path('output.mp4'), streams=(*output.streams, chapter_track()))
    inventory = stream_inventory(plan, output)
    assert 'Stream 0: audio/aac (input stream 2, copy)' in inventory
    assert 'Stream 3: data/bin_data (text)' in inventory
