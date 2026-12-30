"""An Attempt from its order to its receipt, against a control plane that is away, refuses, or changes its mind."""

import io
import logging
import socket
import time
from collections.abc import Iterator
from datetime import timedelta
from pathlib import Path
from threading import Event, Thread, Timer
from typing import Any

import pytest
from hatchet_sdk import NonRetryableError
from opentelemetry.sdk.trace import TracerProvider
from projectq_contracts.node import Address, RenderOrder, RenderResult
from projectq_contracts.tasks import Output
from projectq_workers import attempt, control, files, logs
from projectq_workers.attempt import Attempt, Stopped, carry_out
from projectq_workers.fault import Fault
from urllib3.exceptions import ProtocolError

from tests.local import eventually
from tests.plane import ATTEMPT, DISPATCH, LATER, SECRET, SOON, Plane, Task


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


# 200: with something that is no answer of ours. 401, 403: our key is being replaced, and what is finished is kept.
@pytest.mark.parametrize("statuses", [[503, 502, 429], [200], [401, 403, 401], []])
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


def test_an_order_that_is_long_in_coming(plane: Plane) -> None:
    """The control plane is away. Hatchet would stop the run after its first minutes, and count it as a try."""
    plane.fail, task = [503, 200, 503], Task()
    assert run(plane, lambda a: result(), task).outcome == "accepted"
    assert task.limit > timedelta(seconds=120 + 3 * 40), "more time was asked for at each try"

    plane.fail, task = [503] * 50, Task()
    Timer(0.5, setattr, (task, "is_cancelled", True)).start()
    begin = time.monotonic()
    with pytest.raises(RuntimeError, match="^cancelled$"):
        run(plane, lambda a: pytest.fail("worked"), task)
    assert time.monotonic() - begin < 20, "it would have asked for minutes"


