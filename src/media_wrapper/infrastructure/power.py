"""Keep the computer awake while media is processed, and only then."""
import ctypes
import shutil
import subprocess
import sys

from media_wrapper.infrastructure.process_environment import external_environment

_ES_CONTINUOUS = 0x80000000
_ES_SYSTEM_REQUIRED = 0x00000001


class SleepInhibitor:
    """Best effort: a refused request never prevents processing. The display may still turn off.

    Windows ties the request to the calling thread, so use one instance on the GUI
    thread. On Linux systemd-logind holds the lock while the helper's standard input
    stays open; it is therefore released even if the application is killed.
    """

    def __init__(self):
        self.active = False
        self._helper = None

    def acquire(self):
        if self.active:
            return
        if sys.platform == 'win32':
            self.active = bool(ctypes.windll.kernel32.SetThreadExecutionState(_ES_CONTINUOUS | _ES_SYSTEM_REQUIRED))
        elif sys.platform.startswith('linux') and (program := shutil.which('systemd-inhibit')):
            try:
                self._helper = subprocess.Popen(
                    [program, '--what=sleep:idle', '--who=MediaWrapper', '--why=Processing media', '--mode=block', 'cat'],
                    stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=external_environment())
            except OSError:
                return
            self.active = True

    def release(self):
        if not self.active:
            return
        self.active = False
        if sys.platform == 'win32':
            ctypes.windll.kernel32.SetThreadExecutionState(_ES_CONTINUOUS)
        elif self._helper is not None:
            helper, self._helper = self._helper, None
            try:
                helper.communicate(timeout=2)
            except (OSError, subprocess.TimeoutExpired):
                helper.kill()
                helper.wait()
