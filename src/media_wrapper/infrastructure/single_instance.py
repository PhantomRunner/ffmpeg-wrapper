"""Hand files opened from the desktop to the window that is already running."""
import hashlib
import json
import os
import sys
from pathlib import Path

from PySide6.QtCore import QDeadlineTimer, QObject, Signal
from PySide6.QtNetwork import QLocalServer, QLocalSocket

_LIMIT = 1_048_576


def server_name(data_dir: Path) -> str:
    """One window per user and data folder: two windows cannot share one stored queue."""
    # A user name can be missing, for example in a container; Windows profiles differ by their folder.
    user = os.getuid() if hasattr(os, 'getuid') else ''
    identity = f'{user}\n{data_dir.absolute()}'
    return 'MediaWrapper-' + hashlib.sha256(identity.encode('utf-8')).hexdigest()[:16]


def file_arguments(arguments: list[str]) -> tuple[str, ...]:
    return tuple(str(Path(value).absolute()) for value in arguments if value and not value.startswith('-'))


def send_to_running(name: str, paths: tuple[str, ...], timeout: int = 1000) -> bool:
    socket = QLocalSocket()
    socket.connectToServer(name)
    if not socket.waitForConnected(timeout):
        return False
    if sys.platform == 'win32':
        import ctypes
        # Windows lets only the foreground process (this one) pass the focus on.
        ctypes.windll.user32.AllowSetForegroundWindow(-1)
    socket.write(json.dumps(list(paths)).encode('utf-8') + b'\n')
    # The answer can arrive during any wait, and waitForReadyRead reports only what is new: look at the data.
    deadline = QDeadlineTimer(timeout)
    while not socket.canReadLine() and socket.waitForReadyRead(max(0, deadline.remainingTime())):
        pass
    delivered = socket.canReadLine()
    socket.disconnectFromServer()
    return delivered


class InstanceServer(QObject):
    """Receive paths from later launches; an empty tuple means only show the window."""
    opened = Signal(object)

    def __init__(self, name: str, parent=None):
        super().__init__(parent)
        self.server = QLocalServer(self)
        self.server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        self.server.newConnection.connect(self._accept)
        self.listening = self.server.listen(name)
        if not self.listening:
            # A crash leaves a stale Unix socket. Nobody answered on it before this call.
            QLocalServer.removeServer(name)
            self.listening = self.server.listen(name)

    def _accept(self):
        while (socket := self.server.nextPendingConnection()) is not None:
            socket.readyRead.connect(lambda socket=socket: self._read(socket))
            socket.disconnected.connect(socket.deleteLater)
            self._read(socket)

    def _read(self, socket):
        if socket.bytesAvailable() > _LIMIT:
            socket.abort()
            return
        if not socket.canReadLine():
            return
        try:
            paths = json.loads(bytes(socket.readLine()).decode('utf-8'))
        except ValueError:
            socket.abort()
            return
        if not isinstance(paths, list) or not all(isinstance(path, str) for path in paths):
            socket.abort()
            return
        socket.write(b'ok\n')
        socket.flush()
        self.opened.emit(tuple(paths))

    def close(self):
        self.server.close()
