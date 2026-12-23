"""The main action, which turns into its own progress bar.

Pattern: ChatGPT, "Export Button Fill" (open-ui 1406669000). The bounds never move:
the label changes at once and the fill runs from left to right behind it.
"""
from PySide6.QtCore import QEasingCurve, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QAbstractButton, QSizePolicy

from media_wrapper.ui.theme import theme_colors
from media_wrapper.ui.theme.icons import icon
from media_wrapper.ui.theme.tokens import PADDING, RADIUS
from media_wrapper.ui.widgets.motion import Transition

HEIGHT = 48


class ProgressButton(QAbstractButton):
    STATES = ('ready', 'busy', 'done', 'problem')

    def __init__(self, text='', parent=None):
        super().__init__(parent)
        self.state = 'ready'
        # Progress arrives about twice a second; a linear step between reports looks continuous.
        self.fill = Transition(self, self.update, 0.0, duration=250, curve=QEasingCurve.Type.Linear)
        self.setFixedHeight(HEIGHT)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)
        self.show_ready(text)

    def _show(self, state, text):
        if state != self.state or text != self.text():
            self.state = state
            self.setText(text)
            self.setAccessibleName(text)
            self.setCursor(Qt.CursorShape.PointingHandCursor if state == 'ready' else Qt.CursorShape.ArrowCursor)
            self.update()

    def show_ready(self, text, enabled=True):
        self._show('ready', text)
        self.fill.go(0.0, animate=False)
        self.setEnabled(enabled)

    def show_progress(self, text, fraction):
        """Progress only grows, so a revised estimate never makes the bar jump back.

        The button stays enabled to keep the keyboard focus; its owner ignores presses meanwhile.
        """
        starting = self.state != 'busy'
        self._show('busy', text)
        self.setEnabled(True)
        if starting:
            self.fill.go(0.0, animate=False)
        self.fill.go(max(self.fill.target, min(1.0, fraction)))

    def show_result(self, text, success=True):
        self._show('done' if success else 'problem', text)
        self.setEnabled(False)

    def sizeHint(self):
        return QSize(round(QFontMetricsF(self._label_font()).horizontalAdvance(self.text())) + 4 * PADDING, HEIGHT)

    def _label_font(self):
        font = QFont(self.font())
        font.setPointSizeF(self.font().pointSizeF() * 1.08)
        font.setWeight(QFont.Weight.DemiBold)
        return font

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.click()
            return
        super().keyPressEvent(event)

    def _colors(self, colors):
        if self.state == 'done':
            return colors['success_surface'], colors['success'], colors['success']
        if self.state == 'problem':
            return colors['error_surface'], colors['error'], colors['error']
        if self.state == 'busy':
            return colors['control'], colors['text'], colors['accent']
        if not self.isEnabled():
            return colors['subtle'], colors['secondary'], colors['control']
        name = 'processing' if self.isDown() else 'accent_hover' if self.underMouse() else 'accent'
        return colors[name], colors['on_accent'], colors[name]

    def paintEvent(self, _event):
        colors = theme_colors(self.window().property('themeResolved'))
        surface, foreground, border = self._colors(colors)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        frame = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        shape = QPainterPath()
        shape.addRoundedRect(frame, RADIUS + 3, RADIUS + 3)
        painter.fillPath(shape, QColor(surface))
        painter.setFont(self._label_font())
        self._label(painter, foreground)
        if self.state == 'busy' and self.fill.value > 0:
            # The same label again in the contrasting color, clipped to the filled part.
            painter.save()
            painter.setClipRect(QRectF(0, 0, self.width() * self.fill.value, self.height()))
            painter.fillPath(shape, QColor(colors['accent']))
            self._label(painter, colors['on_accent'])
            painter.restore()
        painter.setPen(QPen(QColor(border), 1))
        painter.drawPath(shape)
        if self.hasFocus():
            painter.setPen(QPen(QColor(colors['text']), 2))
            painter.drawRoundedRect(frame.adjusted(2, 2, -2, -2), RADIUS + 1, RADIUS + 1)

    def _label(self, painter, color):
        mark = {'done': 'check', 'problem': 'warning'}.get(self.state)
        metrics, space = QFontMetricsF(painter.font()), 26 if mark else 0
        text = metrics.elidedText(self.text(), Qt.TextElideMode.ElideRight, self.width() - 2 * PADDING - space)
        left = (self.width() - metrics.horizontalAdvance(text) - space) / 2
        if mark:
            icon(mark, 18, color).paint(painter, round(left), (self.height() - 18) // 2, 18, 18)
        painter.setPen(QColor(color))
        painter.drawText(QRectF(left + space, 0, self.width(), self.height()), Qt.AlignmentFlag.AlignVCenter, text)
