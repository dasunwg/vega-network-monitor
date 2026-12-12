from __future__ import annotations

import ctypes
import sys

from PySide6.QtCore import QObject, Signal
from PySide6.QtNetwork import QLocalServer, QLocalSocket


class SingleInstanceGuard(QObject):
    """Prevents duplicate VEGA instances using QLocalServer and a Windows named mutex."""

    activate_requested = Signal()

    def __init__(
        self,
        server_name: str = "VEGA_Network_Monitor_SingleInstance_V1",
        mutex_name: str = "VEGANetworkMonitorMutex",
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self.server_name = server_name
        self.mutex_name = mutex_name
        self._server: QLocalServer | None = None
        self._win_mutex = None

    def acquire(self) -> bool:
        """Returns True if this is the primary instance, False if another instance is already running."""
        socket = QLocalSocket()
        socket.connectToServer(self.server_name)
        if socket.waitForConnected(300):
            socket.write(b"SHOW")
            socket.waitForBytesWritten(300)
            socket.disconnectFromServer()
            return False

        QLocalServer.removeServer(self.server_name)
        self._server = QLocalServer(self)
        self._server.newConnection.connect(self._on_new_connection)
        if not self._server.listen(self.server_name):
            return False

        if sys.platform == "win32":
            try:
                self._win_mutex = ctypes.windll.kernel32.CreateMutexW(None, False, self.mutex_name)
            except OSError:
                self._win_mutex = None
        return True

    def _on_new_connection(self) -> None:
        if not self._server:
            return
        conn = self._server.nextPendingConnection()
        if conn is None:
            return
        if conn.waitForReadyRead(300):
            data = bytes(conn.readAll())
            if b"SHOW" in data:
                self.activate_requested.emit()
        conn.disconnectFromServer()
        conn.deleteLater()

    def release(self) -> None:
        if self._server is not None:
            self._server.close()
            self._server = None
        if sys.platform == "win32" and self._win_mutex:
            try:
                ctypes.windll.kernel32.CloseHandle(self._win_mutex)
            except OSError:
                pass
            self._win_mutex = None
