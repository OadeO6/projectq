"""A line that can be cut, between a program and the address that it talks to."""

import socket
from collections.abc import Iterator
from contextlib import suppress
from threading import Event, Thread


class Line:
    """Everything goes through until it is cut. Then nothing is closed and nothing arrives, as when a cable is pulled:
    each side only notices the silence, and new connections get no answer. What was on its way arrives once it is
    mended."""

    def __init__(self, to: str) -> None:
        """to: host:port."""
        host, _, port = to.rpartition(":")
        self._to = (host, int(port))
        self._whole = Event()
        self._listener = socket.create_server(("127.0.0.1", 0))
        self.address = f"127.0.0.1:{self._listener.getsockname()[1]}"
        self.mend()
        Thread(target=self._listen, daemon=True).start()

    def cut(self) -> None:
        self._whole.clear()

    def mend(self) -> None:
        self._whole.set()

    def end(self) -> None:
        with suppress(OSError):
            self._listener.shutdown(socket.SHUT_RDWR)  # close() alone does not wake whoever waits in accept()
        self._listener.close()
        self.mend()

    def _listen(self) -> None:
        for near in self._accepted():
            Thread(target=self._connect, args=(near,), daemon=True).start()

    def _accepted(self) -> Iterator[socket.socket]:
        with suppress(OSError):  # it has ended
            while True:
                yield self._listener.accept()[0]

    def _connect(self, near: socket.socket) -> None:
        with near, suppress(OSError):
            self._whole.wait()
            with socket.create_connection(self._to) as far:
                back = Thread(target=self._carry, args=(far, near), daemon=True)
                back.start()
                self._carry(near, far)
                back.join()

    def _carry(self, source: socket.socket, to: socket.socket) -> None:
        with suppress(OSError):
            while said := source.recv(65536):
                self._whole.wait()
                to.sendall(said)
            self._whole.wait()
        with suppress(OSError):
            to.shutdown(socket.SHUT_WR)  # the other direction may have more to say
