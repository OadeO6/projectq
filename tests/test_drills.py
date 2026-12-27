"""Failures that take minutes, or destroy this worktree's Hatchet. Run by hand, one at a time:

uv run pytest tests/test_drills.py --drill away -s     Hatchet is away for 2 minutes
uv run pytest tests/test_drills.py --drill lost -s     its database is lost; make up makes a new one, with new tokens
"""

import subprocess
import time
from collections.abc import Callable
from pathlib import Path

import pytest

from tests.local import ROOT, eventually
from tests.plane import Plane
from tests.test_workers import Node, new_id, recognize, sender, to_hear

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
    node = Node("cpu", plane, folder)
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
    (tmp_path / "again").mkdir()
    (tmp_path / "again/token").write_text((tmp_path / "token").read_text())
    again = Node("cpu", plane, tmp_path / "again")
    try:
        recognize(sender(), new_id())
        eventually("started again, it takes work", lambda: len(plane.said("result")) == 2)
    finally:
        again.end()
        plane.close()
