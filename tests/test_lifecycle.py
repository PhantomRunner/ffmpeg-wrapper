"""Closing during work, staying awake, notifications and handing files to the open window."""
from pathlib import Path
from threading import Event
from time import monotonic
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QApplication, QMessageBox, QWidget

from media_wrapper.application.import_service import discover_sources
from media_wrapper.domain.tasks import TaskStatus
from media_wrapper.infrastructure.single_instance import (
    InstanceServer,
    file_arguments,
    send_to_running,
    server_name,
)
from media_wrapper.ui.flat_main_window import MainWindow
from media_wrapper.ui.run_monitor import RunMonitor


def wait(app, condition, timeout=10):
    deadline = monotonic() + timeout
    while not condition():
        assert monotonic() < deadline, 'Timed out'
        app.processEvents()


class FakeQueue(QObject):
    changed = Signal()

    def __init__(self):
        super().__init__()
        self.running, self.records, self.batch_ids = False, [], set()


class FakeInhibitor:
    def __init__(self):
        self.calls = []

    def acquire(self):
        self.calls.append('acquire')

    def release(self):
        self.calls.append('release')


def test_computer_stays_awake_only_while_the_queue_runs(monkeypatch):
    QApplication.instance() or QApplication([])
    window, queue, inhibitor = QWidget(), FakeQueue(), FakeInhibitor()
    monitor = RunMonitor(window, queue, inhibitor)
    announced = []
    monkeypatch.setattr(monitor, 'announce', lambda *counts: announced.append(counts))
    queue.running = True
    queue.changed.emit()
    queue.changed.emit()
    assert inhibitor.calls == ['acquire']
    queue.records = [SimpleNamespace(id=1, status=TaskStatus.COMPLETED), SimpleNamespace(id=2, status=TaskStatus.FAILED),
                     SimpleNamespace(id=3, status=TaskStatus.COMPLETED)]
    queue.batch_ids = {1, 2}
    queue.running = False
    queue.changed.emit()
    assert inhibitor.calls == ['acquire', 'release'] and announced == [(1, 1)]


@pytest.mark.parametrize('stop', [False, True])
def test_closing_while_processing_asks_and_then_exits_cleanly(video_sample, monkeypatch, stop):
    app = QApplication.instance() or QApplication([])
    binaries, plan = video_sample
    window = MainWindow()
    window.show()
    wait(app, lambda: not window.controller.busy)
    queue = window.controller.queue
    active = SimpleNamespace(cancelled=False)

    def cancel():
        active.cancelled = True
        queue.running, queue.active = False, None
        queue.changed.emit()

    active.cancel = cancel
    queue.running, queue.active = True, active
    window.close()
    assert window.isVisible() and window._exit_question is not None
    window.close()  # A second request must not stack another question.
    box = window._exit_question
    roles = {box.buttonRole(button): button for button in box.buttons()}
    assert box.defaultButton() is roles[QMessageBox.ButtonRole.RejectRole]
    roles[QMessageBox.ButtonRole.DestructiveRole if stop else QMessageBox.ButtonRole.RejectRole].click()
    app.processEvents()
    assert active.cancelled is stop
    if stop:
        wait(app, lambda: not window.isVisible())
    else:
        assert window.isVisible() and window._exit_question is None
        queue.running, queue.active = False, None
        window.close()


def test_window_name_needs_no_account_name(tmp_path, monkeypatch):
    # In a container the user can have neither these variables nor a record in the user database.
    for variable in ('LOGNAME', 'USER', 'LNAME', 'USERNAME'):
        monkeypatch.delenv(variable, raising=False)
    assert server_name(tmp_path) == server_name(tmp_path)


@pytest.mark.parametrize('answered_early', [False, True])
def test_later_launch_hands_its_files_to_the_open_window(tmp_path, answered_early):
    import json
    import subprocess
    import sys
    app = QApplication.instance() or QApplication([])
    name = server_name(tmp_path)
    assert name != server_name(tmp_path / 'other profile')
    assert not send_to_running(name, ())
    server = InstanceServer(name)
    received = []
    server.opened.connect(received.append)
    paths = file_arguments(['--flag', str(tmp_path / 'клип 1.mkv')])
    # On a busy computer the answer is already there before the launch starts to wait for it.
    script = '''if True:
        import json, sys
        from PySide6.QtCore import QCoreApplication
        from media_wrapper.infrastructure import single_instance
        class Early(single_instance.QLocalSocket):
            def write(self, data):
                super().write(data)
                assert self.waitForReadyRead(5000)
        if sys.argv[3] == 'True':
            single_instance.QLocalSocket = Early
        app = QCoreApplication([])
        sys.exit(0 if single_instance.send_to_running(sys.argv[1], tuple(json.loads(sys.argv[2])), 5000) else 3)
    '''
    launch = subprocess.Popen([sys.executable, '-c', script, name, json.dumps(paths), str(answered_early)])
    try:
        wait(app, lambda: launch.poll() is not None, 20)
    finally:
        launch.kill()
        server.close()
    assert launch.returncode == 0 and received == [(str(tmp_path / 'клип 1.mkv'),)]


def test_adding_a_folder_skips_files_that_are_not_media(tmp_path):
    for name in ('clip.MKV', 'thumbs.db', 'notes.txt', 'voice.flac', 'mkv'):
        (tmp_path / name).touch()
    result = discover_sources((tmp_path,), Event())
    assert {path.name for path in result.paths} >= {'clip.MKV', 'voice.flac'} and result.skipped >= 2
    chosen = discover_sources((Path(tmp_path / 'notes.txt'),), Event())
    assert chosen.paths == (tmp_path / 'notes.txt',) and not chosen.skipped
