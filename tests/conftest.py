"""What the tests across parts share."""

import subprocess
from collections.abc import Iterator
from pathlib import Path

import pytest

from tests.local import WORKER, eventually, worker_settings


@pytest.fixture(scope="session")
def worker(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Path]:
    """A worker that is connected, with the workers' token, by its log."""
    log = tmp_path_factory.mktemp("worker") / "log"
    with log.open("w") as out:
        process = subprocess.Popen(WORKER, env=worker_settings("hatchet_worker_token"), stdout=out, stderr=out)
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
