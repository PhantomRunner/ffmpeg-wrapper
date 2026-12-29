"""Workstation design tokens in Qt logical pixels (not physical screen pixels).

A palette is a hue. Every palette goes through the same steps of lightness, so all of them
read equally well. The colors that mean something, such as a success, are the same in each.
"""
import math
from functools import lru_cache
from types import MappingProxyType

from media_wrapper.domain.workbench_preferences import DEFAULT_PALETTE

SHADES = ('light', 'dark', 'black')
# Hue and the chroma of the accent in the light and in the dark shades (OKLCH).
_PALETTES = {
    'blood': (25, 0.175, 0.140),
    'petrol': (205, 0.080, 0.095),
    'ocean': (255, 0.130, 0.105),
    'forest': (132, 0.095, 0.120),
    'amber': (62, 0.100, 0.125),
    'rose': (345, 0.140, 0.115),
    'graphite': (250, 0.000, 0.000),
}
# Lightness and chroma of the surfaces and texts. A black window saves power on an OLED screen.
_NEUTRALS = {
    'light': {'background': (0.981, 0.004), 'panel': (1.0, 0.0), 'control': (0.955, 0.007), 'hover': (0.922, 0.013),
              'border': (0.650, 0.018), 'text': (0.250, 0.012), 'secondary': (0.432, 0.016), 'subtle': (0.969, 0.005),
              'selection': (0.920, 0.034)},
    'dark': {'background': (0.224, 0.007), 'panel': (0.258, 0.007), 'control': (0.288, 0.009), 'hover': (0.341, 0.012),
             'border': (0.445, 0.016), 'text': (0.961, 0.005), 'secondary': (0.818, 0.012), 'subtle': (0.246, 0.007),
             'selection': (0.372, 0.040)},
    'black': {'background': (0.0, 0.0), 'panel': (0.165, 0.005), 'control': (0.225, 0.008), 'hover': (0.290, 0.011),
              'border': (0.430, 0.016), 'text': (0.961, 0.005), 'secondary': (0.818, 0.012), 'subtle': (0.140, 0.005),
              'selection': (0.330, 0.040)},
}
# The accent is for text, lines and icons; the fill is for the main button and what is switched on.
_ACCENTS = {'light': {'accent': 0.440, 'fill': 0.440, 'fill_hover': 0.395, 'fill_pressed': 0.340},
            'dark': {'accent': 0.800, 'fill': 0.800, 'fill_hover': 0.855, 'fill_pressed': 0.730}}
_MEANINGS = {
    'light': {'success': '#21673F', 'error': '#9E293B', 'processing': '#1F5198', 'warning': '#755000',
              'on_fill': '#FFFFFF', 'success_surface': '#E4F2E9', 'error_surface': '#F9E7E9'},
    'dark': {'success': '#78D5A0', 'error': '#FF9D9F', 'processing': '#A6CAFF', 'warning': '#F6CB6A',
             'on_fill': '#0B1214', 'success_surface': '#273E32', 'error_surface': '#4B2D32'},
}
# A deep red is too dark for text on a dark window, so only the fills have it. An error next to it is orange.
_BLOOD = {
    'light': {'accent': (0.420, 0.175, 25), 'fill': (0.460, 0.190, 25), 'fill_hover': (0.410, 0.170, 25), 'fill_pressed': (0.355, 0.150, 25),
              'selection': (0.915, 0.045, 20), 'error': (0.450, 0.120, 48), 'error_surface': (0.943, 0.028, 55)},
    'dark': {'accent': (0.785, 0.125, 25), 'fill': (0.542, 0.205, 26), 'fill_hover': (0.572, 0.210, 26), 'fill_pressed': (0.460, 0.185, 26),
             'selection': (0.335, 0.085, 22), 'error': (0.790, 0.140, 55), 'error_surface': (0.336, 0.050, 55)},
}


def _color(lightness, chroma, hue):
    """OKLCH to sRGB. A color that a screen cannot show loses chroma, never lightness."""
    while True:
        a, b = chroma * math.cos(math.radians(hue)), chroma * math.sin(math.radians(hue))
        long, medium, short = ((lightness + x * a + y * b) ** 3 for x, y in (
            (0.3963377774, 0.2158037573), (-0.1055613458, -0.0638541728), (-0.0894841775, -1.2914855480)))
        linear = (4.0767416621 * long - 3.3077115913 * medium + 0.2309699292 * short,
                  -1.2684380046 * long + 2.6097574011 * medium - 0.3413193965 * short,
                  -0.0041960863 * long - 0.7034186147 * medium + 1.7076147010 * short)
        if chroma <= 0 or all(-0.0001 <= value <= 1.0001 for value in linear):
            break
        chroma = max(0.0, chroma - 0.002)
    channels = (12.92 * value if value <= 0.0031308 else 1.055 * value ** (1 / 2.4) - 0.055
                for value in (min(1.0, max(0.0, value)) for value in linear))
    return '#' + ''.join(f'{round(value * 255):02X}' for value in channels)


@lru_cache(maxsize=len(_PALETTES) * len(SHADES))
def palette_colors(palette, shade):
    hue, light, dark = _PALETTES[palette]
    kind, chroma = ('light', light) if shade == 'light' else ('dark', dark)
    tint = 1 if chroma else 0
    colors = {name: _color(value, amount * tint, hue) for name, (value, amount) in _NEUTRALS[shade].items()}
    colors.update((name, _color(value, chroma, hue)) for name, value in _ACCENTS[kind].items())
    colors.update(_MEANINGS[kind])
    if palette == 'blood':
        colors.update((name, _color(*value)) for name, value in _BLOOD[kind].items())
        colors['on_fill'] = '#FFFFFF'
    return MappingProxyType(colors)


COLORS = palette_colors(DEFAULT_PALETTE, 'dark')
BODY_SIZE = 13
CONTROL_HEIGHT = 32
SPACING = 8
PADDING = 12
RADIUS = 5
