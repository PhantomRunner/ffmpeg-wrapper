"""R2 presentation contracts; backend workflow regressions remain in the full suite."""
import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLineEdit, QVBoxLayout, QWidget

from media_wrapper.ui.theme import apply_theme, stylesheet
from media_wrapper.ui.theme.tokens import COLORS
from media_wrapper.ui.widgets.controls import (
    ActionButton,
    FieldRow,
    PanelHeader,
)


@pytest.fixture
def app():
    return QApplication.instance() or QApplication([])


def test_packaged_theme_resource_and_scoped_application(app):
    window, other = QWidget(), QWidget()
    before = app.styleSheet()
    apply_theme(window)
    assert window.styleSheet() == stylesheet() and other.styleSheet() == ''
    assert app.styleSheet() == before
    assert '$' not in stylesheet()
    assert 'check.svg' in stylesheet()
    for state in (':hover', ':focus', ':disabled', '[validation="error"]'):
        assert state in stylesheet()
    window.close()
    other.close()


def test_controls_keep_keyboard_focus_and_names(app):
    window = QWidget()
    layout = QVBoxLayout(window)
    header = PanelHeader('Output', 'Choose a new destination.')
    field = QLineEdit()
    row = FieldRow('&Destination', field)
    action = ActionButton('Add to queue', primary=True)
    for widget in (header, row, action):
        layout.addWidget(widget)
    apply_theme(window)
    window.show()
    window.activateWindow()
    field.setFocus()
    app.processEvents()
    assert row.label.buddy() is field and field.accessibleName() == 'Destination'
    QTest.keyClick(field, Qt.Key.Key_Tab)
    assert action.hasFocus()
    clicked = []
    action.clicked.connect(lambda: clicked.append(True))
    QTest.keyClick(action, Qt.Key.Key_Space)
    assert clicked == [True]
    action.setEnabled(False)
    QTest.keyClick(action, Qt.Key.Key_Space)
    assert clicked == [True]
    window.close()


def luminance(color):
    values = [int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    linear = [v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4 for v in values]
    return sum(v * coefficient for v, coefficient in zip(linear, (0.2126, 0.7152, 0.0722), strict=True))


@pytest.mark.parametrize('foreground,background', [('text', 'background'), ('text', 'panel'), ('text', 'control'),
                                                  ('secondary', 'panel'), ('secondary', 'control'),
                                                  ('on_accent', 'accent'), ('error', 'panel')])
def test_normal_text_token_contrast(foreground, background):
    light, dark = sorted([luminance(COLORS[foreground]), luminance(COLORS[background])], reverse=True)
    assert (light + 0.05) / (dark + 0.05) >= 4.5
