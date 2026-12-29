"""What the workers' programs share: their settings, how one runs, and how it notices that Hatchet has lost it."""

import logging
import os
import signal
import socket
import sys
import time
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from threading import Event, Thread
from typing import Any, Protocol

import grpc
import urllib3
from hatchet_sdk import Hatchet
from hatchet_sdk.connection import new_conn
from hatchet_sdk.contracts.v1.workflows_pb2 import GetRunDetailsRequest
from hatchet_sdk.contracts.v1.workflows_pb2_grpc import AdminServiceStub
from hatchet_sdk.runnables.workflow import BaseWorkflow
from hatchet_sdk.utils.api_auth import create_authorization_header
from pydantic import Field

from projectq_workers import kept, metrics, traces
from projectq_workers.control import Away, Control, Unknown
from projectq_workers.settings import Settings

log = logging.getLogger(__name__)

LOOK = 5.0
LOST = 60.0
"""Seconds in which Hatchet is well and this worker is not connected (its own way back takes about 10), or in which the
control plane does not take its token."""


class NodeSettings(Settings):
    build: str
    """The commit it was built from. It is written into every Attempt: an unknown one would hide which code made a
    result (R12)."""
    control_plane: str = Field(pattern=r"^https?://")
    """The backend's internal side: http://127.0.0.1:18101."""
    node_token_file: Path
    """What this node proves its name with."""

    def control(self, build: str) -> Control:
        return Control(self.control_plane, self.node_token_file, self.node_name, build)


class Engine(Protocol):
    """What a worker cannot work without."""

    def loaded(self) -> bool: ...
    def gone_since(self) -> float | None:
        """Since when (time.monotonic) it is not to be expected that it comes back. None: it is there, or may come."""


def run(
    part: str,
    settings: Settings,
    work: Callable[[Hatchet], list[BaseWorkflow[Any]]],
    slots: int,
    engines: Mapping[str, Engine],
    controls: list[Control],
) -> None:
    """Until SIGTERM: then the worker takes nothing new, finishes what it has and delivers it, and ends.

    It connects to Hatchet once each of `engines` is loaded and the control plane knows it: before, it would be
    handed work that it cannot do, and use up the tries of jobs that others could have done.

    controls: what the tasks of `work` speak through."""
    traces.setup(part, settings.node_name, settings.build, settings.traces_endpoint)
    port = _free_port()

    def unknown() -> bool:
        return any(control.unknown for control in controls)

    hatchet = settings.hatchet(health=port)
    introduced = Event()
    checks: dict[str, Callable[[], bool]] = {name: engine.loaded for name, engine in engines.items()}
    checks |= {"control plane": lambda: introduced.is_set() and not unknown()}
    metrics.serve(settings.listen_internal, settings.build, checks | {"hatchet": lambda: connected(port)})
    wait_for(engines)
    introduce(controls[0])
    introduced.set()
    wait_for(engines)  # to be known may have taken hours, and an engine may have gone meanwhile
    # Not earlier: from here on SIGTERM is the SDK's, and before its worker runs it does nothing.
    worker = hatchet.worker(settings.node_name, slots=slots, workflows=work(hatchet))
    ended = Event()
    troubles = [Trouble("Hatchet is well and does not know it", LOST, lambda: not connected(port) and knows(hatchet))]
    troubles += of_ours(controls, engines)
    Thread(target=end_in_trouble, args=(troubles, ended), name="trouble", daemon=True).start()
    worker.start()
    if ended.is_set():
        sys.exit(1)  # nobody asked it to end: also one who restarts only what failed starts it again


def wait_for(engines: Mapping[str, Engine]) -> None:
    """Until each is loaded. Ends the program when one is gone: started again, it may find what it lacked, and whoever
    looks sees a worker that ends and not one that is silent."""
    while missing := [name for name, engine in engines.items() if not engine.loaded()]:
        for name in missing:
            if kept.given_up(engines[name].gone_since()):
                log.error("this worker ends, to be started again", extra={"why": f"{name} does not load"})
                sys.exit(1)
        time.sleep(0.2)


