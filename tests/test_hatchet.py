"""The two tokens `make up` makes, against the real dev Hatchet: each can do its work, and what the other's work is it
cannot (docs/security.md)."""

import json
import subprocess
import uuid
from pathlib import Path

import pytest
from hatchet_sdk import Hatchet
from hatchet_sdk.clients.rest.exceptions import NotFoundError, UnauthorizedException
from hatchet_sdk.types.run_status import RunStatus
from projectq_workers.settings import Settings

from tests.local import PATIENCE, SECRETS, WORKER, eventually, worker_settings


def client(token: str) -> Hatchet:
    path = SECRETS / token
    assert path.exists(), "these tests need the local setup: run `make up`"
    settings = Settings(node_name="test", hatchet_token_file=path, hatchet_tls=False, listen_internal="127.0.0.1:0")
    return settings.hatchet()


def test_the_control_token_starts_follows_and_cancels_what_the_worker_runs(worker: Path) -> None:
    control = client("hatchet_control_token")
    task = control.stubs.task(name="test-task", input_validator=dict[str, bool])

    def status(run: str) -> RunStatus | None:
        try:
            return control.runs.get_status(run)
        except NotFoundError:  # right after sending, Hatchet may not know the run yet (docs/deployment.md)
            return None

    done = task.run({"wait": False}, wait_for_result=False).workflow_run_id
    eventually("a run completes", lambda: status(done) == "COMPLETED")

    waiting = task.run({"wait": True}, wait_for_result=False).workflow_run_id
    eventually("it runs", lambda: status(waiting) == "RUNNING")
    control.runs.cancel(waiting)
    eventually("it is cancelled", lambda: status(waiting) == "CANCELLED")


def test_the_worker_token_can_start_and_read_runs(worker: Path) -> None:
    """Not what we would choose, but what Hatchet gives: the reason why inputs hold ids only (docs/security.md)."""
    node = client("hatchet_worker_token")
    task = node.stubs.task(name="test-task", input_validator=dict[str, bool])
    run = task.run({"wait": False}, wait_for_result=False).workflow_run_id

    def readable() -> bool:
        try:
            return node.runs.get_status(run) == "COMPLETED"
        except NotFoundError:
            return False

    eventually("it reads the run it started", readable)


def test_the_worker_token_cannot_cancel() -> None:
    with pytest.raises(UnauthorizedException, match="does not have a capability that allows V1TaskCancel"):
        client("hatchet_worker_token").runs.cancel(str(uuid.uuid4()))


def test_the_control_token_cannot_be_a_worker() -> None:
    env = worker_settings("hatchet_control_token")
    ended = subprocess.run(WORKER, env=env, capture_output=True, text=True, timeout=60 * PATIENCE)
    assert "PERMISSION_DENIED" in ended.stdout + ended.stderr


def test_the_sdk_logs_in_our_form(worker: Path) -> None:
    """Hatchet's SDK, in the worker and in the helper process it starts, writes lines like everybody else's."""
    for line in worker.read_text().splitlines():
        assert json.loads(line)["part"] == "test-worker"
