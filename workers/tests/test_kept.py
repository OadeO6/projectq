"""A process that is kept, loaded and asked, whatever engine it is: here a few lines of Python."""

import logging
import os
import sys
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event, Timer

import pytest
from projectq_workers import kept, node
from projectq_workers.attempt import Stopped
from projectq_workers.fault import Fault
from projectq_workers.kept import Kept, given_up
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


def until(so: Callable[[], bool]) -> None:
    end = time.monotonic() + 120
    while not so():
        assert time.monotonic() < end
        time.sleep(0.05)


def test_two_at_once_get_each_their_own_answer(keep: Keep) -> None:
    echo = keep(ECHO, 600)
    with ThreadPoolExecutor(4) as pool:
        answers = list(pool.map(lambda n: echo.ask({"n": n}, Event())["n"], range(40), timeout=120))
    assert answers == list(range(40))


def test_the_log_tells_one_that_is_slow_from_one_that_hangs(keep: Keep, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, "projectq_workers")
    loads = "import json, sys, time\nwhile time.process_time() < 0.5: pass\n"  # which is not the answer's time
    ready = loads + 'print(json.dumps({"ready": True}), flush=True)\nsys.stdin.readline()\n'
    took_and_worked = {}
    for name, does in (("works", "while True: pass"), ("hangs", "time.sleep(600)")):
        one, stop = keep(ready + does, 600), Event()
        until(one.loaded)
        Timer(4, stop.set).start()
        with pytest.raises(Stopped):
            one.ask({}, stop)
        [said] = [r.__dict__ for r in caplog.records if r.message == "an engine is stopped"]
        took_and_worked[name] = said["took"], said["worked"]
        caplog.clear()
    assert all(took >= 1000 for took, _ in took_and_worked.values()), "in milliseconds"
    assert took_and_worked["works"][1] > 200 > took_and_worked["hangs"][1], took_and_worked


def test_it_is_given_up_a_while_after_it_went_and_not_after_somebody_began_to_wait(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    went = 1800.0
    monkeypatch.setattr(time, "monotonic", lambda: went + kept.GONE + kept.LONGER + off)
    off = -1
    assert not given_up(went) and not given_up(None)
    off = 1
    assert given_up(went) and not given_up(None), "one that still loads is waited for"


def test_all_who_wait_for_one_that_hangs_are_given_back_together(keep: Keep, monkeypatch: pytest.MonkeyPatch) -> None:
    """However late they came: else each would hold up the end of their worker with a wait of its own."""
    monkeypatch.setattr(kept, "GONE", 8)
    monkeypatch.setattr(kept, "LONGER", 0)
    hangs = keep(HANGS, 0.5)

    def given_back(late: int) -> float:
        time.sleep(late)
        with pytest.raises(Fault, match="does not load") as fault:
            hangs.ask({}, Event())
        assert fault.value.retryable
        return time.monotonic()

    with ThreadPoolExecutor(3) as pool:
        times = sorted(pool.map(given_back, (0, 3, 6), timeout=120))
    assert times[-1] - times[0] < 2.5


def test_since_when_it_is_gone(keep: Keep) -> None:
    """The third load that fails makes it gone, and it stays so while it tries again. One that loads ends that."""
    begun = time.monotonic()
    fails = keep("import os; os._exit(1)", 600)
    until(lambda: fails.gone_since() is not None)
    since = fails.gone_since()
    assert since is not None and since > begun + 2, "after the pauses between three loads"
    until(lambda: fails._failed > kept.FAILED)
    assert fails.gone_since() == since
    assert keep(ECHO, 600).gone_since() is None


def test_one_that_was_loaded_is_not_gone_when_it_is_stopped(keep: Keep) -> None:
    """However long ago it was started: a new one is there in a moment, and whoever waits for it waits."""
    long_ago = keep(ECHO, 1)
    until(long_ago.loaded)
    time.sleep(1.1)
    long_ago._ready.clear()  # as after a cancel, before its thread has seen the end
    assert long_ago.gone_since() is None


def test_one_that_loads_in_the_end_is_not_gone_any_more(keep: Keep, tmp_path: Path) -> None:
    fails = "import os, pathlib\ntried = pathlib.Path('tried')\nn = len(tried.read_text()) if tried.exists() else 0\n"
    fails += "tried.write_text('x' * (n + 1))\nif n < 3: os._exit(1)\n"
    late = keep(fails + ECHO, 600)
    until(lambda: late.gone_since() is not None)
    until(late.loaded)
    late._ready.clear()
    assert late.gone_since() is None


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
