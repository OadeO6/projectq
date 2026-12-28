"""Failures that take minutes, or destroy this worktree's Hatchet. Run by hand, one at a time:

uv run pytest tests/test_drills.py --drill away -s     Hatchet is away for 2 minutes
uv run pytest tests/test_drills.py --drill ill -s      its database is away for 2 minutes, and it answers all the same
uv run pytest tests/test_drills.py --drill lost -s     its database is lost; make up makes a new one, with new tokens
uv run pytest tests/test_drills.py --drill real -s     four real recordings through the real engine1-fork: it needs 5 GB
                                                       of free memory, and the reference's results (REFERENCE, a folder)
uv run pytest tests/test_drills.py --drill sounds -s   our prepare gives the reference's sound: its recordings, the
                                                       smallest first, for as many SECONDS (60)

With the running backend and its storage, on the whole path (tests/test_path.py):

--drill path      the four recordings of `real`, sent as a caller does; it needs the same as that one
--drill frozen    a node of which nothing is heard for 12 s, and then for 2 minutes
--drill restart   Hatchet, and then our backend, is started again with two jobs under way and two waiting
--drill quarter   our backend is away for 15 minutes while a node is handed a run
"""

import json
import os
import signal
import subprocess
import time
from collections.abc import Callable
from pathlib import Path
from threading import Event

import pytest
from projectq_workers import preparing
from projectq_workers.engine1.link import Engine1, Listener
from projectq_workers.engine1.recognition import recognition
from projectq_workers.fault import Fault

from tests.local import ROOT, eventually
from tests.plane import Plane
from tests.test_path import captions, ended, node, now, send, video
from tests.test_workers import Node, new_id, of, recognize, sender, to_hear

REAL = ("video-8c2acdc3", "video-94cc8ec5", "video-2b51c511", "video-2981cb0b")
COMPOSE = ["docker", "compose", "--env-file", "dev/.env", "-f", "dev/compose.yml"]


@pytest.fixture
def drill(request: pytest.FixtureRequest) -> Callable[[str], None]:
    def wanted(name: str) -> None:
        if request.config.getoption("--drill") != name:
            pytest.skip(f"a drill: --drill {name}")

    return wanted


def compose(*command: str) -> None:
    subprocess.run([*COMPOSE, *command], cwd=ROOT, check=True, capture_output=True)


def at_work(plane: Plane, folder: Path) -> Node:
    node = Node("cpu", folder, of(plane, folder))
    to_hear(plane)
    (node.root / "hold").touch()
    recognize(sender(), new_id())
    eventually("the engine works", lambda: len(node.heard()) == 1)
    return node


def delivers(plane: Plane, node: Node) -> None:
    (node.root / "hold").unlink()
    eventually("what it had is delivered", lambda: len(plane.said("result")) == 1, 10)
    assert not plane.said("failure")


def test_hatchet_is_away(drill: Callable[[str], None], tmp_path: Path) -> None:
    drill("away")
    plane = Plane(tmp_path)
    node = at_work(plane, tmp_path)
    try:
        compose("stop", "--timeout", "2", "hatchet-engine")
        time.sleep(60)
        delivers(plane, node)
        assert node.ask("/readyz")[0] == 503
        time.sleep(60)
        compose("start", "hatchet-engine")
        back = time.monotonic()
        eventually("it is connected again", lambda: node.ask("/readyz")[0] == 200, 60)
        print(f"connected again after {time.monotonic() - back:.0f} s")
        recognize(sender(), new_id())
        eventually("it takes work again", lambda: len(plane.said("result")) == 2)
        time.sleep(70)
        assert node.process.poll() is None, "it found back, and stays"
    finally:
        compose("start", "hatchet-engine")
        node.end()
        plane.close()


def test_hatchet_is_ill(drill: Callable[[str], None], tmp_path: Path) -> None:
    drill("ill")
    plane = Plane(tmp_path)
    node = at_work(plane, tmp_path)
    try:
        compose("stop", "--timeout", "3", "hatchet-pg")
        time.sleep(100)
        assert node.process.poll() is None, "it does not end while Hatchet itself is ill"
        delivers(plane, node)
        time.sleep(20)
        compose("start", "hatchet-pg")
        back = time.monotonic()
        eventually("it is connected", lambda: node.ask("/readyz")[0] == 200, 90)
        print(f"connected {time.monotonic() - back:.0f} s after the database was back")
        eventually("it takes work again", lambda: takes_work(plane), 60)
        assert node.process.poll() is None
    finally:
        compose("start", "hatchet-pg")
        node.end()
        plane.close()


