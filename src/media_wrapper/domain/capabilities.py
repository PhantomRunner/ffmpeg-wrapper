"""Immutable per-build capability inventory; listing is not runtime proof."""
from dataclasses import dataclass
from enum import Enum


@dataclass(frozen=True)
class BuildCapabilities:
    identity: tuple[str, int, int, str]
    version: str
    configuration: str
    encoders: frozenset[str]
    hwaccels: tuple[str, ...]
    encoder_help: tuple[tuple[str, str], ...]

# Order is preference: a dedicated NVIDIA card before integrated graphics.
GPU_ENCODERS = {
    'h264_nvenc': 'h264', 'hevc_nvenc': 'hevc', 'av1_nvenc': 'av1',
    'h264_qsv': 'h264', 'hevc_qsv': 'hevc', 'av1_qsv': 'av1',
    'h264_amf': 'h264', 'hevc_amf': 'hevc', 'av1_amf': 'av1',
    'h264_vaapi': 'h264', 'hevc_vaapi': 'hevc', 'av1_vaapi': 'av1',
}
# The software encoder that stands for a codec in drafts and CPU retries.
CPU_ENCODERS = {'h264': 'libx264', 'hevc': 'libx265', 'av1': 'libsvtav1'}

class EncoderStatus(str, Enum):
    UNKNOWN = 'Unknown'
    LISTED = 'Listed; not tested'
    WORKING = 'Runtime tested'
    UNAVAILABLE = 'Unavailable'


@dataclass(frozen=True)
class EncoderCapability:
    name: str
    listed: bool
    status: EncoderStatus
    detail: str = ''
    device: str | None = None


@dataclass(frozen=True)
class CapabilityReport:
    build: BuildCapabilities
    gpu: tuple[EncoderCapability, ...]

    def working(self) -> frozenset[str]:
        return frozenset(c.name for c in self.gpu if c.status == EncoderStatus.WORKING)
