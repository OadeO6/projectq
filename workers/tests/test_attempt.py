"""An Attempt from its order to its receipt, against a control plane that is away, refuses, or changes its mind."""

import logging
import time
from collections.abc import Iterator
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from hatchet_sdk import NonRetryableError
from projectq_contracts.node import Address, RenderOrder, RenderResult
from projectq_contracts.tasks import Output
from projectq_workers import attempt, files
from projectq_workers.attempt import Attempt, Stopped, carry_out
from projectq_workers.fault import Fault
from urllib3.exceptions import ProtocolError

from tests.plane import ATTEMPT, DISPATCH, SECRET, SOON, Plane, Task


@pytest.fixture
def plane(tmp_path: Path) -> Iterator[Plane]:
    made = Plane(tmp_path)
    made.order = {
        "step": "render",
        "attempt": ATTEMPT,
        "recognition": ATTEMPT,
        "source": "pickthall",
        "read": made.file("recognition", b"what was heard"),
        "write": made.file("captions"),
    }
    yield made
    made.close()


def result() -> RenderResult:
    review: Any = {"needed": False, "reasons": []}
    return RenderResult.model_validate(
        {"at": "2026-12-24T09:15:03.480Z", "bytes": 1, "sha256": "0a" * 32, "recitation_percent": 95.7}
        | {"surahs": [], "review": review}
    )


def run(plane: Plane, work: attempt.Work, task: Task | None = None, limit: float = 60) -> Output:
    return carry_out(task or Task(), plane.control, DISPATCH, lambda _: limit, work)


def written(order: attempt.Given) -> Address:
    assert isinstance(order, RenderOrder)
    return order.write


def until_stopped(a: Attempt) -> RenderResult:
    a.stage("render")
    assert a.stop.wait(10), "nobody stopped it"
    raise Stopped


def test_the_order_the_stages_and_the_result(plane: Plane) -> None:
    def work(a: Attempt) -> RenderResult:
        a.stage("read")
        a.stage("render", 0.5)
        return result()

    task = Task()
    assert run(plane, work, task) == Output(attempt=ATTEMPT, outcome="accepted")
    assert [what for what, _ in plane.asked] == ["start", "progress", "progress", "result"]
    start = plane.said("start")[0]
    assert (start["dispatch"], start["node"], start["build"]) == (DISPATCH, "cpu-1", "b1")
    assert [(p["n"], p["stage"], p.get("part")) for p in plane.said("progress")] == [
        (1, "read", None),
        (2, "render", 0.5),
    ]
    assert {h["authorization"] for h in plane.headers} == {"Bearer n0de-token"}
    assert task.limit == timedelta(seconds=120), "Hatchet's own limit comes a minute after ours"


def test_what_is_not_wanted_is_not_begun(plane: Plane) -> None:
    plane.order = {"step": "none"}
    assert run(plane, lambda a: pytest.fail("worked")) == Output(outcome="unwanted")


@pytest.mark.parametrize("statuses", [[503, 502, 429], []])
def test_a_result_waits_until_somebody_takes_it(plane: Plane, statuses: list[int], monkeypatch: Any) -> None:
    def work(a: Attempt) -> RenderResult:
        a.__exit__()  # its last stage is said; what fails from here on is the result
        plane.fail = list(statuses)
        if not statuses:  # the connection itself breaks
            ask, tries = plane.control._http.request, iter([True, True, False])

            def broken(*args: Any, **more: Any) -> Any:
                if next(tries, False):
                    raise ProtocolError("connection reset")
                return ask(*args, **more)

            monkeypatch.setattr(plane.control._http, "request", broken)
        return result()

    assert run(plane, work).outcome == "accepted"
    assert len(plane.said("result")) == 1


def test_a_refused_result_ends_the_task_with_a_code(plane: Plane) -> None:
    def work(a: Attempt) -> RenderResult:
        plane.fail = [404]
        return result()

    with pytest.raises(NonRetryableError) as ended:
        run(plane, work)
    assert str(ended.value) == "internal", "every node can read what a task raises"