def takes_work(plane: Plane) -> bool:
    before = len(plane.said("result"))
    try:
        recognize(sender(), new_id())
    except Exception:  # Hatchet is still finding itself
        return False
    time.sleep(3)
    return len(plane.said("result")) > before


def test_real_recordings(drill: Callable[[str], None], tmp_path: Path) -> None:
    drill("real")
    results = Path(os.environ["REFERENCE"]) / "results"
    engine = Engine1(ROOT / "dev/run/engine1", "/usr/bin/python3", ROOT / "data/quran/tanzil-uthmani-1.1.txt")
    listener = Listener(engine)
    for name in REAL:
        reference = json.loads((results / name / "result.json").read_text())
        sound = tmp_path / "sound.flac"
        made = preparing.prepare(Path(reference["about"]["file"]), sound, tmp_path / "track", 3_600_000, Event())
        assert made["sound_hash"] == reference["about"]["sound"], name
        heard = listener.listen(sound, Event())
        made_by = heard.made_by.model_dump()
        assert heard == recognition(reference["json"], made_by), name
        print(f"{name}: the same {len(heard.words)} words, with the same times, in {len(heard.captions)} captions")


def test_our_sound_is_the_references(drill: Callable[[str], None], tmp_path: Path) -> None:
    drill("sounds")
    known = [json.loads(f.read_text()) for f in (Path(os.environ["REFERENCE"]) / "results").glob("*/result.json")]
    known.sort(key=lambda one: Path(one["about"]["file"]).stat().st_size)
    end, tried, refused = time.monotonic() + float(os.environ.get("SECONDS", 60)), 0, 0
    for one in known:
        if time.monotonic() > end:
            break
        file, error = Path(one["about"]["file"]), one["json"].get("error")
        try:
            made = preparing.prepare(file, tmp_path / "sound", tmp_path / "track", 3_600_000, Event())
            assert not error and made["sound_hash"] == one["about"]["sound"], file
        except Fault as fault:
            assert error and (fault.code, fault.retryable) == (error["code"], False), f"{file}: {fault}"
            refused += 1
        tried += 1
    print(f"{tried} of {len(known)} recordings: the same sound, or refused for the same reason ({refused})")
    assert tried


def test_hatchet_loses_its_database(drill: Callable[[str], None], tmp_path: Path) -> None:
    drill("lost")
    env = ROOT / "dev/.env"
    name = next(line.removeprefix("DEV_NAME=") for line in env.read_text().splitlines() if line.startswith("DEV_NAME="))
    plane = Plane(tmp_path)
    node = at_work(plane, tmp_path)
    try:
        compose("rm", "-sf", *(f"hatchet-{part}" for part in ("engine", "dashboard", "setup", "migrate", "pg")))
        volumes = [f"{name}_hatchet-{part}" for part in ("pg", "certs", "config")]
        subprocess.run(["docker", "volume", "rm", *volumes], check=True, capture_output=True)
        tokens = ("HATCHET_CONTROL_TOKEN=", "HATCHET_WORKER_TOKEN=", "# Valid for a year")
        env.write_text("".join(f"{x}\n" for x in env.read_text().splitlines() if not x.startswith(tokens)))
        subprocess.run(["make", "up"], cwd=ROOT, check=True, capture_output=True)
        assert node.process.poll() is None and node.ask("/readyz")[0] == 503, "it says that it is not connected"
        delivers(plane, node)
        back = time.monotonic()
        assert node.process.wait(120) == 1, "it ends, to be started again"
        print(f"it ended {time.monotonic() - back:.0f} s after it had delivered")
    finally:
        node.end()
    again = Node("cpu", tmp_path / "again", of(plane, tmp_path))
    try:
        recognize(sender(), new_id())
        eventually("started again, it takes work", lambda: len(plane.said("result")) == 2)
    finally:
        again.end()
        plane.close()


def test_real_recordings_on_the_whole_path(drill: Callable[[str], None], tmp_path: Path) -> None:
    drill("path")
    results = Path(os.environ["REFERENCE"]) / "results"
    nodes = [node("light-1", tmp_path), node("cpu-1", tmp_path, engine=None)]
    try:
        for name in REAL:
            reference = json.loads((results / name / "result.json").read_text())
            began = time.monotonic()
            job = ended(send(Path(reference["about"]["file"]).read_bytes(), "yusuf_ali"), 1200)
            made = captions(job, "yusuf_ali")
            want = recognition(reference["json"], {"engine": "0", "build": "b", "models": "m", "mode": "cpu"})
            assert [(c["start"], c["end"]) for c in made["captions"]] == [(c.start, c.end) for c in want.captions], name
            took = time.monotonic() - began
            print(f"{name}: {len(made['captions'])} captions at the reference's times, {took:.0f} s after it was sent")
    finally:
        for one in nodes:
            one.end()


