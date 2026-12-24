"""Get FFmpeg from the first screen: one button on Windows, one command on Linux."""
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QApplication, QFrame, QHBoxLayout, QLabel, QLineEdit, QVBoxLayout

from media_wrapper.i18n import file_size, number, t
from media_wrapper.ui.theme.tokens import PADDING, SPACING
from media_wrapper.ui.widgets.controls import ActionButton
from media_wrapper.ui.widgets.progress_button import ProgressButton


def large_button(text, *, quiet=False):
    button = ActionButton(text)
    button.setProperty('variant', 'quiet' if quiet else 'large')
    return button


class SetupCard(QFrame):
    download_requested = Signal()
    cancel_requested = Signal()
    folder_requested = Signal()
    check_requested = Signal()

    def __init__(self, package, command, parent=None):
        """``package`` can be downloaded here; otherwise ``command`` is shown for a terminal."""
        super().__init__(parent)
        self.setProperty('role', 'notice')
        self.package = package
        layout = QVBoxLayout(self)
        layout.setContentsMargins(PADDING + 4, PADDING, PADDING + 4, PADDING)
        layout.setSpacing(SPACING)
        self.title = QLabel(t('One more step: FFmpeg'))
        self.title.setProperty('role', 'homeTitle')
        self.body = QLabel()
        self.body.setWordWrap(True)
        layout.addWidget(self.title)
        layout.addWidget(self.body)
        self.download = self.command = None
        if package:
            self.body.setText(t('FFmpeg is the free program that does the actual conversion. '
                                'MediaWrapper can download version {version} and check that the file is genuine.',
                                version=package.version))
            self.download = ProgressButton()
            self.download.clicked.connect(self.download_requested)
            layout.addWidget(self.download)
        else:
            self.body.setText(t('FFmpeg is the free program that does the actual conversion. '
                                'Install it with your package manager, then press “Check again”.')
                              if command else t('FFmpeg is the free program that does the actual conversion. '
                                                'Install the “ffmpeg” package, then press “Check again”.'))
            if command:
                row = QHBoxLayout()
                self.command = QLineEdit(command)
                self.command.setReadOnly(True)
                self.command.setAccessibleName(t('Installation command'))
                copy = large_button(t('Copy'))
                copy.clicked.connect(lambda: QApplication.clipboard().setText(command))
                row.addWidget(self.command, 1)
                row.addWidget(copy)
                layout.addLayout(row)
        self.problem = QLabel()
        self.problem.setProperty('role', 'problem')
        self.problem.setWordWrap(True)
        self.problem.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.problem)
        actions = QHBoxLayout()
        self.check = large_button(t('Check again'))
        self.check.clicked.connect(self.check_requested)
        self.browse = large_button(t('I already have it: choose the folder…'), quiet=True)
        self.browse.clicked.connect(self.folder_requested)
        self.cancel = large_button(t('Cancel'))
        self.cancel.clicked.connect(self.cancel_requested)
        for button in (self.check, self.cancel, self.browse):
            actions.addWidget(button)
        actions.addStretch()
        layout.addLayout(actions)
        self.show_idle()

    def show_idle(self, problem=''):
        self.problem.setText(problem)
        self.problem.setVisible(bool(problem))
        self.cancel.hide()
        self.browse.show()
        self.check.setVisible(self.download is None)
        if self.download:
            self.download.show_ready(t('Download FFmpeg ({size})', size=file_size(self.package.size)))

    def show_progress(self, fraction):
        self.problem.hide()
        self.browse.hide()
        self.cancel.show()
        self.download.show_progress(t('Unpacking…') if fraction >= 1 else
                                    t('Downloading… {percent}%', percent=number(int(fraction * 100))), fraction)
