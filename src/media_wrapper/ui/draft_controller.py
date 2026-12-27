"""GUI-thread draft coordinator; services and queue execution have separate lifetimes."""
from dataclasses import replace
from threading import Event
from types import SimpleNamespace

from PySide6.QtCore import (
    QFileSystemWatcher,
    QObject,
    Qt,
    QThread,
    Signal,
    Slot,
)

from media_wrapper.application.import_service import discover_sources
from media_wrapper.application.task_queue import TaskQueue
from media_wrapper.domain.draft import DraftState
from media_wrapper.domain.inspection import InspectionRecord, InspectionStatus
from media_wrapper.i18n import t
from media_wrapper.ui.workers import (
    DetectionWorker,
    DraftInspectionWorker,
    ServiceWorker,
)


class BackgroundCall(QObject):
    done = Signal(str, bool, object)
    progress = Signal(int, object)
    delivery_ready = Signal()

    def __init__(self, role, worker, parent=None, generation=0):
        super().__init__(parent)
        self.role, self.worker = role, worker
        self.generation = generation
        self.owner_thread = QThread.currentThread()
        self.thread = QThread(self)
        self.reply = None
        self.delivery_ready.connect(self._deliver, Qt.ConnectionType.QueuedConnection)
        worker.moveToThread(self.thread)
        self.thread.started.connect(worker.run)
        # Python QObject destruction in a worker can invert the Qt connection
        # mutex/GIL order against GUI accessibility work on PySide6 6.7.
        worker.finished.connect(self._return_worker, Qt.ConnectionType.DirectConnection)
        worker.failed.connect(self._return_worker, Qt.ConnectionType.DirectConnection)
        worker.finished.connect(self._success, Qt.ConnectionType.QueuedConnection)
        worker.failed.connect(self._failure, Qt.ConnectionType.QueuedConnection)
        worker.finished.connect(self.thread.quit, Qt.ConnectionType.QueuedConnection)
        worker.failed.connect(self.thread.quit, Qt.ConnectionType.QueuedConnection)
        self.thread.finished.connect(self._cleaned, Qt.ConnectionType.QueuedConnection)
        if hasattr(worker, 'progress'):
            worker.progress.connect(self._progress, Qt.ConnectionType.QueuedConnection)

    @Slot(object)
    def _progress(self, value):
        self.progress.emit(self.generation, value)

    @Slot()
    def _return_worker(self):
        # Called in the worker's owning thread, the only thread allowed to push
        # its affinity back. Keep it alive until run() and the thread have ended.
        self.worker.moveToThread(self.owner_thread)

    @Slot(object)
    def _success(self, result):
        self.reply = True, result

    @Slot(str)
    def _failure(self, error):
        self.reply = False, error

    @Slot()
    def _cleaned(self):
        self.worker.deleteLater()
        # Leave finished-signal dispatch before callbacks can start another call.
        # Retain both wrappers until deferred deletion, including on Qt 6.7.
        self.delivery_ready.emit()

    @Slot()
    def _deliver(self):
        self.done.emit(self.role, *self.reply)
        # The finished QThread is our child and is deleted with this call.
        self.deleteLater()


