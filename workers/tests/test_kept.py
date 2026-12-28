"""A process that is kept, loaded and asked, whatever engine it is: here a few lines of Python."""

import logging
import os
import sys
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event

import pytest
from projectq_workers import kept, node
from projectq_workers.fault import Fault
from projectq_workers.kept import Kept, Patience
from projectq_workers.processes import begin

HANGS = "import time; time.sleep(600)"
ECHO = """
import json, sys, time
print(json.dumps({"ready": True}), flush=True)
for line in sys.stdin:
    time.sleep(0.02)
    print(line, flush=True)
"""


@pytest.fixture
def keep(tmp_path: Path) -> Callable[[str, float], Kept]:
    def made(program: str, loading: float) -> Kept:
        environment = {"PATH": os.environ["PATH"]}
        start = lambda: begin([sys.executable, "-c", program], environment, tmp_path)  # noqa: E731
        return Kept("it", start, lambda said: "ready" in said, loading)

    return made


Keep = Callable[[str, float], Kept]


def test_two_at_once_get_each_their_own_answer(keep: Keep) -> None:
    echo = keep(ECHO, 600)
    with ThreadPoolExecutor(4) as pool:
        answers = list(pool.map(lambda n: echo.ask({"n": n}, Event())["n"], range(40), timeout=120))
    assert answers == list(range(40))


def test_the_wait_is_counted_from_when_no_engine_is_expected_any_more(monkeypatch: pytest.MonkeyPatch) -> None:
    """Whoever has waited for a slow one already is given back only when its worker has stopped taking work."""
    now, gone = [0.0], [False]
    monkeypatch.setattr(time, "monotonic", lambda: now[0])
    waiting = Patience(lambda: gone[0])

    def over(at: float, is_gone: bool) -> bool:
        now[0], gone[0] = at, is_gone
        return waiting.is_over()

    assert not over(0, False) and not over(1800, False) and not over(1801, True)
    assert not over(1801 + kept.GONE + 30, True) and over(1801 + kept.GONE + 61, True)
    assert not over(3000, False) and not over(3001, True), "it came back in between"


def test_all_who_wait_for_one_that_hangs_are_given_back_together(keep: Keep, monkeypatch: pytest.MonkeyPatch) -> None:
    """One after the other, each with a wait of its own, they would keep their worker from ending for much longer."""
    monkeypatch.setattr(kept, "GONE", 4)
    monkeypatch.setattr(kept, "LONGER", 0)
    hangs = keep(HANGS, 0.5)

    def given_back(_: int) -> float:
        with pytest.raises(Fault, match="does not load") as fault:
            hangs.ask({}, Event())
        assert fault.value.retryable
        return time.monotonic()

    with ThreadPoolExecutor(3) as pool:
        times = sorted(pool.map(given_back, range(3), timeout=120))
    assert times[-1] - times[0] < 3


def test_a_worker_whose_engine_never_loads_ends_and_says_why(
    keep: Keep, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Before it has taken any work: nobody would notice one that only stays there."""
    monkeypatch.setattr(kept, "GONE", 0.5)
    monkeypatch.setattr(kept, "LONGER", 0)
    caplog.set_level(logging.ERROR, "projectq_workers")
    node.wait_for({"echo": keep(ECHO, 600)})
    with pytest.raises(SystemExit) as ended:
        node.wait_for({"echo": keep(ECHO, 600), "renderer": keep(HANGS, 0.5)})
    assert ended.value.code == 1 and [r.__dict__["why"] for r in caplog.records] == ["renderer does not load"]
