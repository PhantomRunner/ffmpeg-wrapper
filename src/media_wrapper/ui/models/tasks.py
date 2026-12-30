"""Accessible queue projection with real progress values and stable attempt IDs."""
from PySide6.QtCore import QAbstractTableModel, QRect, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (
    QApplication,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
)

from media_wrapper.domain.tasks import TERMINAL, TaskStatus
from media_wrapper.i18n import t
from media_wrapper.ui.inspection_presenter import duration_text
from media_wrapper.ui.theme import theme_colors


class QueueModel(QAbstractTableModel):
    HEADERS = ('Source / operation', 'Output', 'State', 'Progress', 'Speed', 'Elapsed')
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
        if not index.isValid():
            return None
        record, column = self.records[index.row()], index.column()
        if role == self.STATUS_ROLE:
            return record.status
        if role == Qt.ItemDataRole.UserRole:
            return self._percent(record) if column == 3 else record.id
        failed = record.status == TaskStatus.FAILED
        if role == Qt.ItemDataRole.AccessibleDescriptionRole and column == 2:
            return t('Activate to view the error message') if failed else t(record.status.value)
        if role == Qt.ItemDataRole.ToolTipRole:
            if column == 0:
                return str(record.plan.media.path) + '\n' + self._text(record, 0)
            if column == 1:
                return str(record.plan.output.path)
            if column == 2 and failed:
                return t('Failed — click to view the error')
        if role == Qt.ItemDataRole.AccessibleTextRole and column == 1:
            return str(record.plan.output.path)
        if role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.AccessibleTextRole, Qt.ItemDataRole.ToolTipRole):
            return self._text(record, column)
        return None

    @staticmethod
    def _percent(record):
        # FFmpeg's last report comes shortly before its end.
        return 100.0 if record.status == TaskStatus.COMPLETED else record.progress.percent

    def _text(self, record, column):
        if column == 0:
            codecs = ', '.join(s.profile.encoder for s in record.plan.streams)
            return f'{record.plan.media.path.name} · {t(record.plan.operation.value.title()).lower()} · {codecs}'
        if column == 1:
            # The folder is in the tooltip: a full path would leave no room for the name.
            return record.plan.output.path.name
        if column == 2:
            return t('Cancelling' if record.cancel_requested and record.status not in TERMINAL else record.status.value)
        if column == 3:
            percent = self._percent(record)
            shown = None if percent is None else '100%' if percent == 100 else f'{percent:.1f}%'
            if record.status not in TERMINAL and record.stage:
                stage = (t('Pass {index}/{count}', index=record.pass_index, count=record.pass_count)
                         if record.pass_count > 1 and record.stage == 'Encoding' else t(record.stage))
                return f'{stage} · {shown}' if shown else stage
            return shown or t('Unknown')
        if column == 4:
            speed = record.progress.speed
            return f'{speed:.2f}×' if speed is not None else t('Unknown')
        elapsed = record.elapsed
        return t('{n} s', n=f'{elapsed:.1f}') if elapsed is not None and elapsed < 60 else duration_text(elapsed)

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
        status = index.data(QueueModel.STATUS_ROLE)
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
