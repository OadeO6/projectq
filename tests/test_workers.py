"""The workers' real programs with the real dev Hatchet. The control plane is a stand-in (tests/plane.py). The light
worker has real translations; for the CPU node, whose engine would need 4 GB, a small program stands in its place."""

import gzip
import json
import os
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any, TextIO

import pytest
from hatchet_sdk import Hatchet
from hatchet_sdk.clients.rest.exceptions import NotFoundError
from hatchet_sdk.exceptions import IdempotencyCollisionError
from projectq_workers.light import RENDERER
from projectq_workers.settings import Settings

from tests.local import PATIENCE, ROOT, SECRETS, eventually, log_lines, worker_settings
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
    print(json.dumps({"event": "done", "id": asked["id"]}), flush=True)
"""
FOUND = {
    "segments": [],
    "summary": {"duration": 60.0, "sound_seconds": 0.0, "unexplained_sound_seconds": 0.0, "warnings": []},
}


class Node:
    """One of our programs, started as it is in production."""

    def __init__(
        self,
        program: str,
        folder: Path,
        plane: dict[str, str],
        engine: str | None = ENGINE,
        found: dict[str, Any] = FOUND,
        connects: bool = True,
        first: str = "",
    ) -> None:
        """plane: where its control plane is, and who it is there. engine: a program in the place of engine1-fork; None:
        the real one. found: what that program hears in every recording."""
        self.root = folder / "engine1"
        self.root.mkdir(parents=True)
        if engine is not None:
            (self.root / "COMMIT").write_text("6948987\n")
            (self.root / "quran_worker.py").write_text(engine)
            (self.root / "result").write_text(json.dumps(found))
        engine1 = "dev/run/engine1" if engine is None else str(self.root)
        settings = worker_settings(  # nothing that has a default: the defaults are tried too
            "hatchet_worker_token",
            **{"SOURCES": "dev/run/sources"} if program == "light" else {"ENGINE1_ROOT": engine1},
            HOME=os.environ["HOME"],  # where engine1-fork's Python finds its libraries on this server
            **plane,
        )
        self.log = folder / "log"
        with self.log.open("w") as out:
            command = ["setpriv", "--pdeathsig", "KILL", sys.executable]  # not left behind when the test is killed
            command += ["-m", f"projectq_workers.{program}"]
            if first:  # of the program, for what is no setting
                command[-2:] = ["-c", f"{first}; from projectq_workers import {program}; {program}.main()"]
            self.process = subprocess.Popen(command, cwd=ROOT, env=settings, stdout=out, stderr=out)
        try:
            sign = "waiting for tasks" if connects else '"listening"'
            loads = engine is None or program == "light"  # the models of the engine, or the tables of 13 Sources
            eventually("it has started", lambda: sign in self.log.read_text(), 300 if loads else 40)
        except AssertionError:
            self.end()
            raise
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
            self.process.wait(20 * PATIENCE)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()
        print(self.log.read_text())  # pytest shows it when a test failed


def of(plane: Plane, folder: Path) -> dict[str, str]:
    return {"CONTROL_PLANE": plane.address, "NODE_TOKEN_FILE": str(folder / "token")}


@pytest.fixture
def plane(alone: TextIO, tmp_path: Path) -> Iterator[Plane]:
    made = Plane(tmp_path)
    made.ours = OURS
    yield made
    made.close()


@pytest.fixture
def cpu(plane: Plane, tmp_path: Path) -> Iterator[Node]:
    node = Node("cpu", tmp_path, of(plane, tmp_path))
    yield node
    node.end()


@pytest.fixture
def light(plane: Plane, tmp_path: Path) -> Iterator[Node]:
    if not (ROOT / "dev/run/sources").exists():
        pytest.skip("needs the translations' tables: dev/up.sh says where")
    node = Node("light", tmp_path, of(plane, tmp_path))
    yield node
    node.end()


def sender() -> Hatchet:
    """Hatchet with the control plane's token."""
    path = SECRETS / "hatchet_control_token"
    return Settings(node_name="t", hatchet_token_file=path, hatchet_tls=False, listen_internal="127.0.0.1:0").hatchet()


@pytest.fixture(scope="module")
def control() -> Hatchet:
    return sender()


OURS = uuid.uuid4().hex[:8]
"""How the ids of this test run end. Hatchet also hands out what other tests have sent: the backend's use the same
tasks, and what nobody took waits there for a day."""


def new_id() -> str:
    text = uuid.uuid4().hex[:24] + OURS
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


