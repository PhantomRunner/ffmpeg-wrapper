"""R2 presentation contracts; backend workflow regressions remain in the full suite."""
import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLineEdit, QVBoxLayout, QWidget

from media_wrapper.domain.workbench_preferences import PALETTES, THEMES, WorkbenchPreferences
from media_wrapper.ui.theme import apply_theme, stylesheet, theme_colors
from media_wrapper.ui.theme.tokens import SHADES, palette_colors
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
    assert window.styleSheet() == stylesheet('blood-dark') == stylesheet() and other.styleSheet() == ''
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


def contrast(first, second):
    light, dark = sorted([luminance(first), luminance(second)], reverse=True)
    return (light + 0.05) / (dark + 0.05)


@pytest.mark.parametrize('shade', SHADES)
@pytest.mark.parametrize('palette', PALETTES)
def test_every_palette_is_readable(palette, shade):
    colors = palette_colors(palette, shade)
    weak = [(text, surface) for text in ('text', 'secondary', 'accent', 'success', 'error', 'warning', 'processing')
            for surface in ('background', 'panel', 'control', 'subtle', 'hover', 'selection')
            if contrast(colors[text], colors[surface]) < 4.5]
    weak += [('on_fill', name) for name in ('fill', 'fill_hover', 'fill_pressed')
             if contrast(colors['on_fill'], colors[name]) < 4.5]
    weak += [(name, f'{name}_surface') for name in ('success', 'error') if contrast(colors[name], colors[f'{name}_surface']) < 4.5]
    # A filled control without a border has to stand out from the page (WCAG 1.4.11).
    assert not weak and contrast(colors['fill'], colors['background']) >= 3


def test_palettes_differ_and_keep_the_meaning_of_colors():
    for shade in SHADES:
        palettes = [palette_colors(palette, shade) for palette in PALETTES]
        assert len({colors['accent'] for colors in palettes}) == len(PALETTES)
        for name in ('success', 'warning', 'processing'):
            assert len({colors[name] for colors in palettes}) == 1
        # Red means an error, so the red palette shows errors in another color.
        assert palette_colors('blood', shade)['error'] != palette_colors('petrol', shade)['error']
    assert palette_colors('ocean', 'black')['background'] == '#000000'
    assert theme_colors('dark') == theme_colors(None) == theme_colors('blood-dark')


def test_a_saved_palette_is_checked_and_older_settings_get_the_standard_one():
    stored = WorkbenchPreferences().to_dict()
    del stored['palette']
    assert WorkbenchPreferences.from_dict(stored).palette == 'blood'
    assert WorkbenchPreferences.from_dict(stored | {'palette': 'rose', 'theme': 'black'}).palette == 'rose'
    assert set(THEMES) - {'system'} == set(SHADES)
    for wrong in ({'palette': 'violet'}, {'theme': 'blue'}):
        with pytest.raises(ValueError, match='Invalid'):
            WorkbenchPreferences.from_dict(stored | wrong)
