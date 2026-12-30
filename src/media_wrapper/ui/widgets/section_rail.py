"""A fixed list of sections, each with its current value, beside one open section.

Pattern: Dropset, "Subscription Tabs Switch" (open-ui 1912069618). The list and everything around
the page stay in place. The pressed label answers in the first frame, its marker lights up where
it is while the old one goes out, and the page arrives from the side of its place in the list.
"""
from PySide6.QtCore import QEvent, QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QMouseEvent, QPainter, QPen
from PySide6.QtWidgets import (
    QAbstractButton,
    QApplication,
    QButtonGroup,
    QFrame,
    QScrollArea,
    QScroller,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from media_wrapper.ui.theme import theme_colors
from media_wrapper.ui.theme.icons import icon
from media_wrapper.ui.theme.tokens import PADDING, RADIUS, SPACING
from media_wrapper.ui.widgets.motion import Transition
from media_wrapper.ui.widgets.reveal import Veil

_MINIMUM_HEIGHT = 56
_ICON = 20
# The recording moves a whole phone screen. A short way says the same on a wide window.
_TRAVEL = 24


class SectionButton(QAbstractButton):
    def __init__(self, title, mark, parent=None):
        super().__init__(parent)
        self.mark, self.summary, self.problem = mark, '', False
        self.lit = Transition(self, self.update)
        self.setText(title)
        self.setAccessibleName(title)
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.toggled.connect(lambda checked: self.lit.go(float(checked), animate=self.isVisible()))

    def set_summary(self, text, *, problem=False):
        self.summary, self.problem = text, problem
        self.setAccessibleDescription(text)
        self.setToolTip(text)
        self.update()

    def fonts(self):
        title, body = QFont(self.font()), QFont(self.font())
        title.setWeight(QFont.Weight.DemiBold)
        body.setPointSizeF(self.font().pointSizeF() * 0.9)
        return title, body

    def sizeHint(self):
        title, body = (QFontMetrics(font) for font in self.fonts())
        return QSize(title.horizontalAdvance(self.text()) + _ICON + 4 * PADDING,
                     max(_MINIMUM_HEIGHT, title.height() + body.height() + 2 + 2 * SPACING))

    def paintEvent(self, _event):
        colors = theme_colors(self.window().property('themeResolved'))
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        frame = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        painter.setPen(Qt.PenStyle.NoPen)
        if self.underMouse() or self.isDown():
            painter.setBrush(QColor(colors['control']))
            painter.drawRoundedRect(frame, RADIUS + 3, RADIUS + 3)
        if self.lit.value > 0:
            painter.setOpacity(self.lit.value)
            painter.setBrush(QColor(colors['selection']))
            painter.drawRoundedRect(frame, RADIUS + 3, RADIUS + 3)
            painter.setOpacity(1)
        if self.hasFocus():
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor(colors['accent']), 2))
            painter.drawRoundedRect(frame, RADIUS + 3, RADIUS + 3)
        chosen = colors['accent' if self.isChecked() else 'secondary']
        icon(self.mark, _ICON, chosen).paint(painter, PADDING, (self.height() - _ICON) // 2, _ICON, _ICON)
        left = PADDING + _ICON + PADDING
        room = self.width() - left - PADDING
        title, body = self.fonts()
        title_metrics, body_metrics = QFontMetrics(title), QFontMetrics(body)
        top = (self.height() - title_metrics.height() - (body_metrics.height() + 2 if self.summary else 0)) // 2
        elide = Qt.TextElideMode.ElideRight
        painter.setFont(title)
        painter.setPen(QColor(colors['text']))
        painter.drawText(left, top + title_metrics.ascent(), title_metrics.elidedText(self.text(), elide, room))
        painter.setFont(body)
        painter.setPen(QColor(colors['warning' if self.problem else 'secondary']))
        painter.drawText(left, top + title_metrics.height() + 2 + body_metrics.ascent(),
                         body_metrics.elidedText(self.summary, elide, room))


class SectionRail(QScrollArea):
    changed = Signal(str)

    def __init__(self, title, parent=None):
        super().__init__(parent)
        self.setAccessibleName(title)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        body = QWidget()
        self.column = QVBoxLayout(body)
        self.column.setContentsMargins(0, 0, 0, 0)
        self.column.setSpacing(SPACING // 2)
        self.column.addStretch()
        self.setWidget(body)
        # Arrow keys move between buttons of an exclusive group; Tab leaves the list.
        self.group = QButtonGroup(self)
        self.buttons = {}

    @property
    def current(self):
        return next((key for key, button in self.buttons.items() if button.isChecked()), None)

    def add(self, key, title, mark):
        button = SectionButton(title, mark)
        self.buttons[key] = button
        self.group.addButton(button)
        self.column.insertWidget(self.column.count() - 1, button)
        button.toggled.connect(lambda checked: self._chosen(key) if checked else None)
        button.installEventFilter(self)
        self._fit()
        return button

    def choose(self, key):
        self.buttons[key].setChecked(True)

    def _chosen(self, key):
        self.ensureWidgetVisible(self.buttons[key], 0, SPACING)
        self.changed.emit(key)

    def _fit(self):
        widest = max((button.sizeHint().width() for button in self.buttons.values()), default=0)
        self.setFixedWidth(max(208, min(widest, 300)))

    def eventFilter(self, watched, event):
        if event.type() == event.Type.FontChange:
            self._fit()
        elif event.type() == event.Type.KeyPress and event.key() in (Qt.Key.Key_Home, Qt.Key.Key_End):
            shown = [button for button in self.buttons.values() if not button.isHidden()]
            target = shown[0 if event.key() == Qt.Key.Key_Home else -1]
            target.setChecked(True)
            target.setFocus(Qt.FocusReason.TabFocusReason)
            return True
        return super().eventFilter(watched, event)


def release_outside(content):
    """Let go of the pressed button without a click. ``setDown`` is not enough: the next move presses it again."""
    away = QPointF(-10_000, -10_000)
    for button in content.findChildren(QAbstractButton):
        if button.isDown():
            QApplication.sendEvent(button, QMouseEvent(
                QEvent.Type.MouseButtonRelease, away, away, Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton,
                Qt.KeyboardModifier.NoModifier))


class SectionPages(QWidget):
    """One scrollable page at a time. A new page is live from its first frame."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.pages, self.current, self.direction = {}, None, 1
        self.veil = Veil(self)
        self.arrival = Transition(self, self._place, 1.0)

    def add(self, key, content):
        page = QScrollArea(self)
        page.setFrameShape(QFrame.Shape.NoFrame)
        page.setWidgetResizable(True)
        page.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        page.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        page.setWidget(content)
        QScroller.grabGesture(page.viewport(), QScroller.ScrollerGestureType.TouchGesture)
        QScroller.scroller(page.viewport()).stateChanged.connect(lambda state: self._touched(content, state))
        page.hide()
        self.pages[key] = page
        return page

    @staticmethod
    def _touched(content, state):
        # QScroller keeps double clicks from the page, so a quick second tap must arrive as a press.
        # The state changes before Qt decides which of the two it is; -1 is the interval of the system.
        QApplication.setDoubleClickInterval(0 if state == QScroller.State.Pressed else -1)
        # The page follows the finger, so the finger is often still on the same button when it is lifted.
        if state == QScroller.State.Dragging:
            release_outside(content)

    def show_page(self, key):
        if key == self.current:
            return
        order = list(self.pages)
        previous, self.current = self.current, key
        if previous is not None:
            self.direction = 1 if order.index(key) > order.index(previous) else -1
            self.pages[previous].hide()
        self.arrival.go(0.0, animate=False)
        self.arrival.go(1.0, animate=previous is not None and self.isVisible())
        self.pages[key].show()

    def _place(self):
        if self.current is None or not hasattr(self, 'arrival'):
            return
        away = 1 - self.arrival.value
        self.pages[self.current].setGeometry(self.rect().translated(0, round(away * _TRAVEL * self.direction)))
        self.veil.cover(self.rect(), away)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._place()

    def minimumSizeHint(self):
        return QSize(max((page.widget().minimumSizeHint().width() for page in self.pages.values()), default=0), 200)
