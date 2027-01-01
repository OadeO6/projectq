"""The local setup of `make up`, for the tests across parts, and what several test files share."""

import json
import os
import subprocess
import sys
import time
import uuid
from collections.abc import Callable
from concurrent.futures import Future
from pathlib import Path
from threading import Event, Lock, Thread
from typing import Any

import pytest
from projectq_workers.processes import Process, kill

ROOT = Path(__file__).parents[1]
SECRETS = ROOT / "dev/run/secrets"


def dev_settings() -> dict[str, str]:
    """The settings `make up` started the backend with."""
    path = ROOT / "dev/run/backend.env"
    assert path.exists(), "these tests need the local setup: run `make up`"
    found = dict(line.split("=", 1) for line in path.read_text().splitlines())
    kinds = ("backend/**/*.go", "backend/**/*.sql", "backend/go.*", "packages/contracts/**/*.go")
    embedded = ("packages/contracts/schemas/*.json", "packages/contracts/openapi/*.json")
    code = (f for kind in kinds + embedded for f in ROOT.glob(kind))
    newer = [f for f in code if f.stat().st_mtime > path.stat().st_mtime and not f.name.endswith("_test.go")]
    assert not newer, f"the running backend is older than {newer[0].relative_to(ROOT)}: run `make up` again"
    return found


def log_lines(path: Path) -> list[dict[str, Any]]:
    """The JSON lines of a log. A crash also leaves lines in no form of ours."""
    return [json.loads(line) for line in path.read_text().splitlines() if line.startswith("{")]


PATIENCE = float(os.environ.get("PATIENCE", "1"))
"""How many times longer than usual to wait. More than 1 on a server that is short of processor time."""


def git(folder: Path, *command: str) -> None:
    """In a repository that a test makes."""
    who = ["-c", "user.name=a", "-c", "user.email=a@example.invalid"]
    subprocess.run(["git", "-C", str(folder), *who, *command], check=True, capture_output=True)


def eventually(what: str, check: Callable[[], bool], seconds: float = 40) -> None:
    seconds *= PATIENCE
    end = time.monotonic() + seconds
    while not check():
        assert time.monotonic() < end, f"not within {seconds:.0f} s: {what}"
        time.sleep(0.2)


def beside[T](call: Callable[[], T]) -> Future[T]:
    """Calls it in a thread that nobody waits for: what never comes back fails its test, and does not hold up the
    others or the end of them all."""
    made: Future[T] = Future()

    def run() -> None:
        try:
            made.set_result(call())
        except BaseException as error:  # it is raised where the result is asked for
            made.set_exception(error)

    Thread(target=run, daemon=True).start()
    return made


class Started:
    """The processes that a test has started: they end with it, and after that none is started any more. They are begun
    in threads that live on, so one could come just as the test ends."""

    def __init__(self) -> None:
        self._all, self._over, self._lock = list[Process](), False, Lock()

    def by[**P](self, begin: Callable[P, Process]) -> Callable[P, Process]:
        def begun(*given: P.args, **named: P.kwargs) -> Process:
            with self._lock:
                if not self._over:
                    self._all.append(begin(*given, **named))
                    return self._all[-1]
            Event().wait()  # for ever: it is asked by a thread that nobody waits for
            raise AssertionError

        return begun

    def __enter__(self) -> "Started":
        return self

    def __exit__(self, *_: object) -> None:
        with self._lock:
            self._over = True
            for process in self._all:
                if process.poll() is None:  # the number of one that has ended may be another's by now
                    kill(process)


def ends_of(engine: str, log: pytest.LogCaptureFixture) -> list[dict[str, Any]]:
    """What the log says of the ends of the engine with this name. Those of the tests before may come only now, so each
    test that asks gives its engine a name of its own."""
    ended = [r.__dict__ for r in log.records if r.getMessage() == "an engine ended"]
    return [end for end in ended if end["engine"] == engine]


def worker_settings(token: str, **more: str) -> dict[str, str]:
    dev = dev_settings()
    return {
        "PATH": os.environ["PATH"],
        "BUILD": dev["BUILD"],
        "NODE_NAME": f"test-{uuid.uuid4().hex[:8]}",
        "HATCHET_TOKEN_FILE": str(SECRETS / token),
        "HATCHET_TLS": "false",
        "LISTEN_INTERNAL": "127.0.0.1:0",
        "TRACES_ENDPOINT": dev["TRACES_ENDPOINT"],
        "BACKEND": f"http://{dev['LISTEN_INTERNAL']}",
        **more,
    }


WORKER = [sys.executable, str(Path(__file__).with_name("hatchet_worker.py"))]
