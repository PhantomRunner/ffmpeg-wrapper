"""System integration for a running queue: stay awake, then tell the user it is done."""
from PySide6.QtCore import QObject, QTimer
from PySide6.QtWidgets import QApplication, QSystemTrayIcon

from media_wrapper.domain.tasks import TaskStatus
from media_wrapper.i18n import t, tn
from media_wrapper.infrastructure.power import SleepInhibitor


class RunMonitor(QObject):
    def __init__(self, window, queue, inhibitor=None):
        super().__init__(window)
        self.window, self.queue = window, queue
        self.inhibitor = inhibitor or SleepInhibitor()
        self.running = False
        self.tray = None
        queue.changed.connect(self.refresh)

    def refresh(self):
        if self.queue.running == self.running:
            return
        self.running = self.queue.running
        if self.running:
            self.inhibitor.acquire()
            return
        self.inhibitor.release()
        records = [record for record in self.queue.records if record.id in self.queue.batch_ids]
        completed = sum(record.status == TaskStatus.COMPLETED for record in records)
        failed = sum(record.status == TaskStatus.FAILED for record in records)
        if completed or failed:
            self.announce(completed, failed)

    def announce(self, completed, failed):
        # Someone looking at the window already sees the result.
        if self.window.isActiveWindow() or not self.window.isVisible():
            return
        QApplication.alert(self.window)
        if not QSystemTrayIcon.isSystemTrayAvailable() or not QSystemTrayIcon.supportsMessages():
            return
        if self.tray is None:
            self.tray = QSystemTrayIcon(QApplication.windowIcon(), self)
            self.tray.setToolTip('MediaWrapper')
            self.tray.messageClicked.connect(self.show_window)
            self.tray.activated.connect(self.show_window)
        self.tray.show()
        text = tn('{n} file is ready.', '{n} files are ready.', completed)
        if failed:
            text += ' ' + t('Failed: {count}.', count=failed)
        self.tray.showMessage('MediaWrapper', text, QSystemTrayIcon.MessageIcon.Warning if failed
                              else QSystemTrayIcon.MessageIcon.Information)
        QTimer.singleShot(15_000, self.tray.hide)

    def show_window(self, *_):
        if self.window.isMinimized():
            self.window.showNormal()
        self.window.raise_()
        self.window.activateWindow()

    def stop(self):
        self.inhibitor.release()
        if self.tray is not None:
            self.tray.hide()