def to_all(program: int, what: signal.Signals) -> None:
    """To a program and to everything that it has started."""
    children: dict[int, list[int]] = {}
    for process in filter(str.isdigit, os.listdir("/proc")):
        try:
            parent = int(Path(f"/proc/{process}/stat").read_text().rsplit(")", 1)[1].split()[1])
        except (FileNotFoundError, ProcessLookupError):  # it has just ended
            continue
        children.setdefault(parent, []).append(int(process))
    family = [program]
    for one in family:
        family += children.get(one, [])
    for one in family:
        os.kill(one, what)


def test_a_node_that_freezes(drill: Callable[[str], None], tmp_path: Path) -> None:
    """As one whose network is cut, or whose machine hangs: nothing is heard of it, and then it goes on."""
    drill("frozen")
    light, first = node("light-1", tmp_path), node("cpu-1", tmp_path)
    others: list[Node] = []
    try:
        (first.root / "hold").touch()
        job = send(video(tmp_path / "video.mp4"), "yusuf_ali")
        eventually("the engine works", lambda: len(first.heard()) == 1, 120)
        to_all(first.process.pid, signal.SIGSTOP)
        time.sleep(12)
        to_all(first.process.pid, signal.SIGCONT)
        (first.root / "hold").unlink()
        assert ended(job)["state"] == "completed" and len(first.heard()) == 1, "it finished what it had"

        (first.root / "hold").touch()
        job = send(video(tmp_path / "video.mp4"), "yusuf_ali")
        eventually("the engine works", lambda: len(first.heard()) == 2, 120)
        to_all(first.process.pid, signal.SIGSTOP)
        silent = time.monotonic()
        others.append(node("cpu-2", tmp_path))
        done = captions(ended(job, 240), "yusuf_ali")
        print(f"done elsewhere {time.monotonic() - silent:.0f} s after the silence began")
        time.sleep(max(0, silent + 120 - time.monotonic()))
        to_all(first.process.pid, signal.SIGCONT)
        (first.root / "hold").unlink()
        time.sleep(90)  # it delivers too late, and finds back to Hatchet or ends to be started again
        assert captions(now(job), "yusuf_ali") == done, "one result counts"
        others.pop().end()
        if first.process.poll() is not None:
            assert first.process.returncode == 1
            print("it ended by itself, to be started again")
            others.append(node("cpu-1", tmp_path / "again"))
        assert ended(send(video(tmp_path / "video.mp4"), "yusuf_ali"))["state"] == "completed", "it works again"
    finally:
        for one in (*others, first, light):
            one.end()


@pytest.mark.parametrize("what", ["hatchet", "backend"])
def test_a_restart_loses_nothing_and_repeats_nothing(drill: Callable[[str], None], tmp_path: Path, what: str) -> None:
    drill("restart")
    nodes = [node(name, tmp_path) for name in ("light-1", "cpu-1", "cpu-2")]
    try:
        for one in nodes[1:]:
            (one.root / "hold").touch()
        jobs = [send(video(tmp_path / "video.mp4"), "yusuf_ali") for _ in range(4)]
        eventually("two are under way", lambda: all(len(one.heard()) == 1 for one in nodes[1:]), 120)
        if what == "hatchet":
            compose("restart", "hatchet-engine")
        else:
            backend("stop")
            time.sleep(5)
            backend("start")
        for one in nodes[1:]:
            (one.root / "hold").unlink()
        assert [ended(job, 240)["state"] for job in jobs] == ["completed"] * 4
        assert sum(len(one.heard()) for one in nodes[1:]) == 4, "none was heard twice"
    finally:
        for one in nodes:
            one.end()


def test_the_backend_is_away_while_a_run_is_handed_out(drill: Callable[[str], None], tmp_path: Path) -> None:
    drill("quarter")
    light = node("light-1", tmp_path)
    nodes = [light]
    try:
        job = send(video(tmp_path / "video.mp4"), "yusuf_ali")
        eventually("it waits for a node", lambda: now(job)["state"] == "queued", 120)
        backend("stop")
        nodes.append(node("cpu-1", tmp_path))
        time.sleep(15 * 60)
        assert not nodes[1].heard() and nodes[1].process.poll() is None
        backend("start")
        assert ended(job, 240)["state"] == "completed" and len(nodes[1].heard()) == 1
    finally:
        backend("start")
        for one in nodes:
            one.end()


def backend(what: str) -> None:
    """Of this worktree's setup."""
    if what == "start":
        subprocess.run(["make", "up"], cwd=ROOT, check=True, capture_output=True)
    else:
        os.kill(int((ROOT / "dev/run/backend.pid").read_text()), signal.SIGTERM)
