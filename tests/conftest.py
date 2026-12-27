"""What the tests across parts share."""

import fcntl
import subprocess
from collections.abc import Iterator
from pathlib import Path

import pytest

from tests.local import ROOT, WORKER, eventually, worker_settings


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption("--drill", help="run this drill of tests/test_drills.py")


@pytest.fixture(scope="session")
def worker(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Path]:
    """A worker that is connected, with the workers' token, by its log."""
    env = worker_settings("hatchet_worker_token")
    log = tmp_path_factory.mktemp("worker") / "log"
    # One at a time on this setup: Hatchet would hand one session's runs to the other's worker. The worker holds the
    # lock as well, so one that was left behind is noticed too.
    with (ROOT / "dev/run/tests.lock").open("w") as lock:

        def alone() -> bool:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return False
            return True

        eventually("no other test run, nor a worker it left behind, uses this setup", alone, 120)
        with log.open("w") as out:
            process = subprocess.Popen(WORKER, env=env, stdout=out, stderr=out, pass_fds=[lock.fileno()])
    try:
        # A run sent before the worker has registered its task is lost without a trace (docs/research/orchestrator.md).
        eventually("the worker is connected", lambda: "waiting for tasks" in log.read_text())
        yield log
    finally:
        process.terminate()
        try:
            process.wait(20)
        except subprocess.TimeoutExpired:
            process.kill()
        print(log.read_text())  # pytest shows it when a test failed
