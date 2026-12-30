"""History saved by the versions before the queue database is imported once and stays readable."""
import json

import pytest
from PySide6.QtWidgets import QApplication
from test_draft_controller import wait

from media_wrapper.domain.history_document import snapshot_payload
from media_wrapper.domain.tasks import TaskRecord, TaskStatus
from media_wrapper.infrastructure.history_repository import read_history
from media_wrapper.ui.flat_main_window import MainWindow


def terminal(plan):
    record = TaskRecord(plan)
    record.transition(TaskStatus.PREPARING)
    record.transition(TaskStatus.RUNNING)
    record.log = 'bounded FFmpeg log'
    record.command = ('ffmpeg', '-n', '-i', str(plan.media.path))
    record.transition(TaskStatus.FAILED)
    return record


def write_history(path, *records):
    path.write_text(json.dumps({'kind': 'media-wrapper-history', 'version': 1,
                                'records': [snapshot_payload(record) for record in records]}), encoding='utf-8')


def test_history_needs_no_sources_and_no_active_jobs(sample, tmp_path):
    record = terminal(sample[1])
    path = tmp_path / 'history.json'
    write_history(path, record)
    record.plan.media.path.unlink()
    loaded, = read_history(path)
    assert loaded.plan == record.plan
    assert loaded.command == record.command and loaded.log == record.log
    write_history(path, TaskRecord(sample[1]))
    with pytest.raises(ValueError, match='active or pending'):
        read_history(path)


def open_window(monkeypatch, tmp_path):
    monkeypatch.setattr(MainWindow, 'detect', lambda self: None)
    window = MainWindow(legacy_history=tmp_path / 'history.json', queue_storage=(tmp_path / 'queue.sqlite3', tmp_path / 'logs'))
    wait(QApplication.instance(), lambda: not window.controller.busy)
    return window


def close_window(window):
    window.close()
    window.controller.queue.close_store()


def test_history_is_imported_once_and_a_cleared_entry_does_not_return(sample, tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    record = terminal(sample[1])
    write_history(tmp_path / 'history.json', record)
    original = (tmp_path / 'history.json').read_bytes()
    window = open_window(monkeypatch, tmp_path)
    assert [entry.id for entry in window.controller.queue.records] == [record.id]
    window.controller.queue.clear_history((record.id,))
    close_window(window)
    window = open_window(monkeypatch, tmp_path)
    assert not window.controller.queue.records
    close_window(window)
    assert (tmp_path / 'history.json').read_bytes() == original
    assert sample[1].media.path.exists()
    app.processEvents()


@pytest.mark.parametrize('content', ['{bad', '{"kind":"media-wrapper-history","version":99,"records":[]}',
                                    '{"kind":"media-wrapper-history","version":1,"version":1,"records":[]}'])
def test_unknown_or_corrupt_history_is_reported_and_never_replaced(tmp_path, monkeypatch, content):
    app = QApplication.instance() or QApplication([])
    path = tmp_path / 'history.json'
    path.write_text(content)
    with pytest.raises(ValueError):
        read_history(path)
    window = open_window(monkeypatch, tmp_path)
    assert any('History could not be loaded' in message for message in window.messages)
    assert window.controller.queue.awaits_legacy_history
    close_window(window)
    assert path.read_text() == content
    app.processEvents()
