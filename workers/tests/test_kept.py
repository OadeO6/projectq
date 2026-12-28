"""A process that is kept, loaded and asked, whatever engine it is: here a few lines of Python."""

import logging
import os
import signal
import sys
import threading
import time
from collections.abc import Callable, Iterator
from functools import partial
from pathlib import Path
from threading import Event
from typing import Any

import pytest
from projectq_workers import kept, node
from projectq_workers.attempt import Stopped
from projectq_workers.fault import Fault
from projectq_workers.kept import Died, Kept, given_up
from projectq_workers.processes import begin

from tests.local import Started, beside

HANGS = "import time; time.sleep(600)"
ECHO = """
import json, sys, time
print(json.dumps({"ready": True}), flush=True)
for line in sys.stdin:
    time.sleep(0.02)
    print(line, flush=True)
"""


@pytest.fixture
def keep(tmp_path: Path) -> Iterator[Callable[[str, float], Kept]]:
    with Started() as started:

        def made(program: str, loading: float) -> Kept:
            start = lambda: begin([sys.executable, "-c", program], {"PATH": os.environ["PATH"]}, tmp_path)  # noqa: E731
            return Kept(tmp_path.name, started.by(start), lambda said: "ready" in said, loading)

        yield made


Keep = Callable[[str, float], Kept]


def until(so: Callable[[], bool]) -> None:
    end = time.monotonic() + 600
    while not so():
        assert time.monotonic() < end
        time.sleep(0.05)


def test_two_at_once_get_each_their_own_answer(keep: Keep) -> None:
    echo = keep(ECHO, 600)
    asked = [beside(partial(echo.ask, {"n": n}, Event())) for n in range(40)]
    assert [answer.result(600)["n"] for answer in asked] == list(range(40))


def test_a_stop_that_comes_late_does_not_put_out_the_next_one(keep: Keep, monkeypatch: pytest.MonkeyPatch) -> None:
    """The one that asks is held up while the engine ends by itself and a new one loads. That one would never be asked
    again and never be gone, and its worker would take work for ever and do none."""
    it, stop, says = keep(ECHO, 600), Event(), kept.log.info
    until(it.loaded)
    first = it._life
    assert first is not None

    def held_up(what: str, **more: Any) -> None:
        says(what, **more)
        if what == "an engine is stopped":
            os.kill(first.process.pid, signal.SIGKILL)
            until(lambda: it.loaded() and it._life is not first)

    monkeypatch.setattr(kept.log, "info", held_up)
    stop.set()
    with pytest.raises(Stopped):
        it._ask(first, {"id": 1}, stop)
    assert it.loaded() and in_time(it, {"n": 7})["n"] == 7


def in_time(it: Kept, question: dict[str, Any], stop: Event | None = None) -> dict[str, Any]:
    """Its answer: one that never comes fails the test instead of holding it up."""
    return beside(lambda: it.ask(question, stop or Event())).result(600)


def ends_of(it: Kept, log: pytest.LogCaptureFixture) -> list[dict[str, Any]]:
    """What the log says of its ends. Those of the tests before may come only now."""
    ended = [r.__dict__ for r in log.records if r.message == "an engine ended"]
    return [end for end in ended if end["engine"] == it.name]


FIRST_LIFE = """
import json, os, sys, time
first = not os.path.exists("again")
open("again", "w")
def say(what):
    print(json.dumps(what), flush=True)
"""


GUARD = """
say({"ready": True})
for line in sys.stdin:
    asked = json.loads(line)
    if not first or NAMES != "asked['id']":
        say(asked)
    if first:
        say({"id": NAMES, "fatal": True})
        sys.stdin.readline()
        time.sleep(600)
"""


@pytest.mark.parametrize("names", ["asked['id']", "asked['id'] - 1", "None"])
def test_after_its_last_word_the_next_question_waits_for_a_new_one(
    keep: Keep, names: str, caplog: pytest.LogCaptureFixture
) -> None:
    """It still has its memory to give back, for seconds, and whoever asked it then would be told that it crashed on a
    recording that it never read. Its guard against that may speak after the answer, and name any recording."""
    caplog.set_level(logging.INFO, "projectq_workers")
    it = keep(FIRST_LIFE + GUARD.replace("NAMES !=", f"{names!r} !=").replace("NAMES", names), 600)
    in_time(it, {"n": 1})
    until(lambda: not it.loaded())
    answer = in_time(it, {"n": 2})
    assert answer["n"] == 2 and "fatal" not in answer and it.loaded()
    answers = [r for r in caplog.records if r.message == "an engine has answered"]
    assert len(answers) == (1 if names == "asked['id']" else 2), "a last word is none"


