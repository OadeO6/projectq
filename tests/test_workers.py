"""The workers' real programs with the real dev Hatchet. The control plane is a stand-in (tests/plane.py), and a small
program stands in engine1-fork's place: what is tried here is what lies between them."""

import json
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from hatchet_sdk import Hatchet
from hatchet_sdk.clients.rest.exceptions import NotFoundError
from hatchet_sdk.exceptions import IdempotencyCollisionError
from projectq_workers.settings import Settings

from tests.local import ROOT, SECRETS, eventually, log_lines, worker_settings
from tests.plane import ATTEMPT, Plane

ENGINE = """
import json, os, sys, time
print(json.dumps({"event": "ready"}), flush=True)
for line in sys.stdin:
    asked = json.loads(line)
    open("heard", "a").write(f"{os.getpid()}\\n")
    while os.path.exists("hold"):
        time.sleep(0.05)
    json.dump(json.load(open("result")), open(asked["out"], "w"))
    print(json.dumps({"event": "done", "id": 1}), flush=True)
"""
FOUND = {
    "segments": [],
    "summary": {"duration": 60.0, "sound_seconds": 0.0, "unexplained_sound_seconds": 0.0, "warnings": []},
}


class Node:
    """One of our programs, started as it is in production."""

    def __init__(self, program: str, plane: Plane, folder: Path) -> None:
        self.root = folder / "engine1"
        self.root.mkdir()
        (self.root / "COMMIT").write_text("6948987\n")
        (self.root / "quran_worker.py").write_text(ENGINE)
        (self.root / "result").write_text(json.dumps(FOUND))
        settings = worker_settings(
            "hatchet_worker_token",
            CONTROL_PLANE=plane.address,
            NODE_TOKEN_FILE=str(folder / "token"),
            ENGINE1_ROOT=str(self.root),
            ENGINE1_PYTHON=sys.executable,
        )
        self.log = folder / "log"
        with self.log.open("w") as out:
            command = [sys.executable, "-m", f"projectq_workers.{program}"]
            self.process = subprocess.Popen(command, cwd=ROOT, env=settings, stdout=out, stderr=out)
        eventually("it is connected", lambda: "waiting for tasks" in self.log.read_text())
        self.address = next(line["address"] for line in log_lines(self.log) if line["msg"] == "listening")

    def ask(self, path: str) -> tuple[int, str]:
        try:
            with urllib.request.urlopen(f"http://{self.address}{path}", timeout=5) as answer:
                return answer.status, answer.read().decode()
        except urllib.error.HTTPError as error:
            return error.code, error.read().decode()

    def heard(self) -> list[str]:
        file = self.root / "heard"
        return file.read_text().split() if file.exists() else []

    def end(self) -> None:
        self.process.terminate()
        try:
            self.process.wait(20)
        except subprocess.TimeoutExpired:
            self.process.kill()
        print(self.log.read_text())  # pytest shows it when a test failed


@pytest.fixture
def plane(tmp_path: Path) -> Iterator[Plane]:
    made = Plane(tmp_path)
    yield made
    made.close()


@pytest.fixture
def cpu(plane: Plane, tmp_path: Path) -> Iterator[Node]:
    node = Node("cpu", plane, tmp_path)
    yield node
    node.end()


@pytest.fixture
def light(plane: Plane, tmp_path: Path) -> Iterator[Node]:
    node = Node("light", plane, tmp_path)
    yield node
    node.end()


def sender() -> Hatchet:
    """Hatchet with the control plane's token."""
    path = SECRETS / "hatchet_control_token"
    return Settings(node_name="t", hatchet_token_file=path, hatchet_tls=False, listen_internal="127.0.0.1:0").hatchet()


@pytest.fixture(scope="module")
def control() -> Hatchet:
    return sender()


def new_id() -> str:
    text = uuid.uuid4().hex
    return f"{text[:8]}-{text[8:12]}-7{text[13:16]}-8{text[17:20]}-{text[20:]}"


