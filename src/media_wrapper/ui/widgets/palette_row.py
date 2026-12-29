"""Palettes to choose from, each card painted with its own colors.

Pattern: Telegram, "Appearance Picker" (open-ui 1911592020). The cards never move. The ring fades
out on the old card while it fades in on the new one, in the accent of the palette it stands for.
"""
from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFontMetrics, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QPushButton

from media_wrapper.i18n import t
from media_wrapper.ui.theme import theme_colors
from media_wrapper.ui.theme.icons import icon
from media_wrapper.ui.theme.tokens import RADIUS, SPACING
from media_wrapper.ui.widgets.choice_row import ChoiceRow
from media_wrapper.ui.widgets.motion import Transition

_PICTURE = 52
_RING = 4


class PaletteCard(QPushButton):
    def __init__(self, palette, label):
        super().__init__(label)
        self.palette_name = palette
        self.ring = Transition(self, self.update)
        self.toggled.connect(lambda checked: self.ring.go(float(checked), animate=self.isVisible()))

    def sizeHint(self):
        metrics = QFontMetrics(self.font())
        return QSize(max(84, metrics.horizontalAdvance(self.text()) + 2 * SPACING),
                     _PICTURE + 2 * _RING + SPACING // 2 + metrics.height() + 2)

    minimumSizeHint = sizeHint

    def paintEvent(self, _event):
        scheme = self.window().property('themeResolved') or 'dark'
        colors, own = theme_colors(scheme), theme_colors(f"{self.palette_name}-{scheme.rpartition('-')[2]}")
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        frame = QRectF(1, 1, self.width() - 2, _PICTURE + 2 * _RING - 2)
        picture = frame.adjusted(_RING, _RING, -_RING, -_RING)
        # The press answers at once; the ring follows when the choice is made.
        self._picture(painter, picture, own, own['fill'] if self.isDown() else colors['secondary' if self.underMouse() else 'border'])
        painter.setBrush(Qt.BrushStyle.NoBrush)
        if self.ring.value > 0:
            painter.setOpacity(self.ring.value)
            painter.setPen(QPen(QColor(own['fill']), 2))
            painter.drawRoundedRect(frame, RADIUS + 5, RADIUS + 5)
            # The check tells the choice without color.
            badge = QRectF(picture.right() - 22, picture.top() + 4, 18, 18)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(own['fill']))
            painter.drawEllipse(badge)
            icon('check', 12, own['on_fill']).paint(painter, badge.adjusted(3, 3, -3, -3).toRect())
            painter.setOpacity(1)
        label = QRectF(0, frame.bottom() + SPACING // 2 + 1, self.width(), self.height() - frame.bottom() - SPACING // 2 - 1)
        painter.setPen(QColor(colors['text']))
        painter.drawText(label, Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop, self.text())
        if self.hasFocus():
            width = min(self.width() - 2, QFontMetrics(self.font()).horizontalAdvance(self.text()))
            left, bottom = (self.width() - width) / 2, self.height() - 1
            painter.setPen(QPen(QColor(colors['text']), 2))
            painter.drawLine(QPointF(left, bottom), QPointF(left + width, bottom))

    @staticmethod
    def _picture(painter, picture, own, border):
        """This window in small: the list on the left, two lines of text and the main button."""
        shape = QPainterPath()
        shape.addRoundedRect(picture, RADIUS + 1, RADIUS + 1)
        painter.save()
        painter.setClipPath(shape)
        painter.fillRect(picture, QColor(own['background']))
        side = QRectF(picture.left(), picture.top(), picture.width() * 0.3, picture.height())
        painter.fillRect(side, QColor(own['selection']))
        painter.setPen(Qt.PenStyle.NoPen)
        left, room = side.right() + 7, picture.right() - side.right() - 14
        for top, share, name in ((9, 0.55, 'secondary'), (17, 0.4, 'border')):
            painter.setBrush(QColor(own[name]))
            painter.drawRoundedRect(QRectF(left, picture.top() + top, room * share, 3), 1.5, 1.5)
        painter.setBrush(QColor(own['fill']))
        painter.drawRoundedRect(QRectF(left, picture.bottom() - 19, room, 11), 3, 3)
        painter.restore()
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor(border), 1))
        painter.drawPath(shape)


class PaletteRow(ChoiceRow):
    def __init__(self, current):
        super().__init__(t('Color palette'), (
            ('blood', t('Blood'), ''), ('petrol', t('Petrol'), ''), ('ocean', t('Ocean'), ''), ('forest', t('Forest'), ''),
            ('amber', t('Amber'), ''), ('rose', t('Rose'), ''), ('graphite', t('Graphite'), '')), current)

    def possible_columns(self):
        # Cards also look right in an unfinished last row.
        return 7, 4, 3, 2

    def make_button(self, key, label):
        return PaletteCard(key, label)
