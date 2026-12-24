"""The backend writes the same line: backend/internal/logging/logging_test.go."""

import io
import json
import logging
import re
from collections.abc import Iterator
from typing import Any

import pytest
from projectq_workers.fault import Fault
from projectq_workers.logs import about, setup

log = logging.getLogger("projectq_workers.something")


@pytest.fixture
def out() -> Iterator[io.StringIO]:
    root = logging.getLogger()
    before, level = root.handlers[:], root.level
    stream = io.StringIO()
    setup("light", stream)
    yield stream
    root.handlers[:] = before
    root.setLevel(level)


def lines(out: io.StringIO) -> list[dict[str, Any]]:
    found = [json.loads(line) for line in out.getvalue().splitlines()]
    for line in found:
        assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z", line.pop("time"))
    return found


def test_a_line_carries_what_it_is_about(out: io.StringIO) -> None:
    with about(job="j1"):
        with about(work="w1", attempt="a1"):
            log.info("stage began", extra={"stage": "read"})
        log.warning("again, %d", 1)
    log.info("no job")
    assert lines(out) == [
        {
            "level": "INFO",
            "msg": "stage began",
            "part": "light",
            "stage": "read",
            "job": "j1",
            "work": "w1",
            "attempt": "a1",
        },
        {"level": "WARN", "msg": "again, 1", "part": "light", "job": "j1"},
        {"level": "INFO", "msg": "no job", "part": "light"},
    ]


def test_a_fault_is_written_in_fields(out: io.StringIO) -> None:
    try:
        try:
            raise OSError("connection reset")
        except OSError as error:
            raise Fault("read", "storage_failed", retryable=True) from error
    except Fault:
        log.exception("attempt failed")
    (line,) = lines(out)
    assert line["level"] == "ERROR"
    assert line["error"] == {
        "step": "read",
        "code": "storage_failed",
        "retryable": True,
        "cause": "connection reset",
    }
    assert "OSError" in line["stack"]


def test_what_cannot_be_json_is_written_as_text(out: io.StringIO) -> None:
    log.info("odd", extra={"thing": {1}, "msg2": "x"})
    try:
        raise ValueError("bad")
    except ValueError:
        log.exception("other error")
    odd, other = lines(out)
    assert odd["thing"] == "{1}"
    assert other["error"] == "ValueError: bad"


def test_a_library_with_a_handler_of_its_own_is_taken_over() -> None:
    own, ours = io.StringIO(), io.StringIO()
    library = logging.getLogger("a_library")
    library.addHandler(logging.StreamHandler(own))
    library.propagate = False
    root = logging.getLogger()
    before = root.handlers[:]
    try:
        setup("light", ours)
        library.warning("hello")
    finally:
        root.handlers[:] = before
    assert own.getvalue() == ""
    assert lines(ours) == [{"level": "WARN", "msg": "hello", "part": "light"}]
