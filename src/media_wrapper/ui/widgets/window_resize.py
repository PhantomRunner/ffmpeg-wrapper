"""Edge resizing for the title bar of a themed dialog, including window-manager fallback."""
from PySide6.QtCore import QEvent, QObject, QRect, Qt
from PySide6.QtWidgets import QWidget


_LEFT, _RIGHT, _TOP, _BOTTOM = Qt.Edge.LeftEdge, Qt.Edge.RightEdge, Qt.Edge.TopEdge, Qt.Edge.BottomEdge
_CURSORS = {
    Qt.Edge(0): Qt.CursorShape.ArrowCursor,
    _LEFT: Qt.CursorShape.SizeHorCursor, _RIGHT: Qt.CursorShape.SizeHorCursor,
    _TOP: Qt.CursorShape.SizeVerCursor, _BOTTOM: Qt.CursorShape.SizeVerCursor,
    _LEFT | _TOP: Qt.CursorShape.SizeFDiagCursor, _RIGHT | _BOTTOM: Qt.CursorShape.SizeFDiagCursor,
    _RIGHT | _TOP: Qt.CursorShape.SizeBDiagCursor, _LEFT | _BOTTOM: Qt.CursorShape.SizeBDiagCursor,
}


class WindowResize(QObject):
    MARGIN = 6

    def __init__(self, window: QWidget) -> None:
        super().__init__(window)
        self.window = window
        self._drag = None
        window.setMouseTracking(True)
        window.installEventFilter(self)

    def edges_at(self, point):
        edges = Qt.Edge(0)
        if self.window.isMaximized() or self.window.isFullScreen():
            return edges
        if point.x() < self.MARGIN:
            edges |= _LEFT
        elif point.x() >= self.window.width() - self.MARGIN:
            edges |= _RIGHT
        if point.y() < self.MARGIN:
            edges |= _TOP
        elif point.y() >= self.window.height() - self.MARGIN:
            edges |= _BOTTOM
        return edges

    def eventFilter(self, watched, event) -> bool:
        kind = event.type()
        if kind == QEvent.Type.MouseButtonRelease:
            self._drag = None
        elif kind in (QEvent.Type.MouseMove, QEvent.Type.MouseButtonPress):
            if self._drag and kind == QEvent.Type.MouseMove:
                edges, origin, initial = self._drag
                delta = event.globalPosition().toPoint() - origin
                rect = QRect(initial)
                minimum = self.window.minimumSize()
                if edges & _LEFT:
                    rect.setLeft(min(initial.left() + delta.x(), initial.right() - minimum.width() + 1))
                if edges & _RIGHT:
                    rect.setRight(max(initial.right() + delta.x(), initial.left() + minimum.width() - 1))
                if edges & _TOP:
                    rect.setTop(min(initial.top() + delta.y(), initial.bottom() - minimum.height() + 1))
                if edges & _BOTTOM:
                    rect.setBottom(max(initial.bottom() + delta.y(), initial.top() + minimum.height() - 1))
                self.window.setGeometry(rect)
                return True
            position = self.window.mapFromGlobal(event.globalPosition().toPoint())
            edges = self.edges_at(position)
            watched.setCursor(_CURSORS[edges])
            if kind == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton and edges:
                handle = self.window.windowHandle()
                if handle is None or not handle.startSystemResize(edges):
                    self._drag = (edges, event.globalPosition().toPoint(), self.window.geometry())
                return True
        elif kind == QEvent.Type.Leave:
            watched.unsetCursor()
        return super().eventFilter(watched, event)
