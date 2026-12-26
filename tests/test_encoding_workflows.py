from dataclasses import replace
from pathlib import Path

import pytest

from media_wrapper.application.size_estimate import estimate_output, estimate_plan_size
from media_wrapper.domain.conversion import ConversionRequest
from media_wrapper.domain.media import MediaFile, MediaStream
from media_wrapper.domain.operations import (
    EncodingProfile,
    MediaOperation,
    OperationPlan,
    OutputTarget,
    StreamSelection,
)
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


def test_estimates_do_not_invent_rates_for_partial_copy_or_quality():
    media = MediaFile(Path('/input.mkv'), size_bytes=20000000,
                      streams=(MediaStream(0, 'video', 'h264'), MediaStream(1, 'audio', 'aac')))
    plan = OperationPlan(MediaOperation.REMUX, media, (StreamSelection(0), StreamSelection(1)),
                         OutputTarget(Path('/output.mkv'), Container.MATROSKA))
    assert estimate_plan_size(plan) == 20400000
    assert estimate_plan_size(replace(plan, streams=(StreamSelection(0),))) is None
    quality = replace(plan, streams=(StreamSelection(0, EncodingProfile('libx264', crf=23)),))
    assert estimate_plan_size(quality) is None
