"""Content that depends on another choice: it opens under the control that asks for it.

Pattern: Sudoku, "Daily Reminder Toggle" (open-ui 1253728990). The switch keeps its place and
its identity, the dependent panel fades while its height changes, and nothing overshoots.
"""
from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QVBoxLayout, QWidget

from media_wrapper.i18n import t
from media_wrapper.ui.theme import theme_colors
from media_wrapper.ui.widgets.controls import ActionButton
from media_wrapper.ui.widgets.motion import Transition


class Veil(QWidget):
    """The surface colour over live widgets. A fade that does not redraw them through an effect."""

    def __init__(self, parent, surface='background'):
        super().__init__(parent)
        self.surface = surface
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.strength = 0.0
        self.hide()

    def cover(self, rect, strength):
        self.strength = strength
        self.setGeometry(rect)
        self.setVisible(strength > 0)
        self.raise_()
        self.update()

    def paintEvent(self, _event):
        color = QColor(theme_colors(self.window().property('themeResolved'))[self.surface])
        color.setAlphaF(self.strength)
        QPainter(self).fillRect(self.rect(), color)


class Reveal(QWidget):
    def __init__(self, content, *, opener=None, opened=False, parent=None):
        """``opener`` receives the focus when the content closes around it."""
        super().__init__(parent)
        self.content, self.opener, self.opened = content, opener, opened
        content.setParent(self)
        self.veil = Veil(self)
        self.openness = Transition(self, self._place, float(opened))
        content.installEventFilter(self)
        self._place()

    def set_open(self, opened, *, animate=True):
        if not opened and self.content.isAncestorOf(self.window().focusWidget() or self):
            (self.opener or self).setFocus(Qt.FocusReason.OtherFocusReason)
        self.opened = opened
        # Closing content is still visible for a moment, but it no longer takes a press.
        self.content.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, not opened)
        self.openness.go(float(opened), animate=animate and self.isVisible())
        self._place()

    def _place(self):
        if not hasattr(self, 'openness'):
            return
        layout, width, value = self.content.layout(), self.width(), self.openness.value
        full = layout.heightForWidth(width) if layout.hasHeightForWidth() else layout.sizeHint().height()
        self.content.setGeometry(0, 0, width, full)
        self.content.setVisible(self.opened or value > 0)
        self.setFixedHeight(round(full * value))
        self.veil.cover(self.rect(), 1 - value if value > 0 else 0)

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Type.LayoutRequest:
            self._place()
        return super().eventFilter(watched, event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if event.size().width() != event.oldSize().width():
            self._place()

    def minimumSizeHint(self):
        hint = super().minimumSizeHint()
        hint.setWidth(self.content.minimumSizeHint().width())
        return hint


class Disclosure(QWidget):
    """A button that opens details below itself."""

    def __init__(self, title, content, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.button = ActionButton(title)
        self.button.setProperty('variant', 'disclosure')
        self.reveal = Reveal(content, opener=self.button)
        layout.addWidget(self.button)
        layout.addWidget(self.reveal)
        self.button.clicked.connect(lambda: self.set_open(not self.reveal.opened))
        self._describe()

    def set_open(self, opened, *, animate=True):
        self.reveal.set_open(opened, animate=animate)
        self._describe()

    def _describe(self):
        self.button.set_icon('chevron-down' if self.reveal.opened else 'chevron-right')
        self.button.setAccessibleDescription(t('Expanded') if self.reveal.opened else t('Collapsed'))
