"""Explicit CPU/GPU/Auto planning from runtime evidence, never silent fallback."""
from dataclasses import replace

from media_wrapper.domain.capabilities import (
    CPU_ENCODERS,
    GPU_ENCODERS,
    CapabilityReport,
    EncoderStatus,
)
from media_wrapper.domain.media import MediaStream
from media_wrapper.domain.operations import EncodingProfile, OperationPlan

_CODECS = {encoder: codec for codec, encoder in CPU_ENCODERS.items()} | {'libaom-av1': 'av1'}
_GPU_PIXEL_FORMATS = {'yuv420p', 'yuvj420p', 'nv12', 'yuv420p10le', 'p010le'}


def _cpu_only_reason(stream: MediaStream | None, profile: EncodingProfile, codec: str, plan: OperationPlan) -> str:
    """Explain requests a GPU cannot honour exactly; an empty string means it can."""
    if plan.target_size_bytes is not None or plan.two_pass:
        return 'an exact file size needs two-pass CPU encoding'
    if profile.codec_profile or profile.level:
        return 'a codec profile or level was requested'
    pixel_format = profile.pixel_format or (stream.pixel_format if stream else None)
    if pixel_format and pixel_format not in _GPU_PIXEL_FORMATS:
        return f'{pixel_format} would lose color detail on a GPU'
    ten_bit = '10' in (profile.pixel_format or '') or (not profile.pixel_format and stream and (stream.bit_depth or 8) > 8)
    if codec == 'h264' and ten_bit:
        return '10-bit H.264 is not a portable GPU format'
    return ''


def select_hardware(plan: OperationPlan, report: CapabilityReport | None, mode: str,
                    preferred: str = 'auto') -> OperationPlan:
    if mode == 'CPU':
        return plan
    if mode not in {'GPU', 'Auto', 'Prefer GPU'}:
        raise ValueError('Unknown hardware mode')
    working = tuple(c for c in report.gpu if c.status == EncoderStatus.WORKING) if report else ()
    sources = {stream.index: stream for stream in plan.media.streams}
    streams, decisions, device = [], [], None
    for selection in plan.streams:
        profile = selection.profile
        codec = _CODECS.get(profile.encoder)
        if codec is None:
            streams.append(selection)
            continue
        candidates = [c for c in working if GPU_ENCODERS[c.name] == codec and (preferred == 'auto' or c.name == preferred)]
        reason = _cpu_only_reason(sources.get(selection.index), profile, codec, plan)
        if reason or not candidates:
            if mode == 'GPU':
                raise ValueError(f'The GPU cannot be used here: {reason}. Choose CPU or Prefer GPU.' if reason else
                                 'No matching runtime-tested GPU encoder for this codec. Test GPUs in Settings or choose CPU.')
            streams.append(selection)
            decisions.append(f"{mode} selected CPU {profile.encoder}: {reason or 'no matching runtime-tested GPU'}")
            continue
        chosen = candidates[0]
        if chosen.name.endswith('_vaapi'):
            device = chosen.device
        streams.append(replace(selection, profile=replace(profile, encoder=chosen.name, preset=None)))
        decisions.append(f'{mode} selected {chosen.name} (runtime tested; rechecked before execution)')
    if mode == 'GPU' and not any(s.profile.encoder in GPU_ENCODERS for s in streams):
        raise ValueError('Select H.264, H.265 or AV1 video encoding to use GPU mode')
    fallback = mode == 'Prefer GPU' and any(s.profile.encoder in GPU_ENCODERS for s in streams)
    if fallback:
        decisions.append('CPU fallback is authorized if the hardware runtime check fails before encoding')
    return replace(plan, streams=tuple(streams), hardware_device=device,
                   hardware_note='; '.join(decisions), cpu_fallback=fallback)


def _cpu_profile(profile: EncodingProfile) -> EncodingProfile:
    encoder = CPU_ENCODERS[GPU_ENCODERS[profile.encoder]]
    # The CRF is already on the software scale, so the requested quality is unchanged.
    return replace(profile, encoder=encoder, preset=None if encoder == 'libsvtav1' else 'medium')


def cpu_retry_plan(plan: OperationPlan) -> OperationPlan:
    if not any(s.profile.encoder in GPU_ENCODERS for s in plan.streams):
        raise ValueError('This plan does not use a GPU encoder')
    streams = tuple(replace(s, profile=_cpu_profile(s.profile)) if s.profile.encoder in GPU_ENCODERS else s
                    for s in plan.streams)
    return replace(plan, streams=streams, output=replace(plan.output, temporary_path=None), hardware_device=None,
                   hardware_note='User explicitly requested CPU retry; previous attempt and partial output retained.',
                   cpu_fallback=False)
