"""Accessible, behavior-free workstation controls; no application services."""
from typing import ClassVar

from PySide6.QtCore import QEvent, QSize, Qt
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from media_wrapper.i18n import t
from media_wrapper.ui.theme import theme_colors
from media_wrapper.ui.theme.icons import icon
from media_wrapper.ui.theme.tokens import SPACING


class PanelHeader(QWidget):
    def __init__(self, title: str, description: str = '', parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setProperty('role', 'panelHeader')
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, SPACING)
        layout.setSpacing(5)
        self.title = QLabel(title)
        self.title.setProperty('role', 'panelTitle')
        self.title.setWordWrap(True)
        self.description = QLabel(description)
        self.description.setProperty('role', 'secondary')
        self.description.setWordWrap(True)
        self.description.setVisible(bool(description))
        layout.addWidget(self.title)
        layout.addWidget(self.description)
        self.setAccessibleName(title)


class ActionButton(QPushButton):
    ICONS: ClassVar[tuple[tuple[tuple[str, ...], str], ...]] = (
        (('cancel',), 'close'),
        (('add to queue', 'queue selected'), 'queue'),
        (('retry', 'scan', 'detect'), 'refresh'),
        (('reset layout',), 'layout'),
        (('add files',), 'plus'),
        (('import', 'load queue'), 'upload'),
        (('export', 'save'), 'download'),
        (('browse', 'choose output', 'open output', 'select bundled'), 'folder'),
        (('inspect',), 'search'),
        (('clear',), 'trash'),
        (('validate', 'apply'), 'check'),
        (('run', 'start', 'play'), 'play'),
    )

    def __init__(self, text: str, parent: QWidget | None = None, *, primary: bool = False) -> None:
        super().__init__(text, parent)
        self._icon_name = next((name for prefixes, name in self.ICONS
                                if text.lower().startswith(prefixes)), '')
        self.setProperty('variant', 'primary' if primary else 'secondary')
        self.setAccessibleName(text.replace('…', ''))
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setIconSize(QSize(16, 16))
        self._refresh_icon()

    def setText(self, text: str) -> None:
        super().setText(t(text))

    def set_icon(self, name: str) -> None:
        """For texts whose wording, for example in another language, does not select an icon."""
        self._icon_name = name
        self._refresh_icon()

    def _refresh_icon(self) -> None:
        if self._icon_name:
            colors = theme_colors(self.window().property('themeResolved'))
            foreground = colors['on_accent'] if self.property('variant') == 'primary' else colors['text']
            self.setIcon(icon(self._icon_name, color=foreground))

    def event(self, event: QEvent) -> bool:
        result = super().event(event)
        if (hasattr(self, '_icon_name') and (event.type() in (QEvent.Type.PaletteChange, QEvent.Type.ParentChange)
                or event.type() == QEvent.Type.DynamicPropertyChange and event.propertyName() == b'variant')):
            self._refresh_icon()
        return result


class FieldRow(QWidget):
    def __init__(self, title: str, field: QWidget, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(SPACING)
        self.label = QLabel(title)
        self.label.setProperty('role', 'fieldLabel')
        self.label.setBuddy(field)
        self.label.setWordWrap(True)
        field.setAccessibleName(title.replace('&', ''))
        layout.addWidget(self.label)
        layout.addWidget(field, 1)
