"""Constant-quality controls for GPU encoders, expressed on the software CRF scale.

A plan keeps the CRF the user chose for x264, x265 or SVT-AV1 whichever device
runs it. Only the generated command carries the encoder's own number, so a CPU
retry returns to exactly the requested quality.

The NVENC and AMF anchors were measured with VMAF against the software encoders
on 1080p60 material. VAAPI reuses the AMF anchors because it drives the same AMD
hardware; Quick Sync's ICQ scale is documented as CRF-like and is used as is.
"""
from fractions import Fraction

from media_wrapper.domain.capabilities import GPU_ENCODERS

# What libx264, libx265 and libsvtav1 use when no quality is requested.
SOFTWARE_DEFAULT_CRF = {'h264': 23, 'hevc': 28, 'av1': 35}

_IDENTITY = ((0, 0), (51, 51))
_AMD = {'h264': ((0, 6), (18, 24), (23, 30), (28, 35), (51, 51)),
        'hevc': ((0, 8), (20, 28), (24, 32), (28, 36), (51, 51)),
        # AMD exposes the 0-255 AV1 quantizer index instead of the 0-63 scale.
        'av1': ((0, 0), (63, 255))}
_ANCHORS = {
    'nvenc': {'h264': ((0, 1), (18, 18), (23, 25), (28, 30), (51, 51)),
              'hevc': ((0, 1), (20, 22), (24, 26), (28, 30), (51, 51)),
              'av1': ((0, 1), (24, 15), (30, 20), (36, 26), (63, 63))},
    'amf': _AMD, 'vaapi': _AMD,
    'qsv': {'h264': ((0, 1), *_IDENTITY[1:]), 'hevc': ((0, 1), *_IDENTITY[1:]),
            'av1': ((0, 1), (63, 51))},
}


def native_quality(encoder: str, crf: int) -> int:
    """Interpolate between calibrated points; lower always means better."""
    anchors = _ANCHORS[encoder.rsplit('_', 1)[1]][GPU_ENCODERS[encoder]]
    for (left, low), (right, high) in zip(anchors, anchors[1:], strict=False):
        if crf <= right:
            return round(low + (crf - left) * (high - low) / (right - left))
    return anchors[-1][1]


def _peak_rate(width: int | None, height: int | None, fps: Fraction | None) -> int:
    """A ceiling high enough for quality mode, without forcing an exotic codec level.

    NVENC otherwise derives the ceiling from an automatically chosen level, which
    silently holds 1080p60 HEVC near 20 Mb/s whatever quality is requested.
    """
    pixels = (width or 1920) * (height or 1080) * float(fps or 60)
    return 100_000_000 if pixels <= 2560 * 1440 * 60 * 1.05 else 240_000_000


def gpu_rate_options(encoder: str, *, crf: int | None, bitrate: int | None, width: int | None = None,
                     height: int | None = None, fps: Fraction | None = None) -> tuple[tuple[str, object], ...]:
    """FFmpeg options in place of -crf/-b; never leaves a GPU at its 2 Mb/s default."""
    family = encoder.rsplit('_', 1)[1]
    speed = {'nvenc': (('preset', 'p5'),), 'amf': (('quality', 'quality'),)}.get(family, ())
    if bitrate is not None:
        return *speed, ('b', bitrate)
    quality = native_quality(encoder, SOFTWARE_DEFAULT_CRF[GPU_ENCODERS[encoder]] if crf is None else crf)
    if family == 'nvenc':
        peak = _peak_rate(width, height, fps)
        return *speed, ('rc', 'vbr'), ('cq', quality), ('b', 0), ('maxrate', peak), ('bufsize', 2 * peak)
    if family == 'amf':
        return *speed, ('rc', 'cqp'), ('qp_i', quality), ('qp_p', quality)
    if family == 'vaapi':
        return ('rc_mode', 'CQP'), ('global_quality', quality)
    return (('global_quality', quality),)
