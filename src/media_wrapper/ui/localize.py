"""Translate the fixed texts of an already built widget tree.

The detailed editor is constructed with English texts, which are also the keys of the
catalogue. Walking the finished tree keeps its construction code readable; texts that
change while the program runs go through ``t`` where they are produced.
"""
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QAbstractButton,
    QAbstractSpinBox,
    QComboBox,
    QGroupBox,
    QLabel,
    QLineEdit,
    QMessageBox,
    QTabBar,
    QTableWidget,
    QTextEdit,
    QWidget,
)

from media_wrapper.i18n import language, t


def _swap(read, write):
    text = read()
    if text and (translated := t(text)) != text:
        write(translated)


def _localize_items(combo):
    for row in range(combo.count()):
        # Without separate data the text itself is the value the code compares.
        if combo.itemData(row) is not None:
            _swap(lambda row=row: combo.itemText(row), lambda text, row=row: combo.setItemText(row, text))


def localize(root: QWidget) -> None:
    if language() == 'en':
        return
    for widget in (root, *root.findChildren(QWidget)):
        _swap(widget.toolTip, widget.setToolTip)
        _swap(widget.accessibleName, widget.setAccessibleName)
        _swap(widget.accessibleDescription, widget.setAccessibleDescription)
        _swap(widget.windowTitle, widget.setWindowTitle)
        if hasattr(widget, 'set_content'):
            continue  # Translates what it is given and keeps its own full text.
        if isinstance(widget, (QLabel, QAbstractButton, QMessageBox)):
            short = widget.text().replace('…', '')
            _swap(widget.text, widget.setText)
            if widget.accessibleName() == short != '':
                widget.setAccessibleName(widget.text().replace('…', ''))
        elif isinstance(widget, QGroupBox):
            _swap(widget.title, widget.setTitle)
        elif isinstance(widget, (QLineEdit, QTextEdit)):
            _swap(widget.placeholderText, widget.setPlaceholderText)
            if default := widget.property('defaultPlaceholder'):
                widget.setProperty('defaultPlaceholder', t(default))
        elif isinstance(widget, QAbstractSpinBox):
            _swap(widget.specialValueText, widget.setSpecialValueText)
            _swap(widget.suffix, widget.setSuffix)
        elif isinstance(widget, QComboBox):
            _localize_items(widget)
        elif isinstance(widget, QTabBar):
            for index in range(widget.count()):
                _swap(lambda index=index: widget.tabText(index), lambda text, index=index: widget.setTabText(index, text))
        elif isinstance(widget, QTableWidget):
            for column in range(widget.columnCount()):
                if header := widget.horizontalHeaderItem(column):
                    _swap(header.text, header.setText)
    for action in root.findChildren(QAction):
        _swap(action.text, action.setText)
