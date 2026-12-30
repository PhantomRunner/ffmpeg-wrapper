"""Run Qt tests without requiring a display server."""
import os
from dataclasses import replace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import subprocess
from pathlib import Path

import pytest

from media_wrapper.application.media_service import MediaService
from media_wrapper.domain.operations import (
    MediaOperation,
    OperationPlan,
    OutputTarget,
    StreamSelection,
)
from media_wrapper.domain.remux import Container
from media_wrapper.infrastructure.ffmpeg.binary_resolver import resolve
from media_wrapper.infrastructure.ffmpeg.command_builder import build_passes


@pytest.fixture(autouse=True)
def no_background_gpu_tests(monkeypatch):
    """Opening a window must not depend on, or wait for, the graphics card of this computer."""
    from media_wrapper.application import capability_service
    from media_wrapper.domain.capabilities import EncoderCapability, EncoderStatus
    monkeypatch.setattr(capability_service, 'test_gpu_encoder', lambda _ffmpeg, encoder, _event=None, device=None, **_options:
                        EncoderCapability(encoder, True, EncoderStatus.UNAVAILABLE, 'Not tested here', device))


@pytest.fixture
def sample(tmp_path):
    try:
        binaries = resolve()
    except (FileNotFoundError, RuntimeError) as error:
        pytest.skip(str(error))
    source = tmp_path/'source ü.wav'
    subprocess.run([str(binaries.ffmpeg), '-v', 'error', '-f', 'lavfi', '-i', 'sine=duration=0.1',
                    '-n', str(source)], check=True, capture_output=True, timeout=15)
    media = MediaService(binaries).inspect(source)
    plan = OperationPlan(MediaOperation.REMUX, media, (StreamSelection(0),),
                         OutputTarget(tmp_path/'result.mkv', Container.MATROSKA))
    return binaries, plan


@pytest.fixture
def video_sample(sample, tmp_path):
    binaries, plan = sample
    source = tmp_path/'video ü.mkv'
    subprocess.run([str(binaries.ffmpeg), '-v', 'error', '-f', 'lavfi', '-i', 'testsrc2=s=96x64:r=24:d=0.5',
                    '-i', str(plan.media.path), '-c:v', 'ffv1', '-c:a', 'copy', '-n', str(source)],
                   check=True, capture_output=True, timeout=15)
    return binaries, replace(plan, media=MediaService(binaries).inspect(source))


def add_job(queue, plan, binaries):
    record, = queue.add_many((plan,), binaries)
    return record


def build_command(ffmpeg, plan, available_encoders=frozenset()):
    return build_passes(ffmpeg, plan, available_encoders, Path('passlog'))[0]
