"""Complete studio styling, scoped to the application window and its dialogs."""
from functools import lru_cache
from importlib.resources import files
from string import Template

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFontDatabase, QPalette
from PySide6.QtWidgets import QApplication, QWidget

from media_wrapper.domain.workbench_preferences import DEFAULT_PALETTE
from media_wrapper.ui.theme.tokens import (
    BODY_SIZE,
    CONTROL_HEIGHT,
    PADDING,
    RADIUS,
    SHADES,
    SPACING,
    palette_colors,
)


def resolve_theme(mode: str) -> str:
    if mode in SHADES:
        return mode
    app = QApplication.instance()
    scheme = app.styleHints().colorScheme()
    if scheme == Qt.ColorScheme.Dark:
        return 'dark'
    if scheme == Qt.ColorScheme.Light:
        return 'light'
    return 'dark' if app.palette().color(QPalette.ColorRole.Window).lightness() < 128 else 'light'


def theme_colors(scheme: str | None):
    """``scheme`` is a shade such as ``dark``, or a palette and a shade: ``ocean-dark``."""
    palette, _, shade = (scheme or 'dark').rpartition('-')
    return palette_colors(palette or DEFAULT_PALETTE, shade)


@lru_cache(maxsize=4)
def stylesheet(scheme: str = 'dark') -> str:
    # Small packaged resource, loaded once; no media I/O or runtime style polling.
    source = files('media_wrapper').joinpath('resources', 'theme.qss').read_text(encoding='utf-8')
    resource = files('media_wrapper').joinpath('resources')
    colors, prefix = theme_colors(scheme), 'light-' if scheme.endswith('light') else ''
    # The check lies on the fill, which can be dark in a dark window too.
    check = 'light-check.svg' if colors['on_fill'] == '#FFFFFF' else 'check.svg'
    assets = {name: str(resource.joinpath(filename)).replace('\\', '/') for name, filename in (
        ('check_icon', check), ('minus_icon', prefix + 'minus.svg'),
        ('chevron_down', prefix + 'chevron-down.svg'), ('chevron_up', prefix + 'chevron-up.svg'),
        ('chevron_right', prefix + 'chevron-right.svg'), ('close_icon', prefix + 'close.svg'),
    )}
    return Template(source).substitute(**colors, **assets, body_size=BODY_SIZE,
                                       control_height=CONTROL_HEIGHT, spacing=SPACING,
                                       padding=PADDING, radius=RADIUS)


def apply_theme(window: QWidget, mode: str = 'dark', palette_name: str = DEFAULT_PALETTE) -> None:
    from media_wrapper.ui.theme.style import StudioStyle

    app = QApplication.instance()
    scheme = f'{palette_name}-{resolve_theme(mode)}'
    colors = theme_colors(scheme)
    window.setProperty('themeMode', mode)
    window.setProperty('themePalette', palette_name)
    window.setProperty('themeResolved', scheme)
    window.setProperty('themeStatusColors', {key: colors[key] for key in ('success', 'processing', 'warning', 'error')})
    # Widgets do not own their QStyle. Keep it alive until after Qt destroys
    # their children, including the short-lived static message boxes.
    if not hasattr(app, 'studio_style'):
        app.studio_style = StudioStyle()
        app.studio_style.setParent(app)
    # The same style again would polish every widget twice for one change of colors.
    if not window.property('studioStyle'):
        window.setStyle(app.studio_style)
        window.setProperty('studioStyle', True)
    font = QFontDatabase.systemFont(QFontDatabase.SystemFont.GeneralFont)
    font.setPointSizeF(max(font.pointSizeF(), BODY_SIZE * 72 / 96))
    window.setFont(font)
    palette = QPalette(window.palette())
    for role, color in ((QPalette.ColorRole.Window, 'background'), (QPalette.ColorRole.WindowText, 'text'),
                        (QPalette.ColorRole.Base, 'background'), (QPalette.ColorRole.AlternateBase, 'subtle'),
                        (QPalette.ColorRole.Text, 'text'), (QPalette.ColorRole.Button, 'control'),
                        (QPalette.ColorRole.ButtonText, 'text'), (QPalette.ColorRole.Highlight, 'selection'),
                        (QPalette.ColorRole.HighlightedText, 'text'),
                        (QPalette.ColorRole.ToolTipBase, 'control'), (QPalette.ColorRole.ToolTipText, 'text'),
                        (QPalette.ColorRole.PlaceholderText, 'secondary'),
                        (QPalette.ColorRole.Light, 'hover'), (QPalette.ColorRole.Midlight, 'control'),
                        (QPalette.ColorRole.Mid, 'border'), (QPalette.ColorRole.Dark, 'background'),
                        (QPalette.ColorRole.Shadow, 'background'), (QPalette.ColorRole.Link, 'accent'),
                        (QPalette.ColorRole.LinkVisited, 'processing'), (QPalette.ColorRole.BrightText, 'text')):
        palette.setColor(role, QColor(colors[color]))
    for role in (QPalette.ColorRole.Text, QPalette.ColorRole.ButtonText, QPalette.ColorRole.WindowText):
        palette.setColor(QPalette.ColorGroup.Disabled, role, QColor(colors['secondary']))
    window.setPalette(palette)
    window.setStyleSheet(stylesheet(scheme))