def of_ours(controls: list[Control], engines: Mapping[str, Engine]) -> "list[Trouble]":
    """The troubles that have nothing to do with Hatchet."""
    unknown = Trouble(
        "the control plane does not know it any more", LOST, lambda: any(not_known(control) for control in controls)
    )
    gone = [Trouble(f"{name} does not load any more", kept.GONE, is_gone(engine)) for name, engine in engines.items()]
    return [unknown, *gone]


def is_gone(engine: Engine) -> Callable[[], bool]:
    return lambda: engine.gone_since() is not None


def not_known(control: Control) -> bool:
    """Is our token still not taken? It is asked again here: an idle worker says nothing by itself, and would never hear
    that its new key is known."""
    if not control.unknown:
        return False
    try:
        control.introduce()
    except Unknown:
        return True
    except Away:  # nobody says so
        return False
    return False


def introduce(control: Control) -> None:
    """Waits until the control plane is there and knows this worker."""
    said = 0.0
    while True:
        try:
            return control.introduce()
        except Away as error:
            if time.monotonic() > said + 60:
                said = time.monotonic()
                log.warning("no work is taken yet: the control plane", extra={"cause": str(error)})
        time.sleep(LOOK)


def connected(port: int) -> bool:
    """Does Hatchet take this worker's heartbeats? Only the SDK's helper process knows. The worker's own `status` stays
    HEALTHY for as long as that process lives, connected or not."""
    try:
        answer = urllib3.request("GET", f"http://127.0.0.1:{port}/health", timeout=2, retries=False)
    except urllib3.exceptions.HTTPError:
        return False
    return answer.status == 200


def knows(hatchet: Hatchet) -> bool:
    """Is Hatchet's engine well? Then it says that a run does not exist, or that it does not take our token. While its
    own database is away it answers too, but with INTERNAL (tested), and an open port says nothing at all."""
    config = hatchet.config
    ask = GetRunDetailsRequest(external_id=str(uuid.uuid4()))
    with new_conn(config, False) as channel:
        try:
            AdminServiceStub(channel).GetRunDetails(ask, timeout=3, metadata=create_authorization_header(config.token))
        except grpc.RpcError as error:
            return error.code() in _WELL
    return True


_WELL = (grpc.StatusCode.NOT_FOUND, grpc.StatusCode.UNAUTHENTICATED, grpc.StatusCode.PERMISSION_DENIED)


@dataclass
class Trouble:
    """What a worker does not get out of by itself, when it lasts."""

    what: str
    lasts: float
    is_so: Callable[[], bool]
    since: float | None = None


def end_in_trouble(troubles: list[Trouble], ended: Event) -> None:
    """Ends the program, as SIGTERM does, when one of the troubles lasts. Whoever runs the program starts it again.

    Hatchet does not know this worker any more when its database was lost or restored, or the token changed: the SDK
    would try for ever with what it was given at its start. A new start registers anew. While Hatchet is away or ill
    nothing ends: the SDK finds back. A node whose engine is gone would take work and let it run out of time, and one
    that the control plane does not know any more would use up the tries of each job it is handed: started again, both
    wait before they take any."""
    while not ended.wait(LOOK):
        for trouble in troubles:
            if not trouble.is_so():
                trouble.since = None
                continue
            trouble.since = trouble.since or time.monotonic()
            if time.monotonic() > trouble.since + trouble.lasts:
                log.error("this worker ends, to be started again", extra={"why": trouble.what})
                ended.set()
                os.kill(os.getpid(), signal.SIGTERM)
                return


def _free_port() -> int:
    """Should somebody take it before Hatchet's SDK does, the worker says that it is not ready."""
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port: int = probe.getsockname()[1]
        return port
