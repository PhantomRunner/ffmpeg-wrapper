"""Read-only draft preparation over existing media, policy and command services."""
from collections import Counter
from dataclasses import dataclass, replace
from pathlib import Path
from threading import Event

from media_wrapper.application.batch_validation import BatchValidation
from media_wrapper.application.conversion_service import conversion_plan
from media_wrapper.application.operation_service import (
    operation_warnings,
    prepare_operation,
)
from media_wrapper.application.operation_validation import (
    path_identity,
    path_key,
    validate_output_name,
)
from media_wrapper.application.validation_preview import FileValidation, blocked
from media_wrapper.domain.containers import CONTAINERS
from media_wrapper.domain.custom_options import parse_custom_options
from media_wrapper.domain.draft import DraftOptions
from media_wrapper.domain.inspection import OperationCancelled
from media_wrapper.domain.operations import (
    MediaOperation,
    OperationPlan,
    OutputTarget,
    PlanValidationError,
    StreamSelection,
    ValidationCode,
)
from media_wrapper.domain.output_naming import draft_output_name
from media_wrapper.infrastructure.ffmpeg.command_builder import build_passes


@dataclass(frozen=True)
class DraftInput:
    id: str
    path: Path
    options: DraftOptions | None
    probe_error: str
    already_queued: bool
    fingerprint: tuple[int, int] | None
    source_id: str
    operation: MediaOperation


@dataclass(frozen=True)
class DraftSnapshot:
    revision: int
    inputs: tuple[DraftInput, ...]
    sources: tuple[Path, ...]


@dataclass(frozen=True)
class PreparedItem:
    source: DraftInput
    validation: FileValidation
    plan: OperationPlan | None = None
    fingerprint: tuple[int, int] | None = None


@dataclass(frozen=True)
class PreparedDraft:
    snapshot: DraftSnapshot
    items: tuple[PreparedItem, ...]

    @property
    def ready(self):
        return tuple(item for item in self.items if item.plan is not None and item.validation.ready)


def snapshot_draft(draft, output_ids=None) -> DraftSnapshot:
    """Included outputs, or exactly the named ones when the caller processes a subset."""
    inputs = []
    for output in draft.outputs.values():
        if not (output.included if output_ids is None else output.id in output_ids):
            continue
        item, operation = draft.items[output.source_id], output.operation
        options = output.options.get(operation)
        error = ''
        if not item.inspected:
            error = (item.inspection.error or item.inspection.status.value
                     if item.inspection else 'Inspect this source first.')
        inputs.append(DraftInput(output.id, item.path, options, error,
                                 bool(options and output.queued.get(operation) == options),
                                 item.fingerprint, item.id, operation))
    return DraftSnapshot(draft.revision, tuple(inputs), tuple(item.path for item in draft.items.values()))


def requested_destination(options: DraftOptions, source: Path, operation, index):
    if options.output_override:
        return Path(options.output_override).expanduser().absolute()
    folder = Path(options.folder).expanduser().absolute() if options.folder.strip() else source.parent
    suffix = CONTAINERS[options.request.container].extension
    return folder / draft_output_name(options.template, source, operation, index, suffix)


