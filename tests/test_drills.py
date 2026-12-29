"""Failures that take minutes, or destroy this worktree's Hatchet. Run by hand, one at a time:

uv run pytest tests/test_drills.py --drill away -s     Hatchet is away for 2 minutes
uv run pytest tests/test_drills.py --drill ill -s      its database is away for 2 minutes, and it answers all the same
uv run pytest tests/test_drills.py --drill lost -s     its database is lost; make up makes a new one, with new tokens
uv run pytest tests/test_drills.py --drill real -s     four real recordings through the real engine1-fork: it needs 5 GB
                                                       of free memory, and the reference's results (REFERENCE, a folder)
uv run pytest tests/test_drills.py --drill sounds -s   our prepare gives the reference's sound: its recordings, the
                                                       smallest first, for as many SECONDS (60)

On the whole path (tests/test_path.py), with the running backend and its storage:

--drill path      the four recordings of `real`, sent as a caller does; it needs the same as that one
--drill frozen    a node of which nothing is heard for 12 s, and then for 2 minutes: its machine hangs
--drill cut       the same, but only its network is away, and its engine goes on
--drill restart   Hatchet, and then our backend, is started again with two jobs under way and two waiting

--drill quarter   the control plane is away for 15 minutes while a node is handed a run: with the stand-in
"""

import json
import os
import signal
import subprocess
import time
from collections.abc import Callable, Iterator
from contextlib import suppress
from datetime import UTC, datetime
from pathlib import Path
from threading import Event

import pytest
from hatchet_sdk.token import get_addresses_from_jwt
from projectq_workers import preparing
from projectq_workers.engine1.link import Engine1, Listener
from projectq_workers.engine1.recognition import recognition
from projectq_workers.fault import Fault

from tests.line import Line
from tests.local import ROOT, SECRETS, dev_settings, eventually, log_lines
from tests.plane import Plane
from tests.test_path import Start, captions, ended, now, send, video
from tests.test_workers import OURS, Node, new_id, of, recognize, sender, status, to_hear

REAL = ("video-8c2acdc3", "video-94cc8ec5", "video-2b51c511", "video-2981cb0b")
COMPOSE = ["docker", "compose", "--env-file", "dev/.env", "-f", "dev/compose.yml"]


@pytest.fixture
def drill(request: pytest.FixtureRequest) -> Callable[[str], None]:
    def wanted(name: str) -> None:
        if request.config.getoption("--drill") != name:
            pytest.skip(f"a drill: --drill {name}")
        request.getfixturevalue("alone")

    return wanted


def owned() -> None:
    """`dev/run` may be a link to the setup of another worktree, which somebody else is using."""
    linked = [name for name in ("dev/run", "dev/.env") if (ROOT / name).is_symlink()]
    assert not linked, "this setup is not ours to stop"


def compose(*command: str) -> None:
    owned()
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


def test_real_recordings_on_the_whole_path(drill: Callable[[str], None], start: Start, tmp_path: Path) -> None:
    drill("path")
    results = Path(os.environ["REFERENCE"]) / "results"
    start("light-1", tmp_path)
    start("cpu-1", tmp_path, engine=None)
    for name in REAL:
        reference = json.loads((results / name / "result.json").read_text())
        began = time.monotonic()
        file = Path(reference["about"]["file"]).read_bytes()
        job = ended(send(file, "yusuf_ali", force=True), 1200)  # force: also when this backend knows the sound
        assert not job["outputs"]["captions"]["made_by"]["reused"]
        want = recognition(reference["json"], {"engine": "0", "build": "b", "models": "m", "mode": "cpu"})
        for made, meant in zip(captions(job, "yusuf_ali")["captions"], want.captions, strict=True):
            words = want.words[meant.first : meant.last + 1]
            assert made["words"] == [[w.start, w.end] for w in words], name
            spans = [(f"{v['surah']}:{v['ayah']}", range(v["words"][0], v["words"][1] + 1)) for v in made["verses"]]
            refs = [f"{verse}:{n}" for verse, numbers in spans for n in numbers]
            assert refs == [w.ref for w in words if w.ref[0].isdigit()], name  # the others are of a formula
        took = time.monotonic() - began
        print(f"{name}: the reference's {len(want.words)} words and times, {took:.0f} s after it was sent")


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
        with suppress(ProcessLookupError):
            os.kill(one, what)


@pytest.fixture
def lines() -> Iterator[list[Line]]:
    """From a node to our backend, to Hatchet's API and to its engine. Not to storage, which a node needs before the
    engine works and not while it does."""
    api, engine = get_addresses_from_jwt((SECRETS / "hatchet_worker_token").read_text().strip())
    made = [Line(to) for to in (dev_settings()["LISTEN_INTERNAL"], api.removeprefix("http://"), engine)]
    yield made
    for line in made:
        line.end()


