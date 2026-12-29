"""The CPU node's task: one recording for each engine, and an engine is never left behind."""

import time
from collections.abc import Iterator
from pathlib import Path
from threading import Event, Thread, Timer

import pytest
from projectq_contracts.node import RecognizeOrder
from projectq_contracts.recognition import Recognition
from projectq_workers import cpu, kept
from projectq_workers.attempt import Stopped, carry_out
from projectq_workers.cpu import Ears, limit
from projectq_workers.engine1.link import AGAIN, LOADING, ROOM
from projectq_workers.fault import Fault

from tests.plane import ATTEMPT, DISPATCH, Plane, Task

EXAMPLE = Path(__file__).parents[2] / "packages/contracts/examples/recognition/good/repeated-verse.json"


class Engine:
    def __init__(self) -> None:
        self.busy = 0
        self.most = 0
        self.does: list[Exception | float] = []
        self.is_loaded = True
        self.since: float | None = None
        self.heard = 0

    def loaded(self) -> bool:
        return self.is_loaded

    def gone_since(self) -> float | None:
        return self.since

    def listen(self, sound: Path, stop: Event) -> Recognition:
        assert sound.read_bytes() == b"flac"
        self.heard += 1
        self.busy += 1
        self.most = max(self.most, self.busy)
        try:
            what = self.does.pop(0) if self.does else 0.0
            if isinstance(what, Exception):
                raise what
            if stop.wait(what):
                raise Stopped
            return Recognition.model_validate_json(EXAMPLE.read_bytes())
        finally:
            self.busy -= 1


@pytest.fixture
def plane(tmp_path: Path) -> Iterator[Plane]:
    made = Plane(tmp_path)
    made.order = {"step": "recognize", "attempt": ATTEMPT, "mode": "cpu", "duration": 60_000}
    made.order |= {"read": made.file("sound", b"flac")}
    yield made
    made.close()


def hear(plane: Plane, ears: Ears, task: Task | None = None) -> str:
    return carry_out(task or Task(), plane.control, DISPATCH, lambda _: 120, ears.listen).outcome


def test_what_was_heard_is_delivered_as_it_is(plane: Plane) -> None:
    assert hear(plane, Ears([Engine()])) == "accepted"
    (said,) = plane.said("result")
    assert Recognition.model_validate(said["recognition"]) == Recognition.model_validate_json(EXAMPLE.read_bytes())
    assert [p["stage"] for p in plane.said("progress")] == ["read", "acoustic"]


def test_an_engine_hears_one_recording_at_a_time(plane: Plane) -> None:
    engine = Engine()
    engine.does, ears = [0.3, 0.3, 0.3], Ears([engine])
    threads = [Thread(target=hear, args=(plane, ears)) for _ in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(20)
    assert engine.most == 1 and len(plane.said("result")) == 3


def test_an_idle_engine_is_not_passed_over(plane: Plane) -> None:
    away, idle = Engine(), Engine()
    away.is_loaded, ears = False, Ears([away, idle])
    assert [hear(plane, ears) for _ in range(3)] == ["accepted"] * 3
    assert (away.heard, idle.heard) == (0, 3)


def test_one_that_still_loads_is_waited_for(plane: Plane, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(kept, "GONE", 0.1)
    monkeypatch.setattr(kept, "LONGER", 0)
    slow = Engine()
    slow.is_loaded = False
    Timer(1, setattr, (slow, "is_loaded", True)).start()
    assert hear(plane, Ears([slow])) == "accepted"


def test_nobody_waits_for_ever_for_an_engine(plane: Plane, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(kept, "GONE", 0.5)
    monkeypatch.setattr(kept, "LONGER", 0)
    gone = Engine()
    gone.is_loaded, gone.since = False, time.monotonic()
    with pytest.raises(RuntimeError, match="^engine_failed$"):
        hear(plane, Ears([gone]))
    assert plane.said("failure")[0]["retryable"]


def test_as_long_as_one_engine_may_come_none_is_given_up() -> None:
    first, second = Engine(), Engine()
    ears = Ears([first, second])
    first.since = 100.0
    assert ears._gone_since() is None
    second.since = 200.0
    assert ears._gone_since() == 200.0, "since the last one went"


def test_an_engine_comes_back_after_every_end(plane: Plane) -> None:
    engine = Engine()
    engine.does, ears = [Fault("recognize", "engine_crashed", True), 30.0], Ears([engine])
    with pytest.raises(RuntimeError, match="^engine_crashed$"):
        hear(plane, ears)
    task = Task()

    def cancel() -> None:
        time.sleep(0.5)
        task.is_cancelled = True

    Thread(target=cancel).start()
    with pytest.raises(RuntimeError, match="^cancelled$"):
        hear(plane, ears, task)
    assert hear(plane, ears) == "accepted"


def test_a_cancel_reaches_one_that_still_waits_for_an_engine(plane: Plane) -> None:
    task = Task()
    task.is_cancelled = True
    begin = time.monotonic()
    with pytest.raises(RuntimeError, match="^cancelled$"):
        hear(plane, Ears([]), task)
    assert time.monotonic() - begin < 20, "an engine would never have come"


def test_the_time_allowed_grows_with_the_recording(plane: Plane) -> None:
    order = RecognizeOrder.model_validate(plane.order | {"duration": 3_600_000})
    assert cpu.listening(order) == 1800 + 6 * 3600
    assert limit(order) - cpu.listening(order) == LOADING + kept.GONE + kept.LONGER, "the wait takes nothing from it"
    shortest = RecognizeOrder.model_validate(plane.order | {"duration": 1})
    assert ROOM + AGAIN <= cpu.listening(shortest) / 2, "one that has waited for memory has time left to be heard"


def test_an_engine_that_hangs_is_noticed_without_the_time_for_loading(
    plane: Plane, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cpu, "listening", lambda order: 0.5)
    hangs = Engine()
    hangs.does = [600.0]
    with pytest.raises(RuntimeError, match="^timed_out$"):
        carry_out(Task(), plane.control, DISPATCH, lambda _: 500, Ears([hangs]).listen)
    assert plane.said("failure")[0]["retryable"]
