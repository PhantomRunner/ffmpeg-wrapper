"""Native-window shell with one page in front. Pages own their contextual actions."""
from PySide6.QtCore import QByteArray, QSettings, Qt, Signal
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QSplitter,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from media_wrapper.i18n import t
from media_wrapper.ui.widgets.controls import ActionButton


class WorkspaceToolbar(QFrame):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('workspaceToolbar')
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 4, 0, 8)
        self.add_files = ActionButton('Add files')
        self.add_folder = ActionButton('Add folder')
        self.remove = ActionButton('Remove')
        for button in (self.add_files, self.add_folder, self.remove):
            row.addWidget(button)
        row.addStretch()


class AppShell(QWidget):
    page_changed = Signal(str)
    EXPERT = ('workspace', 'queue', 'results')

    def __init__(self, home, workspace, queue, settings):
        super().__init__()
        self.setObjectName('workspaceRoot')
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 10, 16, 12)
        layout.setSpacing(10)
        header = QHBoxLayout()
        title = QLabel('MediaWrapper')
        title.setObjectName('brandTitle')
        header.addWidget(title)
        header.addSpacing(24)
        self.navigation = QButtonGroup(self)
        self.buttons = {}
        self.widgets = {'home': home, 'workspace': workspace, 'queue': queue, 'results': queue, 'settings': settings}
        for route in self.widgets:
            if route == 'settings':
                header.addStretch()
                self.expert = QCheckBox(t('Expert mode'))
                self.expert.setToolTip(t('Show the detailed editor, the queue and the list of results'))
                self.expert.setChecked(True)
                self.expert.toggled.connect(self.set_expert)
                header.addWidget(self.expert)
                header.addSpacing(12)
            button = ActionButton(t(route.title()))
            button.setCheckable(True)
            button.setAccessibleName(t('Open {page}', page=t(route.title())))
            self.navigation.addButton(button)
            self.buttons[route] = button
            header.addWidget(button)
            button.clicked.connect(lambda _checked=False, route=route: self.set_page(route))
        layout.addLayout(header)
        self.stack = QStackedWidget()
        for page in (home, workspace, queue, settings):
            self.stack.addWidget(page)
        layout.addWidget(self.stack, 1)
        self.set_page('home')

    def set_page(self, route):
        self.page = route
        if route in self.EXPERT:
            self.expert.setChecked(True)
        self.stack.setCurrentWidget(self.widgets[route])
        self.buttons[route].setChecked(True)
        self.page_changed.emit(route)

    def set_expert(self, enabled):
        self.expert.setChecked(enabled)
        for route in self.EXPERT:
            self.buttons[route].setVisible(enabled)
        if not enabled and self.page in self.EXPERT:
            self.set_page('home')


class WorkspaceLayout:
    """Only splitter geometry lives in QSettings; routes stay with preferences."""
    VERSION = '5'

    def __init__(self, splitter: QSplitter, settings: QSettings | None):
        self.splitter, self.settings = splitter, settings
        splitter.setChildrenCollapsible(False)
        splitter.setOrientation(Qt.Orientation.Horizontal)
        splitter.setHandleWidth(8)

    def restore(self):
        self.splitter.setSizes([570, 430])
        if self.settings and str(self.settings.value('flat/version', '')) == self.VERSION:
            saved = self.settings.value('flat/splitter')
            if isinstance(saved, QByteArray) and (not self.splitter.restoreState(saved)
                                                  or any(n <= 0 for n in self.splitter.sizes())):
                self.splitter.setSizes([570, 430])

    def save(self):
        if self.settings:
            self.settings.setValue('flat/version', self.VERSION)
            self.settings.setValue('flat/splitter', self.splitter.saveState())
            self.settings.sync()
