"""What the simple screen is doing, on top of the shared draft and queue.

The session turns the chosen goal into draft settings, starts them as one run and
reports progress for the run as a whole. It holds no widgets, so the page can be
rebuilt or tested separately.
"""
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path
from time import monotonic

from PySide6.QtCore import QObject, Signal

from media_wrapper.domain.failures import failure_reason
from media_wrapper.domain.goals import (
    GoalError,
    GoalPlan,
    apply_goal,
    audio_tracks,
    plan_goal,
)
from media_wrapper.domain.inspection import InspectionStatus
from media_wrapper.domain.tasks import TERMINAL, TaskRecord, TaskStatus

_ATTEMPTS = 3
TODO = ('ready', 'problem', 'failed', 'cancelled')


@dataclass(frozen=True)
class FileState:
    """kind: reading, unreadable, blocked, ready, problem, waiting, running, done, failed or cancelled."""
    kind: str
    plan: GoalPlan | None = None
    error: GoalError | str | None = None
    record: TaskRecord | None = None
    fraction: float = 0.0


def record_fraction(record: TaskRecord) -> float:
    if record.status in TERMINAL:
        return 1.0
    passes = max(1, record.pass_count)
    return min(1.0, (max(0, record.pass_index - 1) + (record.progress.percent or 0) / 100) / passes)


