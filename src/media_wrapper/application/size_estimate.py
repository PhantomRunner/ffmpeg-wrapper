"""Fast, filesystem-free estimates using the same target-size policy as execution."""
import math

from media_wrapper.application.conversion_service import conversion_plan
from media_wrapper.domain.conversion import ConversionRequest
from media_wrapper.domain.media import MediaFile
from media_wrapper.domain.operations import MediaOperation
from media_wrapper.domain.target_size import apply_target_size
from media_wrapper.i18n import t


def estimate_output(media: MediaFile, request: ConversionRequest) -> str:
    """Unknown and quality-controlled streams never get invented rates."""
    duration = media.duration if media.duration and math.isfinite(media.duration) and media.duration > 0 else None
    sources = {stream.index: stream for stream in media.streams}
    if request.operation == MediaOperation.REMUX:
        copied = [index for index, action in request.tracks if action != 'omit']
        rates = [sources[index].bit_rate for index in copied]
        if copied and duration and all(rates):
            size = sum(rates) * duration / 8 / .98
        elif media.size_bytes and set(copied) == set(sources):
            size = media.size_bytes * 1.02
        else:
            return 'Size unknown until encoded.'
        return t('Approximate output: {size} MiB; actual muxing size may differ.', size=f'{size / 1048576:.1f}')
    if request.mode in ('quality', 'default'):
        return 'Size varies with content and quality; no reliable estimate before encoding.'
    if duration is None:
        return 'Estimate unavailable: source duration is unknown.'
    plan = apply_target_size(conversion_plan(media, request))
    if not plan.streams:
        return 'Select at least one stream for an estimate.'
    rates = [sources[s.index].bit_rate if s.profile.encoder == 'copy' else s.profile.bitrate for s in plan.streams]
    if not all(rates):
        return 'Estimate unavailable: every selected stream needs a known bitrate.'
    result = t('Estimated output: {size} MiB (2% muxing reserve; actual size may differ).',
               size=f'{sum(rates) * duration / 8 / .98 / 1048576:.1f}')
    if plan.two_pass:
        video = next(s for s in plan.streams if s.profile.encoder == 'libx264')
        result += t(' Two-pass video: {rate} kb/s.', rate=f'{video.profile.bitrate / 1000:.0f}')
    return result