def test_hatchet_is_away_when_more_time_is_asked_for(plane: Plane, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(attempt, "_PAUSE", 0.05)
    task = Task()
    task.away = 2

    def work(a: Attempt) -> RenderResult:
        time.sleep(1)
        return result()

    assert run(plane, work, task).outcome == "accepted"
    assert task.limit == timedelta(seconds=120), "it was asked until it answered"


def test_what_breaks_before_the_work_is_told_too(plane: Plane) -> None:
    def no_limit(order: attempt.Given) -> float:
        raise AssertionError("another step's order")

    with pytest.raises(RuntimeError, match="^internal$"):
        carry_out(Task(), plane.control, DISPATCH, no_limit, lambda a: pytest.fail("worked"))
    assert [f["code"] for f in plane.said("failure")] == ["internal"]


def test_an_answer_that_breaks_the_contract_is_not_asked_for_for_ever(
    plane: Plane, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(control, "_ENOUGH", 3)
    plane.order |= {"read": {"url": plane.order["read"]["url"]}}  # until when it is valid, it does not say
    with pytest.raises(RuntimeError, match="^internal$"):
        run(plane, lambda a: pytest.fail("worked"))
    assert len(plane.said("start")) == 3
    assert "breaks the contract at render.read.expires" in caplog.text and SECRET not in caplog.text


def test_the_token_is_being_replaced(plane: Plane, tmp_path: Path) -> None:
    token = (tmp_path / "token").read_text()
    (tmp_path / "token").unlink()
    Timer(0.8, (tmp_path / "token").write_text, (token,)).start()
    assert run(plane, lambda a: result()).outcome == "accepted"


def test_a_refused_result_ends_the_task_with_a_code(plane: Plane) -> None:
    def work(a: Attempt) -> RenderResult:
        plane.fail = [404]
        return result()

    with pytest.raises(NonRetryableError) as ended:
        run(plane, work)
    assert str(ended.value) == "internal", "every node can read what a task raises"


def test_reports_come_as_often_as_the_control_plane_counts_on() -> None:
    """It takes 2 minutes of silence for a sign that nobody works any more: four reports."""
    assert attempt.HEARTBEAT <= 30


def test_it_is_heard_of_while_nothing_new_happens(plane: Plane, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(attempt, "HEARTBEAT", 0.3)

    def work(a: Attempt) -> RenderResult:
        a.stage("render")
        eventually("it is said again, and again", lambda: len(plane.said("progress")) >= 3)
        return result()

    run(plane, work)
    said = plane.said("progress")
    assert {p["stage"] for p in said} == {"render"}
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


def test_reports_go_on_whatever_is_answered(plane: Plane, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(attempt, "HEARTBEAT", 0.1)
    monkeypatch.setattr(attempt, "_PAUSE", 0.05)
    ask, errors = plane.control.progress, iter([ValueError("a bug of ours")])

    def broken(*args: Any) -> bool:
        if error := next(errors, None):
            raise error
        return ask(*args)

    monkeypatch.setattr(plane.control, "progress", broken)

    def work(a: Attempt) -> RenderResult:
        plane.fail = [200]  # with something that is no answer of ours
        a.stage("render")
        eventually("the third report", lambda: len(plane.said("progress")) >= 3)
        return result()

    run(plane, work)
    assert len(plane.said("progress")) >= 3


def test_a_report_that_hangs_does_not_hide_a_cancel(plane: Plane) -> None:
    plane.slow, task = 30, Task()

    def work(a: Attempt) -> RenderResult:
        a.stage("render")
        time.sleep(0.3)
        task.is_cancelled = True
        assert a.stop.wait(20), "it is noticed"
        raise Stopped

    with pytest.raises(RuntimeError, match="^cancelled$"):
        run(plane, work, task)


def test_a_key_that_is_being_replaced_does_not_end_the_work(plane: Plane) -> None:
    def work(a: Attempt) -> RenderResult:
        plane.fail = [401]
        a.stage("write")
        eventually("the report is said again", lambda: "write" in [p["stage"] for p in plane.said("progress")])
        a.check()
        return result()

    assert run(plane, work).outcome == "accepted"


def test_a_node_that_nobody_knows_gives_its_run_back(plane: Plane, monkeypatch: pytest.MonkeyPatch) -> None:
    """To be tried again, by a node that is known: the key says nothing about the work."""
    monkeypatch.setattr("projectq_workers.control._KNOWN_WITHIN", 1)
    plane.fail = [401] * 20
    with pytest.raises(RuntimeError, match="^internal$"):
        run(plane, lambda a: pytest.fail("worked"))
    assert 0 < len(plane.fail) < 20 and plane.control.unknown, "the node looks at this, and ends"


def test_a_result_is_not_kept_for_ever(plane: Plane, monkeypatch: pytest.MonkeyPatch) -> None:
    """The key was taken away for good. The thread that waits would keep the whole program from ending."""
    monkeypatch.setattr("projectq_workers.control._RESULT_KEPT", 1)

    def work(a: Attempt) -> RenderResult:
        a.__exit__()
        plane.fail = [401] * 20
        return result()

    with pytest.raises(RuntimeError, match="^internal$"):
        run(plane, work)
    assert 0 < len(plane.fail) < 20 and not plane.said("result")


def test_a_refused_report_ends_the_work_with_an_error(plane: Plane) -> None:
    def work(a: Attempt) -> RenderResult:
        plane.fail = [404]
        return until_stopped(a)

    with pytest.raises(NonRetryableError, match="^internal$"):
        run(plane, work)
    assert not plane.said("failure"), "it would be refused as well"


def test_what_the_work_found_out_is_told_although_a_report_was_refused(plane: Plane) -> None:
    def work(a: Attempt) -> RenderResult:
        plane.fail = [422]
        a.stage("decode")
        raise Fault("prepare", "too_long", False)

    with pytest.raises(NonRetryableError, match="^too_long$"):
        run(plane, work)
    assert [f["code"] for f in plane.said("failure")] == ["too_long"]


def test_reports_belong_to_the_trace_of_the_task(plane: Plane) -> None:
    def work(a: Attempt) -> RenderResult:
        a.stage("render")
        time.sleep(0.3)
        return result()

    with TracerProvider().get_tracer("test").start_as_current_span("the task"):
        run(plane, work)
    assert len(plane.headers) == 3 and len({h["traceparent"].split("-")[1] for h in plane.headers}) == 1


@pytest.mark.parametrize("order", [{"step": "none"}, {"attempt": ATTEMPT[:-1] + "9"}])
def test_an_order_that_is_not_ours_any_more_ends_the_work(plane: Plane, tmp_path: Path, order: dict[str, Any]) -> None:
    plane.order |= {"read": plane.file("recognition", expires=SOON)}

    def work(a: Attempt) -> RenderResult:
        plane.order = plane.order | order if "attempt" in order else order
        files.fetch(a.address(lambda order: order.read), tmp_path / "got", a.stop)
        pytest.fail("it went on")

    assert run(plane, work) == Output(attempt=ATTEMPT, outcome="unwanted")


def test_nobody_wants_it_any_more(plane: Plane) -> None:
    plane.wanted = False
    assert run(plane, until_stopped) == Output(attempt=ATTEMPT, outcome="unwanted")
    assert [f["code"] for f in plane.said("failure")] == ["cancelled"]


def test_hatchet_cancels_it(plane: Plane) -> None:
    task = Task()

    def work(a: Attempt) -> RenderResult:
        task.is_cancelled = True
        begin = time.monotonic()
        a.stop.wait(30)
        took.append(time.monotonic() - begin)
        raise Fault("recognize", "engine_crashed", True)  # we have killed the engine

    took: list[float] = []
    with pytest.raises(RuntimeError, match="^cancelled$"):
        run(plane, work, task)
    assert took[0] < 20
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


def test_an_upload_that_was_replaced_is_not_tried_again(plane: Plane) -> None:
    """Storage answers 412: the address asks for the content that we were told of, and that is gone."""

    def work(a: Attempt) -> RenderResult:
        plane.fail_files = [412, 412]
        files.fetch(a.address(lambda order: order.read), Path("/dev/null"), a.stop)
        return result()

    with pytest.raises(NonRetryableError, match="^upload_replaced$"):
        run(plane, work)
    (failure,) = plane.said("failure")
    assert (failure["code"], failure["retryable"]) == ("upload_replaced", False) and plane.fail_files == [412]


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
    monkeypatch.setattr(files, "_PATIENCE", 0.5)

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


def test_a_signed_address_is_not_in_the_librarys_own_lines(tmp_path: Path) -> None:
    """The library warns of an answer with a header that is none, and names the whole address."""
    out = io.StringIO()
    logs.setup("test", out)
    storage = socket.create_server(("127.0.0.1", 0))

    def answer() -> None:
        connection, _ = storage.accept()
        connection.recv(1 << 16)
        connection.sendall(b"HTTP/1.1 200 OK\r\ncontent-length: 2\r\nthis is no header\r\n\r\nok")
        connection.close()

    Thread(target=answer).start()
    at = Address.model_validate({"url": f"http://127.0.0.1:{storage.getsockname()[1]}/x?{SECRET}", "expires": LATER})
    files.fetch(lambda refused: at, tmp_path / "got", Event())
    storage.close()
    logging.getLogger("projectq_workers").warning("a line of ours")
    assert "a line of ours" in out.getvalue() and SECRET not in out.getvalue()


def test_a_file_that_breaks_off_is_read_again(plane: Plane, tmp_path: Path) -> None:
    plane.short = 1

    def work(a: Attempt) -> RenderResult:
        files.fetch(a.address(lambda order: order.read), tmp_path / "got", a.stop)
        return result()

    run(plane, work)
    assert (tmp_path / "got").read_bytes() == b"what was heard" and plane.short == 0


def test_a_large_file_whose_line_breaks_late_is_tried_again(monkeypatch: pytest.MonkeyPatch) -> None:
    """The first try alone took longer than storage is waited for."""
    monkeypatch.setattr(files, "_PATIENCE", 0.5)
    tries = []

    def once(at: Any) -> int:
        tries.append(at)
        if len(tries) == 1:
            time.sleep(1)
            raise ProtocolError("the line broke")
        return 200

    files._keep_trying("write", once, lambda refused: Address.model_construct(url="u", expires=LATER), Event())
    assert len(tries) == 2


def test_a_stop_is_noticed_on_a_slow_line(plane: Plane, tmp_path: Path) -> None:
    task = Task()

    def work(a: Attempt) -> RenderResult:
        plane.slow = 1.5  # 14 bytes: 21 s
        Timer(0.5, setattr, (task, "is_cancelled", True)).start()
        begin = time.monotonic()
        files.fetch(a.address(lambda order: order.read), tmp_path / "got", a.stop)
        took.append(time.monotonic() - begin)
        a.check()
        pytest.fail("not stopped")

    took: list[float] = []  # looked at out here: what fails in work that was cancelled counts as cancelled
    with pytest.raises(RuntimeError, match="^cancelled$"):
        run(plane, work, task)
    assert took[0] < 12


def test_a_stop_is_noticed_while_storage_takes_a_file_slowly(plane: Plane, tmp_path: Path) -> None:
    """The whole file would take 20 s."""
    out, task, took = tmp_path / "out", Task(), list[float]()
    with out.open("wb") as file:
        file.truncate(50 << 20)

    def work(a: Attempt) -> RenderResult:
        plane.slow = 0.4
        Timer(0.5, setattr, (task, "is_cancelled", True)).start()
        begin = time.monotonic()
        try:
            files.store(a.address(written), out, a.stop)
        finally:
            took.append(time.monotonic() - begin)
        return result()

    with pytest.raises(RuntimeError, match="^cancelled$"):
        run(plane, work, task)
    assert took[0] < 12


def test_storage_is_tried_again(plane: Plane, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """For ten minutes: it may be away for a while, and the work is done."""
    assert files._PATIENCE >= 600
    out = tmp_path / "out"
    out.write_bytes(b"captions")

    def work(a: Attempt) -> RenderResult:
        plane.fail_files = [503, 500]
        files.store(a.address(written), out, a.stop, kind="audio/mp4")
        plane.fail_files = [503] * 5
        monkeypatch.setattr(files, "_PATIENCE", 0.5)
        files.store(a.address(written), out, a.stop)
        return result()

    with pytest.raises(RuntimeError, match="^storage_failed$"):
        run(plane, work)
    assert plane.files["/captions"] == b"captions" and plane.types["/captions"] == "audio/mp4"
