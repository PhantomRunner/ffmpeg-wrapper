"""Choose one goal from a list that folds into the chosen card.

Pattern: Joi, "Pricing Plan Accordion Scale" (open-ui 1191553532). The top edge and
everything pinned below stay in place; other cards slide out from under the chosen
one, slightly narrower and faded, and slide back when a choice is made.
"""
from dataclasses import dataclass

from PySide6.QtCore import QEvent, QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPen
from PySide6.QtWidgets import QAbstractButton, QSizePolicy, QWidget

from media_wrapper.i18n import t
from media_wrapper.ui.theme import theme_colors
from media_wrapper.ui.theme.icons import icon
from media_wrapper.ui.theme.tokens import PADDING, RADIUS, SPACING
from media_wrapper.ui.widgets.motion import Transition

_INSET = 14
_MINIMUM_HEIGHT = 60


@dataclass(frozen=True)
class Goal:
    key: str
    title: str
    description: str
    icon: str


class GoalCard(QAbstractButton):
    def __init__(self, goal: Goal, picker: 'GoalPicker'):
        super().__init__(picker)
        self.goal, self.picker = goal, picker
        self.fade = 1.0
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)
        self.setText(goal.title)
        self.setAccessibleName(goal.title)

    def fonts(self):
        title, body = QFont(self.font()), QFont(self.font())
        title.setPointSizeF(self.font().pointSizeF() * 1.08)
        title.setWeight(QFont.Weight.DemiBold)
        body.setPointSizeF(self.font().pointSizeF() * 0.93)
        return title, body

    def sizeHint(self):
        title, body = self.fonts()
        text = QFontMetricsF(title).height() + QFontMetricsF(body).height() + 2
        return QSize(260, max(_MINIMUM_HEIGHT, round(text + 2 * PADDING)))

    def keyPressEvent(self, event):
        if not self.picker.handle_key(self, event):
            super().keyPressEvent(event)

    def nextCheckState(self):
        """The picker decides what a press means; a click never toggles the card itself."""

    def paintEvent(self, _event):
        colors = theme_colors(self.window().property('themeResolved'))
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setOpacity(self.fade)
        selected, open_ = self.isChecked(), self.picker.openness.value
        background = 'selection' if selected or self.isDown() else 'hover' if self.underMouse() and self.isEnabled() else 'control'
        frame = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        painter.setBrush(QColor(colors[background]))
        painter.setPen(QPen(QColor(colors['accent' if selected or self.hasFocus() else 'border']), 1))
        painter.drawRoundedRect(frame, RADIUS + 3, RADIUS + 3)
        if self.hasFocus():
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor(colors['accent']), 2))
            painter.drawRoundedRect(frame.adjusted(1, 1, -1, -1), RADIUS + 2, RADIUS + 2)
        size = 22
        middle = (self.height() - size) / 2
        mark = icon(self.goal.icon, size, colors['accent' if selected else 'secondary'])
        mark.paint(painter, round(PADDING + 2), round(middle), size, size)
        left = PADDING + 2 + size + PADDING
        right = self.width() - PADDING - 24
        title, body = self.fonts()
        title_metrics, body_metrics = QFontMetricsF(title), QFontMetricsF(body)
        top = (self.height() - title_metrics.height() - body_metrics.height() - 2) / 2
        painter.setFont(title)
        painter.setPen(QColor(colors['text']))
        elide = Qt.TextElideMode.ElideRight
        painter.drawText(QPointF(left, top + title_metrics.ascent()), title_metrics.elidedText(self.goal.title, elide, right - left))
        painter.setFont(body)
        painter.setPen(QColor(colors['secondary']))
        painter.drawText(QPointF(left, top + title_metrics.height() + 2 + body_metrics.ascent()),
                         body_metrics.elidedText(self.goal.description, elide, right - left))
        if selected:
            # The check of the open list becomes the chevron of the folded card.
            for name, opacity in (('check', open_), ('chevron-down', 1 - open_)):
                painter.save()
                painter.setOpacity(painter.opacity() * opacity)
                icon(name, 18, colors['accent']).paint(painter, self.width() - PADDING - 18, (self.height() - 18) // 2, 18, 18)
                painter.restore()


class GoalPicker(QWidget):
    changed = Signal(str)

    def __init__(self, goals: tuple[Goal, ...], current: str, *, expanded: bool, parent=None):
        super().__init__(parent)
        self.setAccessibleName(t('What should be done with the files?'))
        self.expanded = expanded
        self.openness = Transition(self, self._place, 1.0 if expanded else 0.0)
        self.cards = tuple(GoalCard(goal, self) for goal in goals)
        for card in self.cards:
            card.clicked.connect(lambda _checked=False, card=card: self._pressed(card))
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.set_current(current)

    @property
    def current(self) -> str:
        return self._current

    def set_current(self, key: str) -> None:
        self._current = key
        for card in self.cards:
            card.setChecked(card.goal.key == key)
            state = t('Selected') if card.isChecked() else ''
            card.setAccessibleDescription('. '.join(part for part in (card.goal.description, state) if part))
            card.setToolTip(card.goal.description)
        self._place()

    def selected_card(self) -> GoalCard:
        return next(card for card in self.cards if card.isChecked())

    def set_expanded(self, expanded: bool, *, animate=True) -> None:
        self.expanded = expanded
        focused = any(card.hasFocus() for card in self.cards)
        self.openness.go(1.0 if expanded else 0.0, animate=animate and self.isVisible())
        self._place()
        if focused:
            self.selected_card().setFocus(Qt.FocusReason.OtherFocusReason)

    def _pressed(self, card: GoalCard) -> None:
        if not self.expanded:
            # Also reached by a quick second press while the list is still folding.
            self.set_expanded(True)
            return
        changed = card.goal.key != self._current
        card.setFocus(Qt.FocusReason.OtherFocusReason)
        self.set_current(card.goal.key)
        self.set_expanded(False)
        if changed:
            self.changed.emit(card.goal.key)

    def handle_key(self, card: GoalCard, event) -> bool:
        key = event.key()
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            card.click()
        elif key == Qt.Key.Key_Escape and self.expanded:
            self.selected_card().setFocus(Qt.FocusReason.OtherFocusReason)
            self.set_expanded(False)
        elif key in (Qt.Key.Key_Down, Qt.Key.Key_Up):
            if not self.expanded:
                self.set_expanded(True)
                return True
            step = 1 if key == Qt.Key.Key_Down else -1
            self.cards[(self.cards.index(card) + step) % len(self.cards)].setFocus(Qt.FocusReason.TabFocusReason)
        else:
            return False
        return True

    def _card_height(self) -> int:
        return max(card.sizeHint().height() for card in self.cards)

    def _place(self) -> None:
        if not hasattr(self, 'cards'):
            return
        opened, height = self.openness.value, self._card_height()
        step = height + SPACING
        for index, card in enumerate(self.cards):
            selected = card.isChecked()
            inset = 0 if selected else round((1 - opened) * _INSET)
            card.fade = 1.0 if selected else opened
            card.setGeometry(inset, round(index * step * opened), max(0, self.width() - 2 * inset), height)
            # Visible from the first moment, so an arrow key pressed right after opening finds its card.
            card.setVisible(selected or self.expanded or opened > 0)
            card.setFocusPolicy(Qt.FocusPolicy.StrongFocus if selected or self.expanded else Qt.FocusPolicy.NoFocus)
            card.update()
        self.selected_card().raise_()
        self.setFixedHeight(height + round((len(self.cards) - 1) * step * opened))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._place()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.FontChange:
            self._place()
