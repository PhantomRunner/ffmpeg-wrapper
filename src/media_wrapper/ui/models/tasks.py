"""Accessible queue projection with real progress values and stable attempt IDs."""
from PySide6.QtCore import QAbstractTableModel, QRect, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (
    QApplication,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
)

from media_wrapper.domain.tasks import TaskStatus
from media_wrapper.i18n import t
from media_wrapper.ui.theme import theme_colors


class TaskModel(QAbstractTableModel):
    HEADERS = ('Source / operation', 'Output', 'State', 'Progress', 'Speed / ETA')
    STATUS_ROLE = Qt.ItemDataRole.UserRole + 1

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.records = ()
        self.ids = ()
        self._states = ()

    def rowCount(self, parent=None) -> int:
        return 0 if parent is not None and parent.isValid() else len(self.records)

    def columnCount(self, parent=None) -> int:
        return 0 if parent is not None and parent.isValid() else len(self.HEADERS)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            return t(self.HEADERS[section])
        return None

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or not 0 <= index.row() < len(self.records):
            return None
        record = self.records[index.row()]
        progress = record.progress
        if role == self.STATUS_ROLE:
            return record.status
        if role == Qt.ItemDataRole.UserRole:
            return progress.percent if index.column() == 3 else record.id
        if role == Qt.ItemDataRole.AccessibleDescriptionRole and index.column() == 2:
            return t('Activate to view the error message') if record.status == TaskStatus.FAILED else t(record.status.value)
        if role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.AccessibleTextRole, Qt.ItemDataRole.ToolTipRole):
            codecs = ', '.join(s.profile.encoder for s in record.plan.streams)
            values = (f'{record.plan.media.path.name} · {t(record.plan.operation.value.title()).lower()} · {codecs}',
                      str(record.plan.output.path), t(record.status.value),
                      f'{progress.percent:.1f}%' if progress.percent is not None else t('Unknown'),
                      (f'{progress.speed:.2f}×' if progress.speed is not None else t('Speed unknown')) + ' / ' +
                      (f'{progress.eta:.0f} s' if progress.eta is not None else t('ETA unknown')))
            if role == Qt.ItemDataRole.ToolTipRole and index.column() == 0:
                return str(record.plan.media.path) + '\n' + values[0]
            if role == Qt.ItemDataRole.ToolTipRole and index.column() == 2 and record.status == TaskStatus.FAILED:
                return t('Failed — click to view the error')
            return values[index.column()]
        return None

    def update(self, records) -> None:
        # Records are mutable. Snapshot the displayed fields so a progress tick
        # doesn't invalidate every proxy row, including the entire history.
        records = tuple(records)
        ids = tuple(r.id for r in records)
        states = tuple((id(r), id(r.plan), r.status, r.stage, r.pass_index, r.pass_count, r.progress,
                        r.cancel_requested, r.error, r.elapsed) for r in records)
        if ids != self.ids:
            self.beginResetModel()
            self.records, self.ids, self._states = records, ids, states
            self.endResetModel()
        else:
            previous = self._states
            self.records, self._states = records, states
            changed = [i for i, state in enumerate(states) if state != previous[i]]
            if changed:
                self.dataChanged.emit(self.index(changed[0], 0), self.index(changed[-1], len(self.HEADERS) - 1))


def _colors(widget):
    return theme_colors(widget.window().property('themeResolved') if widget else 'dark')


class TaskStatusDelegate(QStyledItemDelegate):
    """Per-task result indicators, independent of row selection and progress text."""

    @staticmethod
    def indicator_rect(rect: QRect) -> QRect:
        return QRect(rect.left() + 10, rect.center().y() - 6, 14, 14)

    def paint(self, painter, option, index) -> None:
        styled = QStyleOptionViewItem(option)
        self.initStyleOption(styled, index)
        text, styled.text = styled.text, ''
        style = styled.widget.style() if styled.widget else QApplication.style()
        style.drawControl(QStyle.ControlElement.CE_ItemViewItem, styled, painter, styled.widget)
        status = index.data(TaskModel.STATUS_ROLE)
        colors = _colors(styled.widget)
        color = colors['success'] if status == TaskStatus.COMPLETED else (
            colors['error'] if status == TaskStatus.FAILED else
            colors['accent'] if status in (TaskStatus.PREPARING, TaskStatus.RUNNING) else colors['secondary'])
        circle = self.indicator_rect(option.rect)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor(color), 2))
        painter.setBrush(QColor(color) if status in (TaskStatus.COMPLETED, TaskStatus.FAILED)
                         else Qt.BrushStyle.NoBrush)
        painter.drawEllipse(circle)
        if status == TaskStatus.FAILED:
            painter.setPen(QColor(colors['background']))
            painter.drawText(circle, Qt.AlignmentFlag.AlignCenter, '!')
        painter.setPen(QColor(colors['text']))
        painter.setFont(option.font)
        painter.drawText(option.rect.adjusted(34, 0, -6, 0), Qt.AlignmentFlag.AlignVCenter, text)
        painter.restore()


class ProgressDelegate(QStyledItemDelegate):
    """Static progress tracks; unknown progress uses a dashed outline, never fake fill."""
    def paint(self, painter, option, index) -> None:
        super().paint(painter, option, index)
        rect = option.rect.adjusted(5, option.rect.height() - 7, -5, -2)
        colors = _colors(option.widget)
        painter.save()
        painter.setPen(QColor(colors['secondary']))
        painter.setBrush(QColor(colors['control']))
        value = index.data(Qt.ItemDataRole.UserRole)
        if value is None:
            pen = painter.pen()
            pen.setStyle(Qt.PenStyle.DashLine)
            painter.setPen(pen)
            painter.drawRect(rect)
        else:
            painter.fillRect(rect, QColor(colors['control']))
            rect.setWidth(round(rect.width() * max(0, min(100, value)) / 100))
            painter.fillRect(rect, QColor(colors['accent']))
        painter.restore()
