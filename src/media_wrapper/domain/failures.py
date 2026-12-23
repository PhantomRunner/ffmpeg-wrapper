"""Classify a failed task, so the interface can say what to do instead of quoting FFmpeg."""
import re

from media_wrapper.domain.capabilities import GPU_ENCODERS
from media_wrapper.domain.tasks import TaskRecord

_MARKERS = (
    ('disk_full', ('no space left', 'not enough space', 'errno 28', 'winerror 112')),
    ('source_changed', ('source changed',)),
    ('folder_lost', ('destination directory changed',)),
    ('too_large', ('strict size limit',)),
    ('no_access', ('permission denied', 'access is denied', 'winerror 5]', 'winerror 32]', 'errno 13')),
    ('missing', ('no such file', 'cannot find the file', 'errno 2]', 'winerror 2]')),
    ('damaged', ('invalid data found', 'moov atom not found', 'error while decoding', 'invalid nal')),
)


def failure_reason(record: TaskRecord) -> str:
    text = f'{record.failure_detail}\n{record.error}'.lower()
    for reason, markers in _MARKERS:
        if any(marker in text for marker in markers):
            return reason
    duration = re.search(r'duration: expected ([\d.]+), found ([\d.]+)', text)
    if duration and float(duration[2]) < float(duration[1]):
        return 'cut_short'
    if any(selection.profile.encoder in GPU_ENCODERS for selection in record.plan.streams):
        return 'gpu'
    return 'verification' if 'verification failed' in text else 'unknown'
