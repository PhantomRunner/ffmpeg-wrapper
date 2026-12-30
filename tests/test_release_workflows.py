"""Batch validation, queue exchange and user-facing release regressions."""
from dataclasses import replace
from threading import Event

import pytest
from PySide6.QtWidgets import QFileDialog
from conftest import add_job
from test_flat_workbench import flat_window, wait  # noqa: F401 - shared pytest fixture

from media_wrapper.application import batch_validation, draft_service, queue_document_service
from media_wrapper.application.operation_validation import fingerprint
from media_wrapper.application.queue_document_service import load_queue_snapshot, save_queue
from media_wrapper.application.result_report import export_results
from media_wrapper.application.retry_service import prepare_retries
from media_wrapper.domain.draft import DraftState
from media_wrapper.domain.inspection import InspectionRecord, InspectionStatus
from media_wrapper.domain.operations import EncodingProfile, MediaOperation, StreamSelection
from media_wrapper.domain.tasks import TaskRecord, TaskStatus
from media_wrapper.infrastructure.json_documents import read_document
from media_wrapper.ui.queue_page import result_values


def test_batch_discovers_build_once_and_honors_remux_options(sample, monkeypatch):
    binaries, plan = sample
    draft = DraftState()
    source, = draft.add((plan.media.path,))
    draft.inspected(InspectionRecord(source.path, InspectionStatus.COMPLETED, plan.media))
    for i in range(3):
        draft.add_output(source.id, f'Copy {i}', MediaOperation.REMUX)
    ids = tuple(draft.outputs)
    draft.patch('custom_arguments', '-threads 2', ids)
    draft.patch('template', 'shared', ids)
    draft.patch('auto_number', True, ids)
    calls = []
    monkeypatch.setattr(batch_validation, 'list_muxers', lambda *_: calls.append('muxers') or {'matroska'})
    monkeypatch.setattr(batch_validation, 'list_encoders', lambda *_: calls.append('encoders') or {'aac'})
    monkeypatch.setattr(batch_validation.MediaService, 'inspect', lambda *_: calls.append('probe') or plan.media)
    result = draft_service.prepare_draft(draft_service.snapshot_draft(draft), binaries)
    assert [i.plan.output.path.stem for i in result.ready] == ['shared', 'shared_1', 'shared_2', 'shared_3']
    assert all(i.plan.output.temporary_path is None for i in result.ready)
    assert all('-threads' in i.validation.commands[0] for i in result.ready)
    assert calls == ['probe', 'muxers']
    for output in draft.outputs.values():
        output.operation = MediaOperation.CONVERT
    result = draft_service.prepare_draft(draft_service.snapshot_draft(draft), binaries)
    assert len(result.ready) == 4
    assert calls == ['probe', 'muxers', 'probe', 'muxers', 'encoders']


def test_queue_reads_one_snapshot_and_rejects_stale_export(sample, tmp_path, monkeypatch):
    binaries, plan = sample
    other = replace(plan, output=replace(plan.output, path=tmp_path / 'other.mkv'))
    path = tmp_path / 'queue.json'
    saved = fingerprint(plan.media.path)
    save_queue(path, (plan, other), (saved, saved))
    calls = []
    monkeypatch.setattr(queue_document_service, 'read_document', lambda path: calls.append('read') or read_document(path))
    monkeypatch.setattr(batch_validation.MediaService, 'inspect', lambda *_: calls.append('probe') or plan.media)
    plans, fingerprints = load_queue_snapshot(path, binaries, ())
    assert calls == ['read', 'probe']
    assert plans == (plan, other) and fingerprints == {plan.media.path: saved}
    failed_export = tmp_path / 'bad.json'
    with pytest.raises(ValueError, match='collision'):
        save_queue(failed_export, (plan, plan), (saved, saved))
    plan.media.path.write_bytes(b'changed source')
    with pytest.raises(ValueError, match='changed'):
        save_queue(failed_export, (plan,), (saved,))
    assert not failed_export.exists()