def test_the_light_worker(plane: Plane, light: Node, control: Hatchet, tmp_path: Path) -> None:
    eventually("it is ready", lambda: light.ask("/readyz")[0] == 200)
    example = ROOT / "packages/contracts/examples"
    heard = gzip.compress((example / "recognition/good/repeated-verse.json").read_bytes())
    want = json.loads((example / "captions/good/repeated-verse.json").read_bytes())
    plane.order = {"step": "render", "attempt": ATTEMPT, "recognition": want["recognition"], "source": "pickthall"}
    plane.order |= {"read": plane.file("recognition", heard), "write": plane.file("captions")}
    ids = {"rendering": new_id(), "recognition": want["recognition"], "source": "pickthall"}
    rendered = send(control, "render", new_id(), **ids)
    eventually("it is rendered", lambda: status(control, rendered) == "COMPLETED")
    assert json.loads(plane.files["/captions"]) == want | {"renderer": RENDERER}

    video = ["-f", "lavfi", "-i", "color=size=64x64:duration=2", "-c:a", "aac", str(tmp_path / "in.mp4")]
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=duration=2", *video], check=True)
    plane.order = {"step": "prepare", "attempt": ATTEMPT, "longest": 60_000}
    plane.order |= {"read": plane.file("upload", (tmp_path / "in.mp4").read_bytes())}
    plane.order |= {"write_sound": plane.file("sound"), "write_track": plane.file("track")}
    prepared = send(control, "prepare", new_id(), job=new_id(), upload=new_id())
    eventually("it is prepared", lambda: status(control, prepared) == "COMPLETED")
    assert plane.files["/sound"].startswith(b"fLaC") and plane.types["/track"] == "audio/mp4"
    assert not plane.said("failure")

    # The key belongs to what a worker registers, and Hatchet does not say when there is none: M1 step 2's list.
    plane.order = {"step": "none"}
    runs_once(control, plane, "prepare", job=new_id(), upload=new_id())
    runs_once(control, plane, "render", rendering=new_id(), recognition=new_id(), source="pickthall")


def to_hear(plane: Plane) -> None:
    order: dict[str, Any] = {"step": "recognize", "attempt": ATTEMPT, "mode": "cpu", "duration": 60_000}
    plane.order = order | {"read": plane.file("sound", b"flac")}


def test_what_somebody_else_sent_is_not_wanted(plane: Plane, cpu: Node, control: Hatchet) -> None:
    to_hear(plane)
    foreign = recognize(control, new_id()[:-8] + "00000000")
    eventually("it ends without work", lambda: status(control, foreign) == "COMPLETED")
    assert not plane.asked and not cpu.heard()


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


def test_a_node_without_its_engine_takes_nothing_and_can_be_stopped(plane: Plane, tmp_path: Path) -> None:
    node = Node("cpu", tmp_path, of(plane, tmp_path), engine="raise SystemExit('no such model')", connects=False)
    try:
        eventually("it says what is missing", lambda: "no such model" in node.log.read_text())
        assert node.ask("/healthz")[0] == 200
        code, said = node.ask("/readyz")
        assert code == 503 and {"name": "engine-1", "ok": False} in json.loads(said)["checks"]
        assert "starting hatchet" not in node.log.read_text()
        node.process.terminate()
        node.process.wait(5)
    finally:
        node.end()


def test_a_node_whose_engine_is_gone_gives_up_what_waits_for_it_and_ends(
    plane: Plane, tmp_path: Path, control: Hatchet
) -> None:
    """The engine crashes on a recording and is never loaded again. Hatchet gives the run to another node."""
    dies = ENGINE.replace(
        "import json", "import json, os; os.path.exists('gone') and os._exit(3)\nimport json", 1
    ).replace("    json.dump", "    open('gone', 'w'); os._exit(9)\n    json.dump", 1)
    node = Node(
        "cpu",
        tmp_path,
        of(plane, tmp_path),
        engine=dies,
        first="from projectq_workers import kept; kept.GONE, kept.LONGER = 6, 15",
    )
    runs: list[str] = []
    try:
        to_hear(plane)
        runs.append(recognize(control, new_id()))
        eventually("the crash is told", lambda: len(plane.said("failure")) >= 1)
        assert plane.said("failure")[0]["code"] == "engine_crashed"
        eventually("the node ends", lambda: node.process.poll() is not None, 120)
        assert node.process.returncode == 1, "to be started again"
        after = [f["code"] for f in plane.said("failure")[1:]]
        assert after in ([], ["engine_failed"]), "it is given back once at the most: the last try is another node's"
        assert not plane.said("result")
    finally:
        node.end()
        for run in runs:  # or the node of the next test is given that last try
            control.runs.cancel(run)
        over = ("CANCELLED", "FAILED")
        eventually("its run has ended", lambda: all(status(control, run) in over for run in runs))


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