@pytest.mark.parametrize("what", ["frozen", "cut"])
def test_a_node_of_which_nothing_is_heard(
    drill: Callable[[str], None], start: Start, tmp_path: Path, request: pytest.FixtureRequest, what: str
) -> None:
    """frozen: as when its machine hangs, and the engine with it. cut: its network is away; the engine goes on, and is
    done before anybody can be told."""
    drill(what)
    lines: list[Line] = request.getfixturevalue("lines")
    plane, api, engine = (line.address for line in lines)
    # Hatchet's addresses are written in the token, which is signed: so they are changed where the SDK has read them.
    other = f"import hatchet_sdk.config as c; c.get_addresses_from_jwt = lambda _: ('http://{api}', '{engine}')"
    start("light-1", tmp_path)
    first = start("cpu-1", tmp_path, plane=plane, first=other)

    def too_late() -> int:
        """So many results of the first node came after another's."""
        said = [line for line in log_lines(ROOT / "dev/run/backend.log") if line["msg"] == "result"]
        return sum((line["node"], line["outcome"]) == ("cpu-1", "late") for line in said)

    already = too_late()

    def silence() -> None:
        if what == "frozen":
            to_all(first.process.pid, signal.SIGSTOP)
        for line in lines if what == "cut" else []:
            line.cut()
        (first.root / "hold").unlink()  # a frozen engine only sees it when it goes on

    def end_of_silence() -> None:
        to_all(first.process.pid, signal.SIGCONT)
        for line in lines:
            line.mend()

    try:
        (first.root / "hold").touch()
        job = send(video(tmp_path / "video.mp4"), "yusuf_ali")
        eventually("the engine works", lambda: len(first.heard()) == 1, 120)
        silence()
        time.sleep(12)
        mended = datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")
        end_of_silence()
        assert ended(job)["state"] == "completed" and len(first.heard()) == 1, "it finished what it had"
        assert now(job)["times"]["ended"] >= mended, "something was heard of it"

        (first.root / "hold").touch()
        job = send(video(tmp_path / "video.mp4"), "yusuf_ali")
        eventually("the engine works", lambda: len(first.heard()) == 2, 120)
        silence()
        silent = time.monotonic()
        second = start("cpu-2", tmp_path)
        done = captions(ended(job, 240), "yusuf_ali")
        assert len(second.heard()) == 1
        print(f"done elsewhere {time.monotonic() - silent:.0f} s after the silence began")
        time.sleep(max(0, silent + 120 - time.monotonic()))
    finally:
        end_of_silence()
    second.end()

    def back() -> bool:
        try:
            return first.process.poll() is not None or first.ask("/readyz")[0] == 200
        except OSError:  # it has just ended, or takes its time
            return False

    eventually("it finds back to Hatchet, or ends to be started again", back, 240)
    if what == "cut":  # a frozen engine may be told to stop before it has a result
        eventually("its own result comes, and is refused", lambda: too_late() > already, 120)
    if first.process.poll() is not None:
        assert first.process.returncode == 1
        print("it ended by itself, to be started again")
        first = start("cpu-1", tmp_path / "again")
    before = len(first.heard())
    assert ended(send(video(tmp_path / "video.mp4"), "yusuf_ali"))["state"] == "completed", "it works again"
    assert len(first.heard()) == before + 1
    # Asked last: the first node takes one run at a time, so whatever it still had to say of the other job is said.
    assert captions(now(job), "yusuf_ali") == done, "one result counts"
    print(f"{too_late() - already} results came too late")


@pytest.mark.parametrize("what", ["hatchet", "backend"])
def test_a_restart_loses_nothing_and_repeats_nothing(
    drill: Callable[[str], None], start: Start, tmp_path: Path, what: str
) -> None:
    drill("restart")
    start("light-1", tmp_path)
    nodes = [start(name, tmp_path) for name in ("cpu-1", "cpu-2")]
    for one in nodes:
        (one.root / "hold").touch()
    jobs = [send(video(tmp_path / "video.mp4"), "yusuf_ali") for _ in range(4)]
    eventually("two are under way", lambda: all(len(one.heard()) == 1 for one in nodes), 120)
    if what == "hatchet":
        compose("restart", "hatchet-engine")
    else:
        restart_backend()
    for one in nodes:
        (one.root / "hold").unlink()
    assert [ended(job, 240)["state"] for job in jobs] == ["completed"] * 4
    assert sum(len(one.heard()) for one in nodes) == 4, "none was heard twice"


def test_the_control_plane_is_away_while_a_run_is_handed_out(drill: Callable[[str], None], tmp_path: Path) -> None:
    """With the stand-in, which answers nothing but 503. The run waits with its node, and uses up none of its tries."""
    drill("quarter")
    plane = Plane(tmp_path)
    plane.ours = OURS
    node = Node("cpu", tmp_path, of(plane, tmp_path))
    try:
        to_hear(plane)
        plane.fail = [503] * 100_000
        control = sender()
        run = recognize(control, new_id())
        eventually("the node asks for the order", lambda: len(plane.fail) < 100_000)
        time.sleep(15 * 60)
        assert status(control, run) == "RUNNING" and not node.heard() and node.process.poll() is None
        plane.fail = []
        eventually("it is heard and delivered", lambda: len(plane.said("result")) == 1, 60)
        eventually("the run is done", lambda: status(control, run) == "COMPLETED")
        assert len(plane.said("start")) == 1 and not plane.said("failure"), "one Attempt"
    finally:
        node.end()
        plane.close()


def restart_backend() -> None:
    """That of this worktree's setup, as it is: `make up` would build it anew."""
    owned()
    pid, run = int((ROOT / "dev/run/backend.pid").read_text()), ROOT / "dev/run"
    os.kill(pid, signal.SIGTERM)
    eventually("the backend has ended", lambda: not Path(f"/proc/{pid}").exists(), 60)
    subprocess.run(["make", "up"], cwd=ROOT, check=True, capture_output=True)
    assert int((run / "backend.pid").read_text()) != pid
