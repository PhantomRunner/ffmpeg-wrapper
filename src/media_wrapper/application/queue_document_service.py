"""Save intent and revalidate an entire imported queue before adding any jobs."""
from pathlib import Path

from media_wrapper.application.batch_service import path_key
from media_wrapper.application.batch_validation import BatchValidation, Fingerprint, fingerprint
from media_wrapper.application.operation_validation import validate_output_name
from media_wrapper.domain.media import MediaFile
from media_wrapper.domain.operations import OperationPlan
from media_wrapper.domain.queue_document import (
    parse_definition,
    plan_payload,
    queue_entries,
)
from media_wrapper.infrastructure.ffmpeg.binary_resolver import Binaries
from media_wrapper.infrastructure.json_documents import read_document, write_document


def save_queue(path: Path, plans: tuple[OperationPlan, ...], *,
               fingerprints: tuple[Fingerprint | None, ...] | None = None) -> Path:
    jobs = []
    protected = {path_key(plan.media.path) for plan in plans}
    for plan, expected in zip(plans, fingerprints if fingerprints is not None else (None,) * len(plans), strict=True):
        source = plan.media.path
        current = fingerprint(source)
        if expected is not None and current != expected:
            raise ValueError(f'Source changed since this job was prepared. Inspect it again: {source}')
        key = path_key(plan.output.path)
        if key in protected:
            raise ValueError(f'Queue output collision: {plan.output.path}. Select jobs with distinct destinations.')
        protected.add(key)
        jobs.append(plan_payload(plan, current))
    payload = {'kind': 'media-wrapper-queue', 'version': 1, 'jobs': jobs}
    queue_entries(payload)
    write_document(path, payload)
    return path


def load_queue(path: Path, binaries: Binaries, reserved: tuple[Path, ...] = ()) -> tuple[OperationPlan, ...]:
    return load_queue_snapshot(path, binaries, reserved)[0]


def load_queue_snapshot(path: Path, binaries: Binaries, reserved: tuple[Path, ...] = ()) -> tuple[
    tuple[OperationPlan, ...], dict[Path, Fingerprint]
]:
    """Return plans and the exact fingerprints validated in a single document read."""
    entries = queue_entries(read_document(path))
    # Parse every definition before inspecting any user-specified file.
    definitions = []
    for entry in entries:
        source = entry.get('source')
        if not isinstance(source, str):
            raise ValueError('Missing queue source')  # noqa: TRY004 - invalid serialized value
        placeholder = MediaFile(Path(source))
        definition = parse_definition(entry, placeholder)
        validate_output_name(definition.output.path)
        definitions.append(definition)
    keys = {path_key(p) for p in (*reserved, *(plan.media.path for plan in definitions))}
    for directory in {plan.output.path.parent for plan in definitions}:
        if directory.is_dir():
            keys.update(path_key(p) for p in directory.iterdir())
    for definition in definitions:
        key = path_key(definition.output.path)
        if key in keys:
            raise ValueError(f'Imported queue output collision: {definition.output.path}')
        keys.add(key)
    batch = BatchValidation(binaries)
    fingerprints, plans = {}, []
    for entry, definition in zip(entries, definitions, strict=True):
        expected = tuple(entry['fingerprint'])
        plans.append(batch.validate(definition, expected))
        fingerprints[definition.media.path] = expected
    for source, expected in fingerprints.items():
        if fingerprint(source) != expected:
            raise ValueError(f'Source changed during queue import: {source}')
    return tuple(plans), fingerprints
