"""What the workers' programs share: their settings, how one runs, and how it notices that Hatchet has lost it."""

import logging
import os
import signal
import socket
import sys
import time
from collections.abc import Callable
from pathlib import Path
from threading import Event, Thread
from typing import Any

import urllib3
from hatchet_sdk import Hatchet
from hatchet_sdk.runnables.workflow import BaseWorkflow
from pydantic import Field

from projectq_workers import metrics, traces
from projectq_workers.control import Control
from projectq_workers.settings import Settings

log = logging.getLogger(__name__)

LOST = 60.0
"""Seconds in which Hatchet is there and this worker is not connected. Its own way back takes about 10."""


class NodeSettings(Settings):
    control_plane: str = Field(pattern=r"^https?://")
    """The backend's internal side: http://127.0.0.1:18101."""
    node_token_file: Path
    """What this node proves its name with."""
    engine1_root: Path
    """engine1-fork at one commit, named in its file COMMIT: it stands in for the engine package until M3."""
    engine1_python: str = "/usr/bin/python3"
    quran: Path = Path("data/quran/tanzil-uthmani-1.1.txt")

    def control(self, build: str) -> Control:
        return Control(self.control_plane, self.node_token_file, self.node_name, build)


def run(
    part: str,
    settings: Settings,
    work: Callable[[Hatchet], list[BaseWorkflow[Any]]],
    slots: int,
    ready: dict[str, Callable[[], bool]],
) -> None:
    """Until SIGTERM: then the worker takes nothing new, finishes what it has and delivers it, and ends."""
    traces.setup(part, settings.node_name, settings.build, settings.traces_endpoint)
    port = _free_port()
    hatchet = settings.hatchet(health=port)
    worker = hatchet.worker(settings.node_name, slots=slots, workflows=work(hatchet))
    metrics.serve(settings.listen_internal, settings.build, ready | {"hatchet": lambda: connected(port)})
    host, _, at = hatchet.config.host_port.rpartition(":")
    lost = Event()
    watch = (lambda: connected(port), lambda: answers(host, int(at)), lost)
    Thread(target=end_when_lost, args=watch, name="lost", daemon=True).start()
    worker.start()
    if lost.is_set():
        sys.exit(1)  # nobody asked it to end: also one who restarts only what failed starts it again


def connected(port: int) -> bool:
    """Does Hatchet take this worker's heartbeats? Only the SDK's helper process knows. The worker's own `status` stays
    HEALTHY for as long as that process lives, connected or not."""
    try:
        answer = urllib3.request("GET", f"http://127.0.0.1:{port}/health", timeout=2, retries=False)
    except urllib3.exceptions.HTTPError:
        return False
    return answer.status == 200


def answers(host: str, port: int) -> bool:
    try:
        socket.create_connection((host, port), timeout=2).close()
    except OSError:
        return False
    return True


def end_when_lost(connected: Callable[[], bool], there: Callable[[], bool], lost: Event) -> None:
    """Ends the program, as SIGTERM does, when Hatchet is there and does not know this worker any more: its database was
    lost or restored, or the token changed. The SDK would try for ever with what it was given at its start. Whoever
    runs the program starts it again, and it registers anew. While Hatchet is away nothing ends: the SDK finds back."""
    since = None
    while not lost.wait(LOST / 12):
        if connected() or not there():
            since = None
            continue
        since = since or time.monotonic()
        if time.monotonic() > since + LOST:
            log.error("Hatchet is there and does not know this worker: it ends, to be started again")
            lost.set()
            os.kill(os.getpid(), signal.SIGTERM)


def _free_port() -> int:
    """Should somebody take it before Hatchet's SDK does, the worker says that it is not ready."""
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port: int = probe.getsockname()[1]
        return port
