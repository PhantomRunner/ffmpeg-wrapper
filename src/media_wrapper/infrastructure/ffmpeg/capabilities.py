"""What the selected build reports about itself."""
from pathlib import Path
from threading import Event

from media_wrapper.domain.capabilities import BuildCapabilities
from media_wrapper.infrastructure.ffmpeg.encoders import parse_encoders
from media_wrapper.infrastructure.ffmpeg.probe_service import run_cancellable_probe


def read_binary(ffmpeg: Path, option: str, event: Event) -> str:
    result = run_cancellable_probe([str(ffmpeg), '-hide_banner', option], event, timeout=15)
    if result.returncode:
        raise RuntimeError(f'Capability query failed: {result.stderr[-4000:]}')
    return result.stdout


def discover_build(ffmpeg: Path, event: Event) -> BuildCapabilities:
    return BuildCapabilities(read_binary(ffmpeg, '-version', event), read_binary(ffmpeg, '-buildconf', event),
                             parse_encoders(read_binary(ffmpeg, '-encoders', event)))
