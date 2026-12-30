"""Describe build support separately from runtime-tested GPU capability."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event

from media_wrapper.domain.capabilities import (
    GPU_ENCODERS,
    CapabilityReport,
    EncoderCapability,
    EncoderStatus,
)
from media_wrapper.domain.inspection import OperationCancelled
from media_wrapper.infrastructure.ffmpeg.capabilities import discover_build
from media_wrapper.infrastructure.ffmpeg.gpu_probe import test_gpu_encoder


def render_devices() -> tuple[str, ...]:
    """Linux render nodes. A laptop has one per GPU and only some of them can encode."""
    return tuple(sorted(str(path) for path in Path('/dev/dri').glob('renderD*')))


def _test_encoder(ffmpeg: Path, capability: EncoderCapability, event: Event, device: str | None) -> EncoderCapability:
    if not capability.listed:
        return capability
    devices: tuple[str | None, ...] = (device,)
    if capability.name.endswith('_vaapi') and device is None:
        devices = render_devices() or (None,)
    for candidate in devices:
        result = test_gpu_encoder(ffmpeg, capability.name, event, candidate)
        if result.status == EncoderStatus.WORKING:
            break
    return result


def scan_capabilities(ffmpeg: Path, event: Event, *, test_gpu: bool, device: str | None = None) -> CapabilityReport:
    try:
        build = discover_build(ffmpeg, event)
    except OperationCancelled as error:
        raise OperationCancelled('Capability scan cancelled.') from error
    gpu = tuple(EncoderCapability(name, name in build.encoders,
                                 EncoderStatus.LISTED if name in build.encoders else EncoderStatus.UNAVAILABLE,
                                 'Not runtime tested' if name in build.encoders else 'Not listed by this FFmpeg build')
                for name in GPU_ENCODERS)
    if test_gpu:
        # Each test is one short process; a few at a time keeps startup quick without
        # exceeding the encoder session limit of consumer cards.
        with ThreadPoolExecutor(max_workers=3, thread_name_prefix='gpu-test') as pool:
            gpu = tuple(pool.map(lambda c: _test_encoder(ffmpeg, c, event, device), gpu))
    return CapabilityReport(build, gpu)
