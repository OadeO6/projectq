"""When a worker ends itself, to be started again: for a trouble that lasts, and never for one that passes."""

import os
import signal
from collections.abc import Callable
from pathlib import Path
from threading import Event, Thread

import pytest
from projectq_workers import control, node
from projectq_workers.node import Trouble

from tests.plane import Plane


def ends(monkeypatch: pytest.MonkeyPatch, *is_so: Callable[[], bool]) -> bool:
    monkeypatch.setattr(node, "LOOK", 0.05)
    killed, ended = Event(), Event()
    monkeypatch.setattr(os, "kill", lambda pid, how: killed.set() if (pid, how) == (os.getpid(), signal.SIGTERM) else 0)
    troubles = [Trouble("it", 0.6, one) for one in is_so]
    watch = Thread(target=node.end_in_trouble, args=(troubles, ended))
    watch.start()
    it_ended = killed.wait(2)
    assert it_ended == ended.is_set(), "whoever runs it is told that nobody asked for this"
    ended.set()
    watch.join(5)
    assert not watch.is_alive()
    return it_ended


def test_one_that_lasts(monkeypatch: pytest.MonkeyPatch) -> None:
    assert ends(monkeypatch, lambda: False, lambda: True)


def test_one_that_comes_and_goes(monkeypatch: pytest.MonkeyPatch) -> None:
    asked = iter(range(10_000))
    assert not ends(monkeypatch, lambda: next(asked) % 5 != 0)


def test_no_work_is_taken_before_the_control_plane_knows_us(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A backend that is away, a key it does not know, another node's name, an address where somebody else answers."""
    monkeypatch.setattr(node, "LOOK", 0.05)
    plane = Plane(tmp_path)
    try:
        plane.fail, plane.code = [503, 401, 403, 404], "not_found"
        node.introduce(plane.control)
        assert not plane.fail and len(plane.said("start")) == 1
        plane.fail, plane.code = [404], "unknown_dispatch"
        node.introduce(plane.control)
        assert len(plane.said("start")) == 1, "it was known at once, without an order"
    finally:
        plane.close()


def test_a_worker_whose_key_is_gone_ends_and_one_whose_key_is_back_does_not(tmp_path: Path) -> None:
    """It is asked again each time: an idle worker says nothing by itself, and would never hear that it is known."""

    class Loaded:
        def loaded(self) -> bool:
            return True

        def gone_since(self) -> float | None:
            return None

    plane = Plane(tmp_path)
    try:
        trouble, engine = node.of_ours([plane.control], {"engine": Loaded()})
        assert "control plane" in trouble.what and trouble.lasts == node.LOST and not engine.is_so()
        assert not trouble.is_so() and not plane.said("start"), "nobody is asked while all is well"
        plane.control.unknown = True
        plane.fail, plane.code = [401, 503, 404], "unknown_dispatch"
        assert trouble.is_so()
        assert not trouble.is_so() and plane.control.unknown, "nobody answers: that says nothing"
        assert not trouble.is_so() and not plane.control.unknown and not plane.fail
    finally:
        plane.close()


def test_a_run_is_held_until_its_worker_has_stopped_taking_work() -> None:
    assert control._KNOWN_WITHIN >= node.LOST + 4 * node.LOOK


def test_nobody_answers() -> None:
    assert not node.connected(node._free_port())
