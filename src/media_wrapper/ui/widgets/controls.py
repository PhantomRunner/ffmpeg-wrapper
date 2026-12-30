"""The button used on every page."""
from typing import ClassVar

from PySide6.QtCore import QEvent, QSize, Qt
from PySide6.QtWidgets import QPushButton, QWidget

from media_wrapper.i18n import t
from media_wrapper.ui.theme import theme_colors
from media_wrapper.ui.theme.icons import icon


class ActionButton(QPushButton):
    ICONS: ClassVar[dict[tuple[str, ...], str]] = {
        ('cancel',): 'close', ('add to queue',): 'queue', ('retry',): 'reset', ('add files',): 'plus', ('import',): 'import',
        ('export', 'save'): 'download', ('browse',): 'folder', ('inspect',): 'inspect', ('clear',): 'trash',
        ('validate', 'apply'): 'check', ('start',): 'play',
    }

    def __init__(self, text: str, parent: QWidget | None = None, *, primary: bool = False) -> None:
        super().__init__(text, parent)
        self._icon_name = next((name for prefixes, name in self.ICONS.items()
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
            foreground = colors['on_fill'] if self.property('variant') == 'primary' else colors['text']
            self.setIcon(icon(self._icon_name, color=foreground))

    def event(self, event: QEvent) -> bool:
        result = super().event(event)
        if (hasattr(self, '_icon_name') and (event.type() in (QEvent.Type.PaletteChange, QEvent.Type.ParentChange)
                or event.type() == QEvent.Type.DynamicPropertyChange and event.propertyName() == b'variant')):
            self._refresh_icon()
        return result
