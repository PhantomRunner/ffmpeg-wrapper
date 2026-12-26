"""Lists of choices stay readable and reachable."""
import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QVBoxLayout, QWidget

from media_wrapper.ui.theme import apply_theme
from media_wrapper.ui.widgets.combo_box import ReadableComboBox


@pytest.fixture
def app():
    return QApplication.instance() or QApplication([])


def test_popup_content_geometry_tooltips_and_keyboard(app):
    window = QWidget()
    layout = QVBoxLayout(window)
    combo = ReadableComboBox()
    layout.addWidget(combo)
    combo.addItems(['Short', 'A substantially longer container and codec description'])
    combo.setFixedWidth(140)
    apply_theme(window)
    window.show()
    app.processEvents()
    combo.showPopup()
    app.processEvents()
    view = combo.view()
    assert view.isVisible()
    # On a small logical screen at high DPI, overflow must stay reachable by scrolling.
    assert view.viewport().width() + view.horizontalScrollBar().maximum() >= view.sizeHintForColumn(0)
    assert view.visualRect(combo.model().index(1, 0)).height() >= combo.fontMetrics().height()
    assert combo.itemData(1, Qt.ItemDataRole.ToolTipRole) == combo.itemText(1)
    assert combo.screen().availableGeometry().contains(view.window().geometry())
    QTest.keyClick(view, Qt.Key.Key_Down)
    QTest.keyClick(view, Qt.Key.Key_Return)
    assert combo.currentIndex() == 1
    combo.addItem('Very long dynamic label ' * 30)
    combo.showPopup()
    app.processEvents()
    assert combo.screen().availableGeometry().contains(view.window().geometry())
    assert combo.itemData(2, Qt.ItemDataRole.ToolTipRole) == combo.itemText(2)
    assert view.horizontalScrollBar().maximum() > 0
    combo.hidePopup()
    window.close()