@pytest.mark.parametrize("names", ["asked['id'] - 1", "None"])
def test_a_question_that_comes_with_the_last_word_is_not_blamed(keep: Keep, names: str) -> None:
    """The one that asks has looked, and then the engine says that it ends. It may even read the question still."""
    it = keep(FIRST_LIFE + GUARD.replace("NAMES !=", f"{names!r} !=").replace("NAMES", names), 600)
    until(it.loaded)
    first = it._life
    assert first is not None
    in_time(it, {"n": 1})
    until(first.over.is_set)
    assert beside(lambda: it._ask(first, {"id": 99, "n": 2}, Event())).result(600) is None


@pytest.mark.parametrize("before", ["", 'say({"ready": True})\nsys.stdin.readline()\n'], ids=["loading", "asked"])
def test_its_last_word_is_in_the_log(keep: Keep, before: str, caplog: pytest.LogCaptureFixture) -> None:
    """Nowhere else is it said why it ended, and it takes longer to go than anybody waits for it."""
    word = 'say({"fatal": True, "error": "no memory for it"})\ntime.sleep(600)'
    it = keep(FIRST_LIFE + "if first:\n    " + (before + word).replace("\n", "\n    ") + "\n" + ANSWERS, 600)
    assert in_time(it, {"n": 1})["n"] == 1
    [first] = ends_of(it, caplog)
    assert first["said"] == ["no memory for it"] and first["loaded"] == bool(before)


ANSWERS = """
say({"ready": True})
for line in sys.stdin:
    say(json.loads(line))
"""


@pytest.mark.parametrize(
    "then",
    ["os.close(0); say({'ready': True}); time.sleep(600)", "say({'ready': True}); time.sleep(3); os._exit(3)"],
    ids=["it takes none, and does not end", "it ends with the question in its pipe"],
)
def test_a_question_that_no_engine_has_read_is_asked_again(keep: Keep, then: str) -> None:
    """That says nothing of the recording."""
    it = keep(FIRST_LIFE + f"if first: {then}" + ANSWERS, 600)
    until(it.loaded)
    assert in_time(it, {"n": 1})["n"] == 1


