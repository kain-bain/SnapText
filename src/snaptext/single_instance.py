"""Single-instance guard backed by a Qt local socket."""

from __future__ import annotations

import os

from PySide6.QtCore import QObject, Signal
from PySide6.QtNetwork import QLocalServer, QLocalSocket

DEFAULT_SERVER_PREFIX = "SnapText-single-instance"


def default_server_name() -> str:
    user = os.environ.get("USERNAME") or os.environ.get("USER") or "user"
    return f"{DEFAULT_SERVER_PREFIX}-{user}"


class SingleInstanceGuard(QObject):
    """Ensures only one SnapText process runs per user.

    Call :meth:`try_start`. It returns ``True`` for the first instance (which
    then owns a local server) and ``False`` for later instances after notifying
    the running one, which emits :attr:`activated`.
    """

    activated = Signal()

    def __init__(self, name: str | None = None, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._name = name or default_server_name()
        self._server: QLocalServer | None = None

    @property
    def name(self) -> str:
        return self._name

    def try_start(self) -> bool:
        probe = QLocalSocket()
        probe.connectToServer(self._name)
        if probe.waitForConnected(250):
            probe.write(b"activate")
            probe.waitForBytesWritten(250)
            probe.disconnectFromServer()
            return False

        QLocalServer.removeServer(self._name)  # clear a stale socket/pipe
        server = QLocalServer(self)
        server.newConnection.connect(self._on_new_connection)
        if not server.listen(self._name):
            server.deleteLater()
            raise RuntimeError(f"could not start single-instance server: {server.errorString()}")
        self._server = server
        return True

    def _on_new_connection(self) -> None:
        if self._server is None:
            return
        while self._server.hasPendingConnections():
            connection = self._server.nextPendingConnection()
            if connection is None:
                continue
            connection.waitForReadyRead(100)
            connection.readAll()
            connection.disconnectFromServer()
            connection.deleteLater()
        self.activated.emit()

    def close(self) -> None:
        if self._server is not None:
            self._server.close()
            self._server.deleteLater()
            self._server = None
        QLocalServer.removeServer(self._name)
