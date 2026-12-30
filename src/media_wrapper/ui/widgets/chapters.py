"""The chapters of the window and the levels of a panel: a row of names with one moving marker.

Patterns, both from open-ui:
Detail, "Tab Switch Morph" (1471171147). The names stay, and the marker leaves in the first frame.
What both states share keeps its place, and the rest fades in where it will stay.
YouTube, "Channel Tabs" (1219920130). The line under the name takes the width of the new name. The
page arrives from the side of its tab and stops without a bounce.
"""
from PySide6.QtCore import QEvent, QRectF, Qt
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QApplication, QButtonGroup, QFrame, QHBoxLayout, QStackedWidget, QTabBar

from media_wrapper.ui.theme import theme_colors
from media_wrapper.ui.theme.tokens import RADIUS
from media_wrapper.ui.widgets.controls import ActionButton
from media_wrapper.ui.widgets.motion import Transition
from media_wrapper.ui.widgets.reveal import Veil

# The recordings move a whole phone screen. A short way says the same on a wide window.
_TRAVEL = 24


class Marker:
    """A rectangle on its way to ``target()``. The target is read again for each frame, so a new layout is followed."""

    def __init__(self, owner, target):
        self.target = target
        self.start = self.shown = QRectF()
        self.way = Transition(owner, owner.update, 1.0)

    def rect(self):
        end, done = QRectF(self.target()), self.way.value
        if self.start.isEmpty() or done >= 1:
            self.shown = end
        else:
            self.shown = QRectF(self.start.topLeft() + (end.topLeft() - self.start.topLeft()) * done,
                                self.start.size() + (end.size() - self.start.size()) * done)
        return self.shown

    def leave(self, *, animate):
        """Call this after the selection changed. A change on the way starts from what is on the screen."""
        self.start = self.shown
        self.way.go(0.0, animate=False)
        self.way.go(1.0, animate=animate)


class ChapterStrip(QFrame):
    """Exclusive buttons over one shared pill. Arrow keys move the choice; Tab leaves the strip."""

    def __init__(self, title, parent=None):
        super().__init__(parent)
        self.setAccessibleName(title)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        self.group = QButtonGroup(self)
        self.marker = Marker(self, lambda: self.group.checkedButton().geometry() if self.group.checkedButton() else QRectF())
        self.group.buttonToggled.connect(
            lambda _button, checked: self.marker.leave(animate=self.isVisible()) if checked else None)

    def add(self, text):
        button = ActionButton(text)
        button.setProperty('variant', 'chapter')
        button.setCheckable(True)
        self.group.addButton(button)
        self.layout().addWidget(button)
        return button

    def paintEvent(self, _event):
        colors = theme_colors(self.window().property('themeResolved'))
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        for rect, color, radius in ((QRectF(self.rect()), 'control', RADIUS + 5),
                                    (self.marker.rect().adjusted(3, 3, -3, -3), 'selection', RADIUS + 2)):
            painter.setBrush(QColor(colors[color]))
            painter.drawRoundedRect(rect, radius, radius)


class LevelTabs(QTabBar):
    """Tabs inside a page, with the line under the open one."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setExpanding(False)
        self.setDrawBase(False)
        self.marker = Marker(self, lambda: self.tabRect(self.currentIndex()))
        self.currentChanged.connect(lambda _index: self.marker.leave(animate=self.isVisible()))

    def mouseDoubleClickEvent(self, event):
        # Two quick taps on different tabs arrive as a double click, which Qt does not take as a choice.
        self.setCurrentIndex(self.tabAt(event.position().toPoint()))

    def paintEvent(self, event):
        super().paintEvent(event)
        rect, painter = self.marker.rect(), QPainter(self)
        accent = QColor(theme_colors(self.window().property('themeResolved'))['accent'])
        painter.fillRect(QRectF(rect.left(), rect.bottom() - 2, rect.width(), 2), accent)
        if self.hasFocus():
            painter.setPen(accent)
            painter.drawRoundedRect(rect.adjusted(1.5, 5.5, -1.5, -6.5), RADIUS, RADIUS)


class PageStack(QStackedWidget):
    """Pages in the order of their chapters. A page takes input from its first frame."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.direction = 1
        self.veil = Veil(self)
        self.arrival = Transition(self, self._place, 1.0)

    def arrive(self, direction):
        """Bring in the current page from the right (1) or from the left (-1)."""
        self.direction = direction
        self.arrival.go(0.0, animate=False)
        self.arrival.go(1.0, animate=self.isVisible())

    def _place(self):
        away = 1 - self.arrival.value
        self.currentWidget().move(round(away * _TRAVEL * self.direction), 0)
        self.veil.cover(self.rect(), away)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.arrival.go(1.0, animate=False)

    def event(self, event):
        result = super().event(event)
        if event.type() == QEvent.Type.LayoutRequest and self.arrival.value < 1:
            self._place()  # The layout has just put the page in its final place.
        return result


def holds_focus(widget):
    focused = QApplication.focusWidget()
    return focused is not None and widget.isAncestorOf(focused)
