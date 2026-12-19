"""Export finished attempts without the commands, full paths or raw diagnostic logs."""
from pathlib import Path

from media_wrapper.domain.tasks import TERMINAL, TaskRecord, TaskStatus
from media_wrapper.infrastructure.json_documents import write_document


def export_results(path: Path, records: tuple[TaskRecord, ...]) -> Path:
    results = []
    for record in records:
        if record.status not in TERMINAL:
            continue
        plan = record.plan
        verified = record.status == TaskStatus.COMPLETED and record.result is not None
        results.append({
            'attempt_id': record.id,
            'source': plan.media.path.name,
            'output': plan.output.path.name,
            'operation': plan.operation.value,
            'status': record.status.value,
            'finished_at': record.finished_at,
            'elapsed_seconds': record.elapsed_seconds,
            'source_bytes': plan.media.size_bytes,
            'output_bytes': record.result.size_bytes if verified else None,
            'verified': verified,
            'output_codecs': [s.codec for s in record.result.streams] if verified else [],
        })
    if not results:
        raise ValueError('No finished jobs match the current filter.')
    write_document(path, {'kind': 'media-wrapper-results', 'version': 1, 'results': results})
    return path
