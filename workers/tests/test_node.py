"""How a worker notices that Hatchet does not know it any more, and that it does not mistake an outage for it."""

import os
import signal
from threading import Event, Thread

import pytest
from projectq_workers import node


@pytest.mark.parametrize(
    ("connected", "there", "ends"),
    [(False, True, True), (False, False, False), (True, True, False), ("sometimes", True, False)],
)
def test_it_ends_only_when_hatchet_is_there_and_does_not_know_it(
    monkeypatch: pytest.MonkeyPatch, connected: bool | str, there: bool, ends: bool
) -> None:
    monkeypatch.setattr(node, "LOST", 0.6)
    ended, lost, asked = Event(), Event(), iter(range(10_000))
    monkeypatch.setattr(os, "kill", lambda pid, how: ended.set() if (pid, how) == (os.getpid(), signal.SIGTERM) else 0)

    def is_connected() -> bool:  # sometimes: a connection that comes and goes
        return next(asked) % 5 == 0 if connected == "sometimes" else bool(connected)

    watch = Thread(target=node.end_when_lost, args=(is_connected, lambda: there, lost))
    watch.start()
    assert ended.wait(2) == ends == lost.is_set()
    lost.set()
    watch.join(5)
    assert not watch.is_alive()


def test_nobody_answers() -> None:
    port = node._free_port()
    assert not node.connected(port) and not node.answers("127.0.0.1", port)
