from dataclasses import replace
from pathlib import Path

import pytest

from media_wrapper.application.size_estimate import estimate_output
from media_wrapper.domain.conversion import ConversionRequest
from media_wrapper.domain.media import MediaFile, MediaStream
from media_wrapper.domain.operations import MediaOperation
from media_wrapper.domain.remux import Container


@pytest.mark.parametrize('mode,expected', [('quality', 'Size varies'), ('bitrate', '15.5 MiB'), ('target', '100.0 MiB')])
def test_estimates_use_selected_rates_and_target_policy(mode, expected):
    media = MediaFile(Path('/source.mkv'), duration=60,
                      streams=(MediaStream(0, 'video', 'h264'), MediaStream(1, 'audio', 'aac')))
    request = ConversionRequest(Path('/out.mkv'), Container.MATROSKA,
                                ((0, 'libx264'), (1, 'aac')), mode=mode,
                                video_bitrate=2000000, audio_bitrate=128000,
                                target_size_bytes=104857600 if mode == 'target' else None)
    assert expected in estimate_output(media, request)


def test_estimates_do_not_invent_rates_for_a_partial_copy():
    media = MediaFile(Path('/input.mkv'), size_bytes=20000000,
                      streams=(MediaStream(0, 'video', 'h264'), MediaStream(1, 'audio', 'aac')))
    request = ConversionRequest(Path('/output.mkv'), Container.MATROSKA, ((0, 'copy'), (1, 'copy')),
                                operation=MediaOperation.REMUX)
    assert '19.5 MiB' in estimate_output(media, request)
    assert estimate_output(media, replace(request, tracks=((0, 'copy'), (1, 'omit')))) == 'Size unknown until encoded.'
