"""New colors spread over the window from the control that chose them.

Pattern: Blinkit, "Light Dark Mode Toggle Pulse" (open-ui 1121011513). The mark answers first, then
a circle grows from it for about 400 ms and stops at the edges of the window without a bounce.
"""
from math import hypot

from PySide6.QtCore import QEasingCurve, QEvent, QPointF, QRectF, Qt
from PySide6.QtGui import QPainter, QPainterPath
from PySide6.QtWidgets import QWidget

from media_wrapper.ui.widgets.motion import Transition, reduced_motion

DURATION = 400


class ThemeWash(QWidget):
    """A picture of the old colors with a growing hole. The live window is already below it and takes every press."""

    def __init__(self, window):
        super().__init__(window)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.picture, self.origin, self.reach = None, QPointF(), 0.0
        self.growth = Transition(self, self._grown, 1.0, duration=DURATION, curve=QEasingCurve.Type.InOutQuad)
        self.hide()
        window.installEventFilter(self)

    def change(self, apply, source=None):
        """Run ``apply``, which changes the colors, and show the change from the middle of ``source``."""
        window = self.parentWidget()
        if source is None or not source.isVisible() or not window.isVisible() or reduced_motion():
            self.finish()
            apply()
            return
        # A change during a change starts from what is on the screen, with the circle where it is.
        self.picture = window.grab()
        apply()
        self.origin = QPointF(source.mapTo(window, source.rect().center()))
        self.reach = max(hypot(self.origin.x() - x, self.origin.y() - y) for x in (0, window.width()) for y in (0, window.height()))
        self.setGeometry(window.rect())
        self.growth.go(0.0, animate=False)
        self.show()
        self.raise_()
        self.growth.go(1.0)

    def finish(self):
        self.growth.go(1.0, animate=False)
        self.picture = None
        self.hide()

    def _grown(self):
        self.update()
        if self.growth.value >= 1:
            self.picture = None
            self.hide()

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Type.Resize and self.picture is not None:
            self.finish()
        return super().eventFilter(watched, event)

    def paintEvent(self, _event):
        if self.picture is None:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        hole = self.reach * self.growth.value
        old = QPainterPath()
        old.addRect(QRectF(self.rect()))
        circle = QPainterPath()
        circle.addEllipse(self.origin, hole, hole)
        painter.setClipPath(old.subtracted(circle))
        painter.drawPixmap(0, 0, self.picture)