def send(control: Hatchet, task: str, dispatch: str, **ids: str) -> str:
    given = {"dispatch": dispatch} | ids
    stub = control.stubs.task(name=task, input_validator=dict[str, str])
    return stub.run(given, wait_for_result=False).workflow_run_id


def recognize(control: Hatchet, dispatch: str) -> str:
    return send(control, "recognize-cpu", dispatch, work=new_id(), audio=new_id())


def status(control: Hatchet, run: str) -> str | None:
    try:
        return control.runs.get_status(run)
    except NotFoundError:  # right after sending, Hatchet may not know the run yet
        return None


def runs_once(control: Hatchet, plane: Plane, task: str, **ids: str) -> None:
    dispatch = new_id()
    first = send(control, task, dispatch, **ids)
    with pytest.raises(IdempotencyCollisionError):
        send(control, task, dispatch, **ids)
    eventually(f"{task} has run", lambda: status(control, first) == "COMPLETED")
    with pytest.raises(IdempotencyCollisionError):  # nor after it has ended
        send(control, task, dispatch, **ids)
    time.sleep(1)
    assert [s["dispatch"] for s in plane.said("start")].count(dispatch) == 1


def test_a_task_of_the_light_worker_started_twice_runs_once(plane: Plane, light: Node, control: Hatchet) -> None:
    """The key belongs to what a worker registers, and Hatchet does not say when there is none: M1 step 2's list."""
    runs_once(control, plane, "prepare", job=new_id(), upload=new_id())
    runs_once(control, plane, "render", rendering=new_id(), recognition=new_id(), source="pickthall")


def to_hear(plane: Plane) -> None:
    order: dict[str, Any] = {"step": "recognize", "attempt": ATTEMPT, "mode": "cpu", "duration": 60_000}
    plane.order = order | {"read": plane.file("sound", b"flac")}


def test_the_cpu_node(plane: Plane, cpu: Node, control: Hatchet) -> None:
    runs_once(control, plane, "recognize-cpu", work=new_id(), audio=new_id())
    eventually("it is ready", lambda: cpu.ask("/readyz")[0] == 200)
    assert cpu.ask("/healthz") == (200, '{"status": "ok"}') and "build_info" in cpu.ask("/metrics")[1]

    to_hear(plane)
    (cpu.root / "hold").touch()
    cancelled = recognize(control, new_id())
    eventually("the engine works", lambda: len(cpu.heard()) == 1)
    control.runs.cancel(cancelled)
    eventually("the engine is killed, and we hear of it", lambda: bool(plane.said("failure")), 10)
    assert plane.said("failure")[0]["code"] == "cancelled"
    (cpu.root / "hold").unlink()
    done = recognize(control, new_id())
    eventually("the next recording is heard", lambda: status(control, done) == "COMPLETED")
    assert len(plane.said("result")) == 1 and len(set(cpu.heard())) == 2, "by a new engine"


def test_a_node_that_is_stopped_finishes_and_delivers(plane: Plane, cpu: Node, control: Hatchet) -> None:
    to_hear(plane)
    (cpu.root / "hold").touch()
    run = recognize(control, new_id())
    eventually("the engine works", lambda: len(cpu.heard()) == 1)
    cpu.process.send_signal(signal.SIGTERM)
    time.sleep(3)
    assert cpu.process.poll() is None and not plane.said("failure"), "it goes on"
    later = recognize(control, new_id())
    (cpu.root / "hold").unlink()
    eventually("it delivers", lambda: len(plane.said("result")) == 1)
    eventually("it ends", lambda: cpu.process.poll() is not None)
    assert cpu.process.returncode == 0 and status(control, run) == "COMPLETED"
    assert len(plane.said("start")) == 1 and status(control, later) == "QUEUED", "it takes nothing new"
    control.runs.cancel(later)