class HomeSession(QObject):
    changed = Signal()

    def __init__(self, controller, goal, options, parent=None, *, platform=sys.platform):
        super().__init__(parent)
        self.controller, self.goal, self.options = controller, goal, dict(options)
        self.platform, self.audio_ordinal = platform, 0
        self.starting, self.message = False, ''
        self._attempts = 0
        self._plans, self._finished, self._problems = {}, {}, {}
        self._cpu_only, self._keys, self._run = set(), {}, {}
        self._space = (None, 0.0, 0)
        self._clock = None
        controller.prepared.connect(self._prepared)
        controller.rejected.connect(self._rejected)
        controller.changed.connect(self._advance)

    # Choices

    @property
    def folder(self) -> str:
        return self.controller.defaults.get('folder', '')

    def choose(self, *, goal=None, option=None, audio_ordinal=None, folder=None):
        if goal is not None:
            self.goal = goal
        if option is not None:
            self.options[option[0]] = option[1]
        if audio_ordinal is not None:
            self.audio_ordinal = audio_ordinal
        if folder is not None:
            self.controller.defaults['folder'] = folder
        self.message = ''
        self._problems.clear()
        self.changed.emit()

    @property
    def gpu_available(self) -> bool:
        from media_wrapper.domain.capabilities import GPU_ENCODERS
        report = self.controller.capabilities
        return bool(report) and any(GPU_ENCODERS.get(name) == 'hevc' for name in report.working())

    # Files

    @property
    def files(self):
        return tuple(self.controller.draft.items.values())

    @property
    def reading(self) -> bool:
        return bool({'import', 'probe', 'detect'} & self.controller.calls.keys())

    @property
    def audio_choices(self) -> int:
        return max((len(audio_tracks(item.media)) for item in self.files if item.inspected), default=0)

    def _key(self, item):
        relevant = tuple(value for name, value in sorted(self.options.items()) if name.startswith(self.goal + '_'))
        return self.goal, relevant, self.folder, self.audio_ordinal if self.goal == 'chat' else 0

    def plan(self, item) -> GoalPlan | GoalError:
        gpu = self.gpu_available and item.id not in self._cpu_only
        key = self._key(item), id(item.media), gpu
        cached = self._plans.get(item.id)
        if cached is None or cached[0] != key:
            try:
                value = plan_goal(self.goal, item.media, self.options, platform=self.platform, gpu_available=gpu,
                                  audio_ordinal=self.audio_ordinal)
            except GoalError as error:
                value = error
            cached = self._plans[item.id] = key, value
        return cached[1]

    def state(self, item) -> FileState:
        run = self._run.get(item.id)
        if run is not None and run.status not in TERMINAL:
            kind = 'waiting' if run.status == TaskStatus.PENDING else 'running'
            return FileState(kind, record=run, fraction=record_fraction(run))
        if not item.inspected:
            failed = item.inspection is not None and item.inspection.status in (InspectionStatus.FAILED, InspectionStatus.CANCELLED)
            return FileState('unreadable' if failed else 'reading', error=item.inspection.error if failed else None)
        plan = self.plan(item)
        if isinstance(plan, GoalError):
            return FileState('blocked', error=plan)
        key, record = self._finished.get(item.id, (None, None))
        if key == self._key(item):
            kind = {TaskStatus.COMPLETED: 'done', TaskStatus.CANCELLED: 'cancelled'}.get(record.status, 'failed')
            return FileState(kind, plan, record=record)
        if item.id in self._problems:
            return FileState('problem', plan, self._problems[item.id])
        return FileState('ready', plan)

    def todo(self):
        """Files the main button would process now; finished ones are not repeated."""
        return tuple(item for item in self.files if self.state(item).kind in TODO)

    def remove(self, item_id):
        self.controller.draft.remove((item_id,))
        self._forget()
        self.controller.changed.emit()

    def clear(self):
        self.controller.draft.remove(tuple(item.id for item in self.files))
        self._forget()
        self.controller.changed.emit()

    def _forget(self):
        known = self.controller.draft.items
        for store in (self._plans, self._finished, self._problems, self._run):
            for item_id in store.keys() - known.keys():
                del store[item_id]
        self._cpu_only &= known.keys()

    def missing_space(self, todo) -> tuple[int, int] | None:
        """(needed, free) when the known sizes cannot fit into the chosen folder."""
        needed = {}
        for item in todo:
            folder = self.folder or str(item.path.parent)
            needed[folder] = needed.get(folder, 0) + (self.plan(item).estimated_bytes or 0)
        for folder, size in needed.items():
            known, checked, free = self._space
            if known != folder or monotonic() - checked > 5:
                try:
                    free = shutil.disk_usage(folder).free
                except OSError:
                    continue
                self._space = folder, monotonic(), free
            if size > free:
                return size, free
        return None

    # Running

    @property
    def records(self) -> tuple[TaskRecord, ...]:
        return tuple(self._run.values())

    @property
    def running(self) -> bool:
        return self.controller.queue.running and any(record.status not in TERMINAL for record in self.records)

    def leftover(self) -> tuple[TaskRecord, ...]:
        """Jobs restored from the last session or queued in the editor, waiting for a start."""
        if self.controller.queue.running or self.starting:
            return ()
        return tuple(r for r in self.controller.queue.records if r.status == TaskStatus.PENDING)

    def fraction(self) -> float:
        weights = [(record.plan.media.duration or 1.0, record_fraction(record)) for record in self.records]
        total = sum(weight for weight, _ in weights)
        return sum(weight * done for weight, done in weights) / total if total else 0.0

    def remaining_seconds(self) -> float | None:
        fraction = self.fraction()
        elapsed = monotonic() - self._clock if self._clock else 0
        return elapsed / fraction * (1 - fraction) if fraction > 0.02 and elapsed > 4 else None

    def saved_bytes(self) -> int:
        return sum((r.plan.media.size_bytes or 0) - (r.result.size_bytes or 0) for r in self.records
                   if r.status == TaskStatus.COMPLETED and r.result)

    def start(self):
        if self.starting or self.running or not self.controller.binaries or not self.todo():
            return
        self.starting, self.message, self._attempts = True, '', 0
        self._advance()
        self.changed.emit()

    def cancel(self):
        if self.starting:
            self.starting = False
            if 'prepare' in self.controller.calls:
                self.controller.validation_cancel.set()
        else:
            self.controller.queue.cancel_many(tuple(r.id for r in self.records if r.status not in TERMINAL))
        self.changed.emit()

    def _advance(self):
        """Wait for file details and the GPU test, then prepare the whole run once."""
        self._collect()
        if not self.starting or {'capabilities', 'probe', 'import', 'detect', 'prepare'} & self.controller.calls.keys():
            return
        entries = [(item, self.plan(item)) for item in self.todo()]
        if not entries or not self.controller.binaries:
            self.starting = False
            self.changed.emit()
            return
        self._attempts += 1
        self._problems.clear()
        outputs = {apply_goal(self.controller.draft, item.id, plan, self.folder).id: item for item, plan in entries}
        self._keys = {output_id: (item.id, self._key(item)) for output_id, item in outputs.items()}
        self.controller.prepare('goal', frozenset(outputs))

    def _prepared(self, result, action):
        if action != 'goal' or not self.starting:
            return
        self.starting = False
        for entry in result.items:
            if entry.plan is None or not entry.validation.ready:
                self._problems[self._keys[entry.source.id][0]] = entry.validation.error
        records = self.controller.enqueue_prepared(result, start=True, announce=False) if result.ready else ()
        if records:
            self._run = {}
            self._clock = monotonic()
            for record in records:
                item_id, key = self._keys[record.plan.output_id]
                self._run[item_id] = record
                self._finished[item_id] = key, record
        elif result.ready:
            self.message = self.controller.queue.persistence_error or 'The files could not be added to the queue.'
        self.changed.emit()

    def _rejected(self, action, text):
        if action != 'goal' or not self.starting:
            return
        # An empty text means something changed meanwhile (a new file, the GPU test): prepare again.
        if text or self._attempts >= _ATTEMPTS:
            self.starting = False
            self.message = text or 'The files could not be prepared. Try again.'
        self.changed.emit()

    def _collect(self):
        for item_id, record in self._run.items():
            if record.status == TaskStatus.FAILED and failure_reason(record) == 'gpu':
                self._cpu_only.add(item_id)

    def output_folder(self) -> Path | None:
        return next((r.result.path.parent for r in reversed(self.records) if r.result), None)
