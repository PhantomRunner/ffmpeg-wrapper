"""Native-window shell with one page in front. Pages own their contextual actions."""
from PySide6.QtCore import QByteArray, QSettings, Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from media_wrapper.i18n import t
from media_wrapper.ui.widgets.chapters import ChapterStrip, PageStack, holds_focus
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
        self.brand = QLabel('MediaWrapper')
        self.brand.setObjectName('brandTitle')
        self.brand.setContentsMargins(0, 0, 18, 0)
        header.addWidget(self.brand)
        self.chapters = ChapterStrip(t('Chapters'))
        self.buttons = {}
        self.widgets = {'home': home, 'workspace': workspace, 'queue': queue, 'results': queue, 'settings': settings}
        for route in self.widgets:
            button = self.chapters.add(t(route.title()))
            button.setAccessibleName(t('Open {page}', page=t(route.title())))
            self.buttons[route] = button
            button.clicked.connect(lambda _checked=False, route=route: self.set_page(route))
        header.addWidget(self.chapters)
        header.addStretch()
        self.expert = QCheckBox(t('Expert mode'))
        self.expert.setToolTip(t('Show the detailed editor, the queue and the list of results'))
        self.expert.setChecked(True)
        self.expert.toggled.connect(self.set_expert)
        header.addWidget(self.expert)
        layout.addLayout(header)
        self.stack = PageStack()
        for page in (home, workspace, queue, settings):
            self.stack.addWidget(page)
        layout.addWidget(self.stack, 1)
        self.page = 'home'
        self.set_page('home')

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit()

    def _fit(self):
        """The chapters need the room first; the title of the window also has the name."""
        needed = sum(widget.sizeHint().width() for widget in (self.brand, self.chapters, self.expert))
        self.brand.setVisible(needed + 12 <= self.contentsRect().width() - 32)

    def set_page(self, route):
        order = list(self.widgets)
        way = order.index(route) - order.index(self.page)
        self.page = route
        if route in self.EXPERT:
            self.expert.setChecked(True)
        leaving = self.stack.currentWidget()
        moved = leaving is not self.widgets[route] and holds_focus(leaving)
        self.buttons[route].setChecked(True)
        self.stack.setCurrentWidget(self.widgets[route])
        if moved:  # Otherwise Qt gives the focus to any control of the new page.
            self.buttons[route].setFocus(Qt.FocusReason.OtherFocusReason)
        self.page_changed.emit(route)
        if way:
            self.stack.arrive(1 if way > 0 else -1)

    def show_waiting(self, count):
        """The number of unfinished jobs, visible from every chapter."""
        self.buttons['queue'].setText(t('Queue') + (f' · {count}' if count else ''))
        self._fit()

    def set_expert(self, enabled):
        self.expert.setChecked(enabled)
        for route in self.EXPERT:
            self.buttons[route].setVisible(enabled)
        self._fit()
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
