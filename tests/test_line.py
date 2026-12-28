import socket
import socketserver
from threading import Thread

import pytest

from tests.line import Line


class Echo(socketserver.BaseRequestHandler):
    def handle(self) -> None:
        while said := self.request.recv(100):
            self.request.sendall(said)


def to(line: Line) -> socket.socket:
    host, port = line.address.split(":")
    return socket.create_connection((host, int(port)), 60)


def test_a_line_that_is_cut_is_silent_and_loses_nothing() -> None:
    """The drills with a cut network stand on this."""
    with socketserver.ThreadingTCPServer(("127.0.0.1", 0), Echo) as server:
        server.daemon_threads = True
        Thread(target=server.serve_forever, daemon=True).start()
        line, whole = (Line(f"127.0.0.1:{server.server_address[1]}") for _ in range(2))
        with to(line) as old, to(whole) as beside:
            old.sendall(b"1")
            assert old.recv(1) == b"1"
            line.cut()
            old.sendall(b"2")
            new = to(line)  # taken by the system, and nobody answers
            new.sendall(b"3")
            for _ in range(20):  # as long as others are answered in, however slow the server is
                beside.sendall(b"x")
                assert beside.recv(1) == b"x"
            for silent in (old, new):
                silent.setblocking(False)
                with pytest.raises(BlockingIOError):
                    silent.recv(1)
                silent.settimeout(60)
            line.mend()
            assert old.recv(1) == b"2" and new.recv(1) == b"3", "what was on its way arrives"
            new.close()
        for one in (line, whole):
            one.end()
        with pytest.raises(OSError):
            to(line)
        server.shutdown()