def test_retries_keep_valid_fingerprint_for_shared_source(sample, tmp_path):
    binaries, plan = sample
    current = fingerprint(plan.media.path)
    valid = TaskRecord(plan, status=TaskStatus.FAILED, source_fingerprint=current)
    stale = replace(valid, id='stale', source_fingerprint=(0, 0))
    other = replace(plan, output=replace(plan.output, path=tmp_path / 'reserved.mkv'))
    reserved = replace(valid, id='reserved', plan=other)
    result = prepare_retries((valid, stale, reserved), binaries, (other.output.path,))
    assert result.plans == (plan,) and result.fingerprints == {plan.media.path: current}
    assert len(result.errors) == 2 and 'changed' in result.errors[0] and 'reserves' in result.errors[1]


def test_cancel_after_validation_finishes_cannot_start_jobs(flat_window, sample, monkeypatch):  # noqa: F811
    app, window = flat_window
    window.shell.set_page('workspace')
    controller = window.controller
    controller.import_sources((sample[1].media.path,))
    wait(app, lambda: not controller.busy)
    original = draft_service.prepare_draft
    ready = Event()

    def delayed(snapshot, binaries, capabilities, reserved, event):
        result = original(snapshot, binaries, capabilities, reserved, event)
        ready.set()
        assert event.wait(10)
        return result

    monkeypatch.setattr('media_wrapper.ui.draft_controller.prepare_draft', delayed)
    controller.prepare('start')
    wait(app, ready.is_set)
    window.render()
    assert window.validate.text() == 'Cancel validation'
    window.validate.click()
    wait(app, lambda: not controller.busy)
    assert controller.preparation is None and not controller.queue.records
    window.render()
    assert window.validate.text() == 'Validate' and window.start.isEnabled()


def test_removed_job_can_be_added_again_and_selected_export_is_scoped(flat_window, sample, tmp_path, monkeypatch):  # noqa: F811
    app, window = flat_window
    controller = window.controller
    controller.import_sources((sample[1].media.path,))
    wait(app, lambda: not controller.busy)
    controller.prepare('enqueue')
    wait(app, lambda: not controller.busy)
    first, = controller.queue.records
    window.shell.set_page('queue')
    window.render()
    window.queue_page.buttons['remove'].trigger()
    assert not controller.queue.records
    assert not draft_service.snapshot_draft(controller.draft).inputs[0].already_queued
    controller.prepare('enqueue')
    wait(app, lambda: not controller.busy)
    second, = controller.queue.records
    assert second.id != first.id and second.plan == first.plan
    add_job(controller.queue, sample[1], sample[0])
    window.render()
    window.queue_page.table.selectRow(0)
    path = tmp_path / 'selected.json'
    monkeypatch.setattr(QFileDialog, 'getSaveFileName', lambda *_a, **_kw: (str(path), ''))
    window.queue_page.buttons['save_selected'].trigger()
    wait(app, lambda: not controller.busy)
    assert [j['destination'] for j in read_document(path)['jobs']] == [str(first.plan.output.path)]


def test_filtered_report_excludes_pending_paths_logs_and_commands(flat_window, sample, tmp_path, monkeypatch):  # noqa: F811
    app, window = flat_window
    _, plan = sample
    plan = replace(plan, streams=(StreamSelection(0, EncodingProfile('aac', bitrate=128000)),))
    done = TaskRecord(plan, status=TaskStatus.COMPLETED, result=replace(plan.media, size_bytes=123),
                      command=('secret-command',), log='private log')
    failed = TaskRecord(plan, status=TaskStatus.FAILED)
    window.controller.queue.records.extend((done, failed, TaskRecord(plan)))
    assert '128 kb/s configured' in result_values(done)[8]
    window.shell.set_page('results')
    window.render()
    window.queue_page.filter.setCurrentText('Completed')
    path = tmp_path / 'results.json'
    monkeypatch.setattr(QFileDialog, 'getSaveFileName', lambda *_a, **_kw: (str(path), ''))
    window.queue_page.buttons['report'].trigger()
    wait(app, lambda: not window.controller.busy)
    result, = read_document(path)['results']
    assert result['verified'] and result['output_bytes'] == 123 and result['source'] == plan.media.path.name
    assert all(s not in path.read_text(encoding='utf-8') for s in ('private log', 'secret-command', tmp_path.name))
    with pytest.raises(FileExistsError):
        export_results(path, (failed,))
    assert read_document(path)['results'] == [result]
