"""Updates of the program: the background check, the bar above every page and the settings."""
from threading import Event

from PySide6.QtCore import QObject, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from media_wrapper.i18n import number, t
from media_wrapper.infrastructure.updates import (
    download_update,
    find_update,
    prepare_restart,
    remove_downloads,
)
from media_wrapper.ui.theme.tokens import SPACING
from media_wrapper.ui.widgets.controls import ActionButton
from media_wrapper.ui.widgets.setup_card import large_button
from media_wrapper.ui.widgets.switch_row import SwitchRow
from media_wrapper.ui.workers import DownloadWorker

_FIRST_CHECK = 3_000
_HOUR = 3_600_000
_DAY = 24 * _HOUR


class Updates(QObject):
    """One step at a time: check, download, wait for the user, prepare the restart."""
    changed = Signal()
    restart_ready = Signal(list)

    def __init__(self, controller, installation, folder, automatic, parent=None):
        super().__init__(parent)
        self.controller, self.installation, self.folder = controller, installation, folder
        self.automatic = automatic
        self.state = 'idle'  # checking, current, available, downloading, ready, restarting, failed
        self.update = self.file = None
        self.fraction, self.problem = 0.0, ''
        self.cancel = Event()
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self._scheduled)
        controller.update_progress.connect(self._progress)
        self._schedule(_FIRST_CHECK)

    @property
    def active(self):
        return self.state in ('checking', 'downloading', 'restarting')

    def set_automatic(self, enabled):
        self.automatic = enabled
        self._schedule(_FIRST_CHECK)

    def _schedule(self, delay):
        self.timer.stop()
        if self.automatic and self.installation:
            self.timer.start(delay)

    def _scheduled(self):
        if self.state in ('available', 'ready'):
            self._schedule(_DAY)
        else:
            self.check()

    def _show(self, state, problem=''):
        self.state, self.problem = state, problem
        self.changed.emit()

    def _run(self, state, action, done):
        self._show(state)
        self.controller.launch('update', DownloadWorker('Update', self.cancel, action), done, self._failed)

    def _failed(self, problem):
        self._show('failed', t(problem))
        self._schedule(_HOUR)

    def check(self):
        if not self.installation or self.active:
            return
        self.timer.stop()
        installation = self.installation
        self._run('checking', lambda _event, _progress: find_update(installation), self._checked)

    def _checked(self, update):
        self.update = update
        if update is None:
            remove_downloads(self.folder)
            self._show('current')
        elif update.package is None:
            self._show('available')
        else:
            self.fraction = 0.0
            self._run('downloading', lambda event, progress: download_update(update.package, self.folder, event, progress),
                      self._downloaded)
            return
        self._schedule(_DAY)

    def _progress(self, fraction):
        if self.state == 'downloading':
            self.fraction = fraction
            self.changed.emit()

    def _downloaded(self, file):
        self.file = file
        self._show('ready')

    def install(self):
        """Close the program only after everything that can fail while it runs has succeeded."""
        if self.state == 'ready' and not self.controller.queue.running:
            installation, package, file = self.installation, self.update.package, self.file
            self._run('restarting', lambda _event, _progress: prepare_restart(installation, package, file), self._prepared)

    def _prepared(self, command):
        self._show('ready')
        if not self.controller.queue.running:
            self.restart_ready.emit(command)

    def text(self):
        version = self.update.version if self.update else ''
        return {
            'checking': lambda: t('Checking for updates…'),
            'current': lambda: t('This is the latest version.'),
            'available': lambda: t('MediaWrapper {version} is available.', version=version),
            'downloading': lambda: t('Downloading version {version}… {percent}%', version=version,
                                     percent=number(int(self.fraction * 100))),
            'ready': lambda: t('MediaWrapper {version} is ready to install.', version=version),
            'restarting': lambda: t('Preparing the update…'),
            'failed': lambda: self.problem,
        }.get(self.state, str)()

    def open_page(self):
        QDesktopServices.openUrl(QUrl(self.update.page))


class UpdateBar(QFrame):
    """Appears above the page only when there is something to press."""

    def __init__(self, updates, parent=None):
        super().__init__(parent)
        self.setProperty('role', 'notice')
        self.setAccessibleName(t('Program update'))
        self.updates, self.dismissed = updates, None
        row = QHBoxLayout(self)
        row.setContentsMargins(16, 6, 8, 6)
        self.label = QLabel()
        self.label.setWordWrap(True)
        self.install = ActionButton(t('Restart and update'), primary=True)
        self.page = ActionButton(t('What is new'))
        self.later = ActionButton(t('Later'))
        row.addWidget(self.label, 1)
        for button in (self.install, self.page, self.later):
            row.addWidget(button)
        self.install.clicked.connect(updates.install)
        self.page.clicked.connect(updates.open_page)
        self.later.clicked.connect(self.dismiss)
        updates.changed.connect(self.refresh)
        updates.controller.changed.connect(self.refresh)
        self.refresh()

    def dismiss(self):
        self.dismissed = self.updates.update.version
        self.refresh()

    def refresh(self):
        updates = self.updates
        offered = updates.state in ('available', 'ready', 'restarting')
        self.setVisible(offered and updates.update.version != self.dismissed)
        if not offered:
            return
        manual, running = updates.state == 'available', updates.controller.queue.running
        self.label.setText(updates.text())
        self.install.setVisible(not manual)
        self.install.setEnabled(updates.state == 'ready' and not running)
        self.install.setToolTip(t('The update can be installed when all files are finished.') if running else '')
        self.page.setText(t('Open the download page') if manual else t('What is new'))


class UpdateSettings(QWidget):
    def __init__(self, updates, parent=None):
        super().__init__(parent)
        self.updates = updates
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(14)
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.check = large_button(t('Check now'))
        self.check.set_icon('refresh')
        self.check.clicked.connect(updates.check)
        state = QHBoxLayout()
        state.setSpacing(2 * SPACING)
        state.addWidget(self.status, 1)
        state.addWidget(self.check, 0, Qt.AlignmentFlag.AlignVCenter)
        self.automatic = SwitchRow(t('Check for updates and download them automatically'), updates.automatic,
                                   t('Once a day. Nothing is installed without your press.'),
                                   off=t('New versions are looked for only when you ask.'))
        self.automatic.toggled.connect(updates.set_automatic)
        line = QFrame()
        line.setProperty('role', 'hairline')
        layout.addLayout(state)
        layout.addWidget(line)
        layout.addWidget(self.automatic)
        self.setVisible(updates.installation is not None)
        updates.changed.connect(self.refresh)
        self.refresh()

    def refresh(self):
        updates = self.updates
        if updates.installation:
            self.status.setText(' '.join(filter(None, (
                t('Installed version: {version}.', version=updates.installation.version), updates.text()))))
        self.check.setEnabled(not updates.active and updates.state != 'ready')