class DraftController(QObject):
    changed = Signal()
    notice = Signal(str)
    prepared = Signal(object, str)
    rejected = Signal(str, str)
    install_progress = Signal(float)
    update_progress = Signal(float)
    binaries_ready = Signal(object)

    def __init__(self, parent=None, *, multiple_outputs=False):
        super().__init__(parent)
        self.draft = DraftState(multiple_outputs=multiple_outputs)
        self.queue = TaskQueue(self)
        self.queue.changed.connect(self._queue_changed)
        self.binaries = None
        self.capabilities = None
        self.default_preset = None
        self.status = 'Detect FFmpeg in Settings to inspect and process files.'
        self.calls = {}
        self.callbacks = {}
        self.import_cancel = Event()
        self.probe_cancel = Event()
        self.pending_probe = []
        self.pending_import = []
        self.generation = 0
        self.defaults = {}
        self.preparation = None
        self.prepared_reserved = ()
        self.validation_cancel = Event()
        self.watcher = QFileSystemWatcher(self)
        self.watcher.fileChanged.connect(self.invalidate)
        self.watcher.directoryChanged.connect(self.invalidate)

    @property
    def busy(self):
        return bool(self.calls)

    @property
    def state(self):
        return SimpleNamespace(busy=self.busy or self.queue.running, binaries=self.binaries, status=self.status)

    def launch(self, role, worker, callback, on_error=None):
        if role in self.calls:
            self.notice.emit(t('This is already in progress. Wait for it to finish.'))
            return False
        call = BackgroundCall(role, worker, self, self.generation)
        self.calls[role], self.callbacks[role] = call, (callback, on_error)
        call.done.connect(self._completed, Qt.ConnectionType.QueuedConnection)
        progress = {'install': self._installing, 'update': self._updating}.get(role, self._progress)
        call.progress.connect(progress, Qt.ConnectionType.QueuedConnection)
        call.thread.start()
        self.changed.emit()
        return True

    def service(self, role, action, callback, on_error=None):
        return self.launch(role, ServiceWorker(action, role.title()), callback, on_error)

    @Slot(str, bool, object)
    def _completed(self, role, success, value):
        self.calls.pop(role, None)
        callback, on_error = self.callbacks.pop(role)
        if success:
            callback(value)
        else:
            if role in ('detect', 'capabilities'):
                self.status = str(value)
            if value and role != 'update':  # Shown beside the other details of the update.
                self.notice.emit(str(value))
            if on_error:
                on_error(str(value))
        if role == 'import' and self.pending_import:
            paths, recursive = self.pending_import.pop(0)
            self.import_sources(paths, recursive=recursive)
        self.changed.emit()

    def detect(self, mode='external', directory=None):
        if 'detect' in self.calls:
            return
        self.generation += 1
        self.probe_cancel.set()
        self.binaries = self.capabilities = None
        self.queue.bind_recovered_binaries(None)
        self.draft.revision += 1
        self.status = 'Detecting FFmpeg and FFprobe…'
        generation = self.generation
        self.launch('detect', DetectionWorker(mode, directory), lambda binaries: self._detected(binaries, generation))

    def _detected(self, binaries, generation):
        if generation != self.generation:
            return
        self.binaries = binaries
        self.queue.bind_recovered_binaries(binaries)
        self.status = f'FFmpeg: {binaries.ffmpeg}\nFFprobe: {binaries.ffprobe}\n{binaries.version}'
        self.pending_probe.extend(item.path for item in self.draft.items.values() if not item.inspected)
        self._start_probe()
        self.binaries_ready.emit(binaries)

    def import_sources(self, paths, recursive=True):
        paths = tuple(paths)
        if 'import' in self.calls:
            self.pending_import.append((paths, recursive))
            self.notice.emit('Additional import paths are queued; current discovery continues.')
            return
        self.import_cancel = Event()
        event = self.import_cancel
        self.service('import', lambda: discover_sources(paths, event, recursive=recursive), self._discovered)

    def _discovered(self, result):
        self.draft.add(result.paths)
        if not self.import_cancel.is_set():
            for path in result.paths:
                item = self.draft.items[self.draft._paths[path]]
                in_flight = bool(item.inspection and item.inspection.status in (InspectionStatus.PENDING, InspectionStatus.RUNNING)
                                 and 'probe' in self.calls)
                if not item.inspected and not in_flight:
                    self.pending_probe.append(path)
        if result.errors:
            self.notice.emit('\n'.join(result.errors))
        elif result.skipped:
            self.notice.emit(t('Media files added: {count}. Other files in the folder were skipped: {skipped}.',
                               count=len(result.paths), skipped=result.skipped))
        if not self.import_cancel.is_set():
            self._start_probe()

    def _start_probe(self):
        if 'probe' in self.calls or not self.pending_probe or not self.binaries:
            return
        paths = tuple(dict.fromkeys(self.pending_probe))
        self.pending_probe.clear()
        paths = tuple(p for p in paths if p in self.draft._paths)
        if not paths:
            return
        self.probe_cancel = Event()
        worker = DraftInspectionWorker(self.binaries, paths, self.probe_cancel)
        generation = self.generation
        for path in paths:
            self.draft.inspected(InspectionRecord(path, InspectionStatus.PENDING))
        self.launch('probe', worker, lambda results: self._probe_finished(generation, results))

    def _probe_finished(self, generation, results):
        if generation == self.generation:
            for record, fingerprint in results:
                self._accept_inspection(record, fingerprint)
        self._start_probe()

    @Slot(int, object)
    def _progress(self, generation, value):
        if generation == self.generation:
            record, fingerprint = value
            self._accept_inspection(record, fingerprint)
            self.changed.emit()

    @Slot(int, object)
    def _installing(self, _generation, fraction):
        self.install_progress.emit(fraction)

    @Slot(int, object)
    def _updating(self, _generation, fraction):
        self.update_progress.emit(fraction)

    def _accept_inspection(self, record, fingerprint=None):
        item_id = self.draft._paths.get(record.path)
        fresh = item_id is not None and not self.draft.items[item_id].options
        self.draft.inspected(record)
        if fingerprint and item_id in self.draft.items:
            self.draft.items[item_id].fingerprint = fingerprint
        if fresh and item_id in self.draft.items and self.draft.items[item_id].inspected:
            for output in self.draft.outputs_for(item_id):
                for operation, options in output.options.items():
                    template = self.defaults.get('template', options.template) if output.number == 1 else options.template
                    output.options[operation] = replace(
                        options, request=replace(options.request,
                                                 container=self.defaults.get('container', options.request.container)),
                        folder=self.defaults.get('folder', ''), template=template,
                        auto_number=self.defaults.get('auto_number', False),
                    )
                output.defaults.update(output.options)
            if self.draft.multiple_outputs and self.default_preset:
                from media_wrapper.domain.named_presets import apply_named_preset
                primary = self.draft.outputs_for(item_id)[0]
                try:
                    apply_named_preset(self.draft, self.default_preset, (primary.id,))
                except ValueError as error:
                    self.notice.emit(str(error))

    def cancel_import(self):
        self.import_cancel.set()
        self.probe_cancel.set()
        self.pending_probe.clear()
        self.pending_import.clear()

    def patch(self, name, value, ids=None):
        self.draft.patch(name, value, ids)
        self.changed.emit()

    def include(self, item_id, included):
        if item_id in self.draft.items:
            self.draft.include(item_id, included)
            self.changed.emit()
        elif item_id in self.draft.outputs:
            self.draft.include_output(item_id, included)
            self.changed.emit()

    def reserved(self):
        from media_wrapper.domain.tasks import TaskStatus
        return tuple(r.plan.output.path for r in self.queue.records
                     if r.status in (TaskStatus.PENDING, TaskStatus.PREPARING, TaskStatus.RUNNING))

    def remove_pending(self, selected):
        from media_wrapper.domain.tasks import TERMINAL

        removed = set(self.queue.remove_pending(tuple(record.id for record in selected)))
        if not removed:
            return
        # A removed job should leave its original draft editable and ready to enqueue again.
        remaining = {(r.plan.output_id, r.plan.operation) for r in self.queue.records if r.status not in TERMINAL}
        for record in selected:
            if record.id in removed and (record.plan.output_id, record.plan.operation) not in remaining:
                output = self.draft.outputs.get(record.plan.output_id) or self.draft.items.get(record.plan.output_id)
                if output is not None:
                    output.queued.pop(record.plan.operation, None)
        self.invalidate()

    def invalidate(self, *_):
        self.draft.revision += 1
        self._clear_validation()
        self.changed.emit()

    def _clear_validation(self):
        self.preparation = None
        paths = self.watcher.files() + self.watcher.directories()
        if paths:
            self.watcher.removePaths(paths)

    def validate_or_cancel(self):
        if 'prepare' in self.calls:
            self.validation_cancel.set()
            self.changed.emit()
        else:
            self.prepare('validate')

    def prepare(self, action='validate', output_ids=None):
        from media_wrapper.application.draft_service import (
            prepare_draft,
            snapshot_draft,
        )
        if 'prepare' in self.calls:
            self.notice.emit('Validation is already running.')
            return
        if not self.binaries:
            self.notice.emit('Detect FFmpeg and FFprobe in Settings first.')
            return
        snapshot = snapshot_draft(self.draft, output_ids)
        if not snapshot.inputs:
            self.notice.emit('Include at least one output.')
            return
        self._clear_validation()
        generation, binaries, capabilities = self.generation, self.binaries, self.capabilities
        self.validation_cancel = Event()
        event, reserved = self.validation_cancel, self.reserved()
        self.service('prepare', lambda: prepare_draft(snapshot, binaries, capabilities, reserved, event),
                     lambda result: self._prepared(result, action, generation, binaries, capabilities, reserved),
                     lambda error: self.rejected.emit(action, error))

    def _prepared(self, result, action, generation, binaries, capabilities, reserved):
        if self.validation_cancel.is_set():
            self.notice.emit('Validation cancelled.')
            self.rejected.emit(action, 'Validation cancelled.')
            return
        if (result.snapshot.revision != self.draft.revision or generation != self.generation
                or binaries != self.binaries or capabilities is not self.capabilities
                or not set(self.reserved()) <= set(reserved)):
            self.notice.emit('The draft changed during validation. Validate the current settings again.')
            self.rejected.emit(action, '')
            return
        self.preparation = result
        self.prepared_reserved = reserved
        paths = {str(i.source.path) for i in result.items if i.source.path.exists()}
        paths.update(str(i.validation.destination.parent) for i in result.items if i.validation.destination)
        if paths:
            self.watcher.addPaths(sorted(paths))
        self.prepared.emit(result, action)

    def enqueue_prepared(self, result, start=False, *, announce=True):
        if result is not self.preparation or result.snapshot.revision != self.draft.revision:
            self.notice.emit('Validation is stale. Validate again before adding jobs.')
            return ()
        if not set(self.reserved()) <= set(self.prepared_reserved):
            self.notice.emit('The queue now reserves an output path. Validate again.')
            self.invalidate()
            return ()
        self._clear_validation()
        ready = result.ready
        records = self.queue.add_many(tuple(i.plan for i in ready), self.binaries,
                                      fingerprints={i.plan.media.path: i.fingerprint for i in ready})
        if not records and self.queue.persistence_error:
            self.notice.emit(t('Unable to save the queue: {error}', error=self.queue.persistence_error))
            self.changed.emit()
            return ()
        for item, record in zip(ready, records, strict=False):
            target = self.draft.outputs.get(item.source.id) or self.draft.items.get(item.source.id)
            if target is not None and record.plan.output.path == item.plan.output.path:
                target.queued[item.plan.operation] = item.source.options
        self.draft.revision += 1
        if start and records:
            self.queue.start()
        skipped = len(result.items) - len(records)
        if announce:
            self.notice.emit(t('Jobs added: {count}. Blocked outputs left in Workspace: {skipped}.', count=len(records), skipped=skipped))
        self.changed.emit()
        return records

    @Slot()
    def _queue_changed(self):
        if self.preparation and not set(self.reserved()) <= set(self.prepared_reserved):
            self.invalidate()
        else:
            self.changed.emit()
