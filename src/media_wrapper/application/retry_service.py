"""Revalidate terminal attempts without mutating the queue on the worker thread."""
from dataclasses import dataclass
from pathlib import Path

from media_wrapper.application.batch_validation import (
    BatchValidation,
    Fingerprint,
    fingerprint,
)
from media_wrapper.application.hardware_selection import cpu_retry_plan
from media_wrapper.application.operation_validation import path_key
from media_wrapper.domain.capabilities import GPU_ENCODERS
from media_wrapper.domain.operations import OperationPlan
from media_wrapper.domain.tasks import RETRYABLE, StagedOutput, TaskRecord
from media_wrapper.infrastructure.ffmpeg.binary_resolver import Binaries


@dataclass(frozen=True)
class PreparedRetries:
    plans: tuple[OperationPlan, ...]
    fingerprints: dict[Path, Fingerprint]
    recoveries: dict[Path, StagedOutput]
    errors: tuple[str, ...]


def prepare_retries(records: tuple[TaskRecord, ...], binaries: Binaries, reserved: tuple[Path, ...],
                    *, cpu: bool = False) -> PreparedRetries:
    protected = {path_key(path) for path in reserved}
    batch = BatchValidation(binaries)
    plans, errors, fingerprints, recoveries = [], [], {}, {}
    for record in records:
        if record.status not in RETRYABLE or (cpu and not any(
                stream.profile.encoder in GPU_ENCODERS for stream in record.plan.streams)):
            continue
        source = record.plan.media.path
        try:
            expected = record.source_fingerprint
            if expected is None or expected != fingerprint(source):
                raise ValueError('Source changed or its original fingerprint is unavailable. Inspect it again.')
            plan = cpu_retry_plan(record.plan) if cpu else record.plan
            destination = plan.output.path
            key = path_key(destination)
            if key in protected:
                raise ValueError('Another queued job reserves this destination.')
            recovery = None if cpu else record.recoverable_output
            if recovery is not None and recovery.plan.output.execution_path.is_file():
                if destination.exists() or destination.is_symlink():
                    raise ValueError('Destination already exists. Choose a new filename.')
                recoveries[destination] = recovery
            else:
                plan = batch.validate(plan, expected)
            plans.append(plan)
            fingerprints[source] = expected
            protected.add(key)
        except Exception as error:  # noqa: BLE001 - report each blocked job independently
            errors.append(f'{source}: {error}')
    return PreparedRetries(tuple(plans), fingerprints, recoveries, tuple(errors))
