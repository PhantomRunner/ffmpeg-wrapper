"""One short, interruptible transition for the whole interface, and the choice to skip it."""
import configparser
import shutil
import subprocess
import sys
from functools import lru_cache
from pathlib import Path

from PySide6.QtCore import QEasingCurve, QStandardPaths, QVariantAnimation

# Measured in the Joi reference: about 170 ms, fastest at the start, no overshoot.
DURATION = 170
_preference = 'system'


def set_motion(preference: str) -> None:
    global _preference
    _preference = preference


def reduced_motion() -> bool:
    if _preference != 'system':
        return _preference == 'reduced'
    if sys.platform == 'win32':
        import ctypes
        enabled = ctypes.c_int(1)
        # SPI_GETCLIENTAREAANIMATION: Settings > Accessibility > Visual effects > Animation effects.
        ctypes.windll.user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(enabled), 0)
        return not enabled.value
    return _linux_reduced_motion()


@lru_cache(maxsize=1)
def _linux_reduced_motion() -> bool:
    folder = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.GenericConfigLocation)
    parser = configparser.ConfigParser(strict=False, interpolation=None)
    try:
        parser.read(Path(folder) / 'kdeglobals', encoding='utf-8')
        if parser.getfloat('KDE', 'AnimationDurationFactor', fallback=1.0) == 0:
            return True
    except (configparser.Error, OSError, ValueError):
        pass
    if (program := shutil.which('gsettings')) is None:
        return False
    try:
        result = subprocess.run([program, 'get', 'org.gnome.desktop.interface', 'enable-animations'],
                                capture_output=True, text=True, timeout=1, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return result.stdout.strip() == 'false'


class Transition(QVariantAnimation):
    """Move a number to a target. A new target continues from the current value, never from an end."""

    def __init__(self, parent, apply, value=0.0, *, duration=DURATION, curve=QEasingCurve.Type.OutCubic):
        super().__init__(parent)
        self.value, self.target, self._apply = value, value, apply
        self.setDuration(duration)
        self.setEasingCurve(curve)
        self.valueChanged.connect(self._step)

    def _step(self, value):
        self.value = value
        self._apply()

    def go(self, target, *, animate=True):
        animate = animate and not reduced_motion()
        if target == self.target and (self.value == target or animate and self.state() == QVariantAnimation.State.Running):
            return
        self.target = target
        self.stop()
        if not animate:
            self._step(target)
            return
        self.setStartValue(float(self.value))
        self.setEndValue(float(target))
        self.start()