@pytest.mark.parametrize(("ends", "status"), [("os._exit(3)", 3), ("os.kill(os.getpid(), 9)", -9)])
def test_one_that_ends_over_a_question_is_told(
    keep: Keep, ends: str, status: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(kept, "ENDING", 600)
    it = keep(FIRST_LIFE + f"say({{'ready': True}})\nsys.stdin.readline()\n{ends}", 600)
    with pytest.raises(Died) as died:
        in_time(it, {"n": 1})
    assert died.value.status == status


def test_a_question_that_cannot_be_written_costs_no_engine(keep: Keep) -> None:
    it = keep(ECHO, 600)
    until(it.loaded)
    first = it._life
    with pytest.raises(TypeError):
        in_time(it, {"n": object()})
    assert it.loaded() and it._life is first


def test_a_long_question_to_one_that_does_not_read_can_be_stopped(keep: Keep) -> None:
    """More than a pipe holds. Whoever gives it would wait for ever, and nobody else could ask."""
    it, stop = (
        keep(
            FIRST_LIFE
            + 'say({"ready": True})\nif first: time.sleep(600)\nfor line in sys.stdin: say(json.loads(line))',
            600,
        ),
        Event(),
    )
    until(it.loaded)
    asked = beside(lambda: it.ask({"words": "a" * 1_000_000}, stop))
    until(lambda: any(thread.name == f"{it.name} is asked" for thread in threading.enumerate()))
    stop.set()
    with pytest.raises(Stopped):
        asked.result(600)
    assert len(in_time(it, {"words": "a" * 1_000_000})["words"]) == 1_000_000


def test_a_question_that_nobody_wants_any_more_costs_no_engine(keep: Keep) -> None:
    it, stop = keep(ECHO, 600), Event()
    until(it.loaded)
    first = it._life
    stop.set()
    with pytest.raises(Stopped):
        it.ask({}, stop)
    assert it.loaded() and it._life is first and in_time(it, {"n": 1})["n"] == 1


LOADS = """
import json, sys, time
def work(seconds):
    end = time.process_time() + seconds
    while time.process_time() < end:
        pass
work(0.5)  # to load: that is not the answer's time
print(json.dumps({"ready": True}), flush=True)
sys.stdin.readline()
open("asked", "w")
"""


def said_of_one_that_is_stopped(
    keep: Keep, folder: Path, does: str, then: Callable[[], object], log: pytest.LogCaptureFixture
) -> dict[str, Any]:
    """then: what is waited for once it has read the question. Only a stop after that is one of the engine."""
    log.set_level(logging.INFO, "projectq_workers")
    one, stop = keep(LOADS + does + "\ntime.sleep(600)", 600), Event()
    until(one.loaded)
    begun = time.monotonic()
    asked = beside(lambda: one.ask({}, stop))
    try:
        until((folder / "asked").exists)
        then()
    finally:
        stop.set()
    with pytest.raises(Stopped):
        asked.result(600)
    [said] = [r.__dict__ for r in log.records if r.message == "an engine is stopped"]
    assert 0 <= said["took"] <= (time.monotonic() - begun) * 1000 + 1, "from the question on, and not the loading"
    until(lambda: ends_of(one, log) != [])
    [end] = ends_of(one, log)
    assert end["status"] is None, "we ended it: how is no news"
    return dict(said)


def test_the_log_shows_that_an_engine_was_at_work(keep: Keep, caplog: pytest.LogCaptureFixture, tmp_path: Path) -> None:
    done = tmp_path / "done"
    said = said_of_one_that_is_stopped(
        keep, tmp_path, "work(0.5); open('done', 'w')", lambda: until(done.exists), caplog
    )
    # A little less than the 500 that it used may be read: the system counts in steps of 10 ms, two kinds of time apart.
    assert 450 <= said["worked"] < 1000 and said["took"] + 20 >= said["worked"], "in milliseconds, without the loading"


def test_the_log_shows_that_an_engine_hung(keep: Keep, caplog: pytest.LogCaptureFixture, tmp_path: Path) -> None:
    said = said_of_one_that_is_stopped(keep, tmp_path, "", lambda: time.sleep(2), caplog)
    assert said["worked"] < 200 and said["took"] >= 2000


def test_the_log_says_nothing_of_what_cannot_be_read(
    keep: Keep, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(kept, "worked", lambda _: None)
    assert "worked" not in said_of_one_that_is_stopped(keep, tmp_path, "", lambda: None, caplog)


def test_it_is_given_up_a_while_after_it_went_and_not_after_somebody_began_to_wait(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    went, off = 1800.0, -1
    monkeypatch.setattr(time, "monotonic", lambda: went + kept.GONE + kept.LONGER + off)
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

    waiting = [beside(partial(given_back, late)) for late in (0, 3, 6)]
    times = sorted(one.result(600) for one in waiting)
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
    assert long_ago._life is not None
    long_ago._life.over.set()  # as after a cancel, before its thread has seen the end
    assert not long_ago.loaded()
    assert long_ago.gone_since() is None


def test_one_that_loads_in_the_end_is_not_gone_any_more(keep: Keep, tmp_path: Path) -> None:
    fails = "import os, pathlib\ntried = pathlib.Path('tried')\nn = len(tried.read_text()) if tried.exists() else 0\n"
    fails += "tried.write_text('x' * (n + 1))\nif n < 3: os._exit(1)\n"
    late = keep(fails + ECHO, 600)
    until(lambda: late.gone_since() is not None)
    until(late.loaded)
    assert late._life is not None
    late._life.over.set()
    assert late.gone_since() is None


def test_a_worker_whose_engine_never_loads_ends_and_says_why(
    keep: Keep, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Before it has taken any work: nobody would notice one that only stays there."""
    monkeypatch.setattr(kept, "GONE", 0.5)
    monkeypatch.setattr(kept, "LONGER", 0)
    caplog.set_level(logging.ERROR, "projectq_workers")
    beside(lambda: node.wait_for({"echo": keep(ECHO, 600)})).result(600)
    with pytest.raises(SystemExit) as ended:
        beside(lambda: node.wait_for({"echo": keep(ECHO, 600), "renderer": keep(HANGS, 0.5)})).result(600)
    assert ended.value.code == 1 and [r.__dict__["why"] for r in caplog.records] == ["renderer does not load"]