def prepare_draft(snapshot: DraftSnapshot, binaries, capabilities=None, reserved=(), event=None) -> PreparedDraft:
    """Run on a worker. Never create outputs, mutate drafts or add queue jobs."""
    event = event or Event()
    destinations, initial_errors = {}, {}
    for index, source in enumerate(snapshot.inputs, 1):
        if event.is_set():
            raise OperationCancelled('Validation cancelled.')
        try:
            if source.probe_error or source.options is None:
                raise PlanValidationError(ValidationCode.INPUT, source.probe_error or 'Inspect this source first.')
            if source.already_queued:
                raise ValueError('These settings were already added to the queue. Change settings to create another job.')
            destination = requested_destination(source.options, source.path, source.operation, index)
            validate_output_name(destination)
            destinations[source.id] = destination
        except (ValueError, OSError) as error:
            initial_errors[source.id] = error
    fixed = Counter(path_key(destinations[s.id]) for s in snapshot.inputs
                    if s.id in destinations and not s.options.auto_number)
    protected = {path_key(path) for path in (*snapshot.sources, *reserved)}
    allocated = protected | set(fixed)
    directory_keys = {}
    batch = BatchValidation(binaries, event)
    results = []
    next_numbers = {}
    for source in snapshot.inputs:
        operation = source.operation
        destination = destinations.get(source.id)
        try:
            if event.is_set():
                raise OperationCancelled('Validation cancelled.')
            if source.id in initial_errors:
                raise initial_errors[source.id]
            directory = destination.parent
            if directory not in directory_keys:
                if not directory.is_dir():
                    raise PlanValidationError(ValidationCode.OUTPUT, 'Choose an existing output folder.')
                directory_keys[directory] = (path_identity(directory), {path_key(path) for path in directory.iterdir()})
            directory_identity, existing = directory_keys[directory]
            key = path_key(destination)
            if source.options.auto_number:
                original, original_key = destination, key
                number = next_numbers.get(original_key, 1)
                while key in allocated or key in existing:
                    if event.is_set():
                        raise OperationCancelled('Validation cancelled.')
                    destination = original.with_name(f'{original.stem}_{number}{original.suffix}')
                    key, number = path_key(destination), number + 1
                next_numbers[original_key] = number
            elif key in protected or key in existing or fixed[key] > 1:
                raise PlanValidationError(ValidationCode.OUTPUT,
                                          'Output collides with a source, queued destination, existing file or another draft output. Choose a name or enable auto-numbering.')
            allocated.add(key)
            request = replace(source.options.request, destination=destination)
            media, fingerprint = batch.inspect(source.path, source.fingerprint)
            if any(stream.index is None for stream in media.streams):
                raise PlanValidationError(ValidationCode.STREAM, 'FFprobe returned a stream without an index. Inspect this source with a working FFprobe before processing.')
            if operation == MediaOperation.REMUX:
                if any(action not in ('copy', 'omit') for _, action in request.tracks):
                    raise PlanValidationError(ValidationCode.OPTION, 'Remux must copy every included stream.')
                mapped = tuple(i for i, action in request.tracks if action != 'omit')
                if request.track_order and (len(request.track_order) != len(mapped)
                                            or set(request.track_order) != set(mapped)):
                    raise PlanValidationError(ValidationCode.STREAM, 'Track order must list every copied stream.')
                plan = OperationPlan(MediaOperation.REMUX, media,
                                     tuple(StreamSelection(i) for i in (request.track_order or mapped)),
                                     OutputTarget(destination, request.container),
                                     metadata_policy=request.metadata_policy, chapter_policy=request.chapter_policy,
                                     custom_options=parse_custom_options(request.custom_arguments),
                                     deep_verify=request.deep_verify)
            else:
                plan = conversion_plan(media, request, capabilities)
            target = replace(plan.output, directory_identity=directory_identity)
            plan = replace(plan, output=target, source_id=source.source_id, output_id=source.id)
            available = batch.encoders_for(plan)
            preview = prepare_operation(plan, available_encoders=available)
            validated = replace(preview, output=target)
            commands = build_passes(binaries.ffmpeg, preview, available,
                                    preview.output.execution_path.with_suffix('.passlog'))
            excluded = {index for index, action in request.tracks if action == 'omit'}
            warnings = list(operation_warnings(validated))
            if excluded:
                warnings.append('Excluded tracks: ' + ', '.join(
                    f'#{track.index} {media.stream_role(track)}' + (f' ({track.title})' if track.title else '')
                    for track in media.streams if track.index in excluded))
            validation = FileValidation(destination, warnings=tuple(warnings), commands=tuple(tuple(c) for c in commands))
            results.append(PreparedItem(source, validation, validated, fingerprint))
        except OperationCancelled:
            raise
        except Exception as error:  # noqa: BLE001 - per-source isolation is intentional
            results.append(PreparedItem(source, blocked(destination, error)))
    return PreparedDraft(snapshot, tuple(results))