def test_it_is_heard_of_while_nothing_new_happens(plane: Plane, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(attempt, "HEARTBEAT", 0.3)

    def work(a: Attempt) -> RenderResult:
        a.stage("render")
        time.sleep(1.2)
        return result()

    run(plane, work)
    said = plane.said("progress")
    assert len(said) >= 3 and {p["stage"] for p in said} == {"render"}
    assert [p["n"] for p in said] == list(range(1, len(said) + 1))


def test_work_that_hangs_is_not_reported_for_ever(plane: Plane, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(attempt, "HEARTBEAT", 0.1)
    said = []

    def work(a: Attempt) -> RenderResult:
        a.stage("render")
        a.stop.wait(10)  # its time is over, and it goes on all the same
        time.sleep(0.3)
        said.append(len(plane.said("progress")))
        time.sleep(1)
        said.append(len(plane.said("progress")))
        return result()

    run(plane, work, limit=0.5)
    assert said[0] >= 2 and said[1] == said[0], "it is silent, and the control plane finds somebody else"


def test_nobody_wants_it_any_more(plane: Plane) -> None:
    plane.wanted = False
    assert run(plane, until_stopped) == Output(attempt=ATTEMPT, outcome="unwanted")
    assert [f["code"] for f in plane.said("failure")] == ["cancelled"]


def test_hatchet_cancels_it(plane: Plane) -> None:
    task = Task()

    def work(a: Attempt) -> RenderResult:
        task.is_cancelled = True
        begin = time.monotonic()
        assert a.stop.wait(5) and time.monotonic() - begin < 1
        raise Fault("recognize", "engine_crashed", True)  # we have killed the engine

    with pytest.raises(RuntimeError, match="^cancelled$"):
        run(plane, work, task)
    (failure,) = plane.said("failure")
    assert (failure["code"], failure["retryable"]) == ("cancelled", False), "an engine that we killed has not crashed"


def test_it_runs_out_of_time(plane: Plane) -> None:
    with pytest.raises(RuntimeError, match="^timed_out$"):
        run(plane, until_stopped, limit=0.5)
    (failure,) = plane.said("failure")
    assert (failure["code"], failure["retryable"], failure["stage"]) == ("timed_out", True, "render")


@pytest.mark.parametrize(
    ("error", "code", "again", "detail"),
    [
        (Fault("prepare", "not_audio", False), "not_audio", False, "prepare: not_audio"),
        (
            Fault("read", "storage_failed", True, "status 503"),
            "storage_failed",
            True,
            "read: storage_failed: status 503",
        ),
        (ValueError(f"https://r2/x?{SECRET}"), "internal", True, "ValueError"),
    ],
)
def test_failures(plane: Plane, error: Exception, code: str, again: bool, detail: str) -> None:
    def work(a: Attempt) -> RenderResult:
        a.stage("read")
        raise error

    with pytest.raises(RuntimeError if again else NonRetryableError) as ended:
        run(plane, work)
    assert str(ended.value) == code and isinstance(ended.value, NonRetryableError) != again
    (failure,) = plane.said("failure")
    assert (failure["code"], failure["retryable"], failure["stage"], failure["detail"]) == (code, again, "read", detail)


def test_a_stage_is_said_when_somebody_hears_again(plane: Plane) -> None:
    def work(a: Attempt) -> RenderResult:
        plane.fail = [503]
        a.stage("read")
        a.stage("render")
        time.sleep(3)
        return result()

    run(plane, work)
    assert [(p["n"], p["stage"]) for p in plane.said("progress")] == [(1, "read"), (2, "render")]


def test_an_address_that_ran_out_is_renewed_with_the_same_key(plane: Plane, tmp_path: Path) -> None:
    good = plane.order["read"]
    plane.order |= {"read": plane.file("recognition", expires=SOON)}

    def work(a: Attempt) -> RenderResult:
        plane.order |= {"read": good}
        files.fetch(a.address(lambda order: order.read), tmp_path / "got", a.stop)  # over already
        plane.fail_files = [403]
        files.fetch(a.address(lambda order: order.read), tmp_path / "got", a.stop)  # over sooner than it said
        return result()

    run(plane, work)
    assert (tmp_path / "got").read_bytes() == b"what was heard"
    starts = plane.said("start")
    assert len(starts) == 3 and len({s["key"] for s in starts}) == 1


def test_a_signed_address_never_leaves_the_worker(plane: Plane, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG, "projectq_workers")

    def work(a: Attempt) -> RenderResult:
        plane.fail_files = [403, 403, 403]
        files.fetch(a.address(lambda order: order.read), Path("/dev/null"), a.stop)
        return result()

    with pytest.raises(RuntimeError, match="^storage_failed$"):
        run(plane, work)
    assert SECRET not in caplog.text and SECRET not in str(plane.said("failure"))


def test_nor_in_the_text_of_the_librarys_errors(
    plane: Plane, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    caplog.set_level(logging.DEBUG, "projectq_workers")
    monkeypatch.setattr(files, "_WAITS", (0.05,))

    def broken(method: str, url: str, **_: Any) -> Any:
        raise ProtocolError(f"connection reset while asking for {url}")

    monkeypatch.setattr(files._http, "request", broken)

    def work(a: Attempt) -> RenderResult:
        files.fetch(a.address(lambda order: order.read), Path("/dev/null"), a.stop)
        return result()

    with pytest.raises(RuntimeError, match="^storage_failed$"):
        run(plane, work)
    assert "ProtocolError" in caplog.text
    assert SECRET not in caplog.text and SECRET not in str(plane.said("failure"))


def test_storage_is_tried_again(plane: Plane, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(files, "_WAITS", (0.05, 0.05))
    out = tmp_path / "out"
    out.write_bytes(b"captions")

    def work(a: Attempt) -> RenderResult:
        plane.fail_files = [503, 500]
        files.store(a.address(written), out, a.stop, kind="audio/mp4")
        plane.fail_files = [503, 503, 503]
        files.store(a.address(written), out, a.stop)
        return result()

    with pytest.raises(RuntimeError, match="^storage_failed$"):
        run(plane, work)
    assert plane.files["/captions"] == b"captions" and plane.types["/captions"] == "audio/mp4"
