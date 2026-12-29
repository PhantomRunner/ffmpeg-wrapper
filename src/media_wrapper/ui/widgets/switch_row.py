"""A setting that applies at once: the title, what it means now, and a switch on the right."""
from PySide6.QtCore import QRect, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import QCheckBox, QSizePolicy

from media_wrapper.ui.theme import theme_colors
from media_wrapper.ui.theme.tokens import SPACING
from media_wrapper.ui.widgets.motion import Transition

_TRACK = QSize(40, 22)
_MINIMUM_HEIGHT = 44


def _mix(first, second, share):
    a, b = QColor(first), QColor(second)
    return QColor.fromRgbF(*(x + (y - x) * share for x, y in zip(a.getRgbF(), b.getRgbF(), strict=True)))


class SwitchRow(QCheckBox):
    """A check box for the keyboard and screen readers; the whole row is the target."""

    def __init__(self, title, checked, description='', *, off='', parent=None):
        """``off`` replaces the description while the switch is off."""
        super().__init__(title, parent)
        self.descriptions = {True: description, False: off or description}
        self.setChecked(checked)
        self.knob = Transition(self, self.update, float(checked))
        self.setAccessibleName(title)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        policy = QSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        policy.setHeightForWidth(True)
        self.setSizePolicy(policy)
        self.toggled.connect(self._toggled)
        self._describe()

    @property
    def description(self):
        return self.descriptions[self.isChecked()]

    def _describe(self):
        self.setAccessibleDescription(self.description)
        self.updateGeometry()
        self.update()

    def _toggled(self, checked):
        self.knob.go(float(checked), animate=self.isVisible())
        self._describe()

    def _small(self):
        font = QFont(self.font())
        font.setPointSizeF(self.font().pointSizeF() * 0.93)
        return font

    def _heights(self, width):
        room = QRect(0, 0, max(1, width - _TRACK.width() - 3 * SPACING), 10_000)
        flags = Qt.TextFlag.TextWordWrap
        title = QFontMetrics(self.font()).boundingRect(room, flags, self.text()).height()
        # The longer of both descriptions, so that the rows below do not move when the switch does.
        small = QFontMetrics(self._small())
        body = max((small.boundingRect(room, flags, text).height() + 2 if text else 0) for text in self.descriptions.values())
        return room.width(), title, body

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        _, title, body = self._heights(width)
        return max(_MINIMUM_HEIGHT, title + body + SPACING)

    def sizeHint(self):
        return QSize(360, self.heightForWidth(360))

    def minimumSizeHint(self):
        return QSize(200, _MINIMUM_HEIGHT)

    def hitButton(self, position):
        return self.rect().contains(position)

    def track(self):
        return QRect(self.width() - _TRACK.width() - 2, (self.height() - _TRACK.height()) // 2, _TRACK.width(), _TRACK.height())

    def paintEvent(self, _event):
        colors = theme_colors(self.window().property('themeResolved'))
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        width, title, body = self._heights(self.width())
        top = (self.height() - title - body) // 2
        flags = Qt.TextFlag.TextWordWrap | Qt.AlignmentFlag.AlignTop
        painter.setPen(QColor(colors['text' if self.isEnabled() else 'secondary']))
        painter.drawText(QRect(0, top, width, title), flags, self.text())
        painter.setFont(self._small())
        painter.setPen(QColor(colors['secondary']))
        painter.drawText(QRect(0, top + title + 2, width, body), flags, self.description)
        value, track = self.knob.value, QRectF(self.track()).adjusted(0.5, 0.5, -0.5, -0.5)
        active = self.hasFocus() or self.underMouse() and self.isEnabled()
        painter.setBrush(_mix(colors['control'], colors['accent'], value))
        painter.setPen(QPen(_mix(colors['accent' if active else 'border'], colors['accent'], value), 1))
        painter.drawRoundedRect(track, track.height() / 2, track.height() / 2)
        size = track.height() - 7
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(_mix(colors['secondary'], colors['on_accent'], value))
        painter.drawEllipse(QRectF(track.left() + 3.5 + (track.width() - size - 7) * value, track.top() + 3.5, size, size))
        if self.hasFocus():
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor(colors['text']), 2))
            painter.drawRoundedRect(track.adjusted(-1, -1, 1, 1), track.height() / 2 + 1, track.height() / 2 + 1)
