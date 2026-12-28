import socket
from threading import Thread

import pytest

from tests.line import Line


def test_a_line_that_is_cut_is_silent_and_loses_nothing() -> None:
    """The drills with a cut network stand on this."""
    with socket.create_server(("127.0.0.1", 0)) as server:

        def echo() -> None:
            for _ in range(2):
                one = server.accept()[0]
                with one:
                    while said := one.recv(100):
                        one.sendall(said)

        answering = Thread(target=echo)
        answering.start()
        line = Line(f"127.0.0.1:{server.getsockname()[1]}")
        host, port = line.address.split(":")
        with socket.create_connection((host, int(port)), 60) as old:
            old.sendall(b"1")
            assert old.recv(1) == b"1"
            line.cut()
            old.sendall(b"2")
            old.settimeout(0.5)
            with pytest.raises(TimeoutError):
                old.recv(1)
            new = socket.create_connection((host, int(port)), 60)  # taken by the system, and nobody answers
            new.sendall(b"3")
            line.mend()
            old.settimeout(60)
            assert old.recv(1) == b"2", "what was on its way arrives"
        with new:
            assert new.recv(1) == b"3"
        answering.join(60)
        line.end()
        with pytest.raises(OSError):
            socket.create_connection((host, int(port)), 1)
