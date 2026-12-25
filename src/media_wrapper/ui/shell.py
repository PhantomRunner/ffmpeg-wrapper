"""Native-window, three-page shell. Pages own their contextual actions."""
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

from media_wrapper.domain.operations import MediaOperation
from media_wrapper.i18n import t
from media_wrapper.ui.widgets.controls import ActionButton


class WorkspaceToolbar(QFrame):
    operation_changed = Signal(object)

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
        self.operations = QButtonGroup(self)
        self.operation_buttons = {}
        for operation in (MediaOperation.REMUX, MediaOperation.COMPRESS, MediaOperation.CONVERT):
            button = ActionButton(operation.value.title())
            button.setCheckable(True)
            self.operations.addButton(button)
            self.operation_buttons[operation] = button
            button.clicked.connect(lambda _checked=False, operation=operation:
                                   self.operation_changed.emit(operation))
            row.addWidget(button)
        self.operation_buttons[MediaOperation.REMUX].setChecked(True)

    def set_operation(self, operation):
        self.operation_buttons[operation].setChecked(True)


class AppShell(QWidget):
    page_changed = Signal(str)
    ROUTES = ('workspace', 'queue', 'settings')
    EXPERT = ('workspace', 'queue', 'results')

    def __init__(self, workspace, queue, settings, parent=None, *, results=False, home=None):
        super().__init__(parent)
        self.setObjectName('workspaceRoot')
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 10, 16, 12)
        layout.setSpacing(10)
        header = QHBoxLayout()
        title = QLabel('MediaWrapper' if results else 'FFmpeg Wrapper')
        title.setObjectName('brandTitle')
        header.addWidget(title)
        header.addSpacing(24)
        self.navigation = QButtonGroup(self)
        self.buttons = {}
        self.routes = ('workspace', 'queue', 'results', 'settings') if results else self.ROUTES
        self.start = 'workspace'
        if home is not None:
            self.start, self.routes = 'home', ('home', *self.routes)
        self._page = 'workspace'
        for route in self.routes:
            if route == 'settings':
                header.addStretch()
                self.expert = QCheckBox(t('Expert mode'))
                self.expert.setToolTip(t('Show the detailed editor, the queue and the list of results'))
                self.expert.setVisible(home is not None)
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
        self.widgets = {'home': home, 'workspace': workspace, 'queue': queue, 'results': queue, 'settings': settings}
        for page in (home, workspace, queue, settings):
            if page is not None:
                self.stack.addWidget(page)
        layout.addWidget(self.stack, 1)
        self.set_page(self.start)

    @property
    def page(self):
        return self._page

    def set_page(self, route):
        if route not in self.routes:
            route = self.start
        self._page = route
        if route in self.EXPERT:
            self.expert.setChecked(True)
        self.stack.setCurrentWidget(self.widgets[route])
        self.buttons[route].setChecked(True)
        self.page_changed.emit(route)

    def set_expert(self, enabled):
        self.expert.setChecked(enabled)
        for route in self.EXPERT:
            if route in self.buttons:
                self.buttons[route].setVisible(enabled)
        if not enabled and self._page in self.EXPERT:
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

    @staticmethod
    def legacy_route(page: int):
        return ('queue' if page == 4 else 'settings' if page == 5 else 'workspace',
                {2: MediaOperation.CONVERT, 3: MediaOperation.COMPRESS}.get(page, MediaOperation.REMUX))
