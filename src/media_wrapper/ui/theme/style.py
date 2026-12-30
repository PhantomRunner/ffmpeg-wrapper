"""Platform-independent fallback rendering and matching dialog icons."""
from PySide6.QtGui import QPalette
from PySide6.QtWidgets import QProxyStyle, QStyle, QStyleFactory

from media_wrapper.ui.theme.icons import icon


# The arrows and views of the file dialog, and the buttons where the desktop asks for their icons.
_ICONS = {
    QStyle.StandardPixmap.SP_ArrowBack: 'chevron-left',
    QStyle.StandardPixmap.SP_ArrowForward: 'chevron-right',
    QStyle.StandardPixmap.SP_FileDialogToParent: 'import',
    QStyle.StandardPixmap.SP_FileDialogNewFolder: 'plus',
    QStyle.StandardPixmap.SP_FileDialogListView: 'queue',
    QStyle.StandardPixmap.SP_FileDialogDetailedView: 'queue',
    QStyle.StandardPixmap.SP_DialogOkButton: 'check',
    QStyle.StandardPixmap.SP_DialogCancelButton: 'close',
    QStyle.StandardPixmap.SP_DialogCloseButton: 'close',
}


class StudioStyle(QProxyStyle):
    def __init__(self) -> None:
        super().__init__(QStyleFactory.create('Fusion'))

    def standardIcon(self, standard_icon, option=None, widget=None):
        if name := _ICONS.get(standard_icon):
            color = widget.palette().color(QPalette.ColorRole.Text).name() if widget else None
            return icon(name, color=color)
        return super().standardIcon(standard_icon, option, widget)
