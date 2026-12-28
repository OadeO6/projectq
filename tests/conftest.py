"""What the tests across parts share."""

import fcntl
import subprocess
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any, TextIO

import pytest

from tests.local import PATIENCE, ROOT, WORKER, eventually, worker_settings


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption("--drill", help="run this drill of tests/test_drills.py")


@pytest.fixture(scope="session")
def alone() -> Iterator[TextIO]:
    """One test run at a time on this setup: Hatchet would hand one's runs to the other's worker. A worker may hold the
    lock as well, so that one that was left behind is noticed too."""
    with (ROOT / "dev/run/tests.lock").open("w") as lock:

        def mine() -> bool:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return False
            return True

        eventually("no other test run, nor a worker it left behind, uses this setup", mine, 120)
        yield lock


@pytest.fixture
def start(alone: TextIO) -> Iterator[Callable[..., Any]]:
    """Starts nodes that the running backend knows (tests/test_path.py, `node`), and ends them whatever happens."""
    from tests.test_path import node  # not above: pytest looks into this file before it can explain that one's failures

    made: list[Any] = []

    def started(name: str, folder: Path, **more: Any) -> Any:
        made.append(node(name, folder, **more))
        return made[-1]

    yield started
    for one in reversed(made):
        one.end()


@pytest.fixture(scope="session")
def worker(alone: TextIO, tmp_path_factory: pytest.TempPathFactory) -> Iterator[Path]:
    """A worker that is connected, with the workers' token, by its log."""
    env = worker_settings("hatchet_worker_token")
    log = tmp_path_factory.mktemp("worker") / "log"
    with log.open("w") as out:
        process = subprocess.Popen(WORKER, env=env, stdout=out, stderr=out, pass_fds=[alone.fileno()])
    try:
        # A run sent before the worker has registered its task is lost without a trace (docs/research/orchestrator.md).
        eventually("the worker is connected", lambda: "waiting for tasks" in log.read_text())
        yield log
    finally:
        process.terminate()
        try:
            process.wait(20 * PATIENCE)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
        print(log.read_text())  # pytest shows it when a test failed
