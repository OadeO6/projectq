"""What the workers' programs share: their settings, and how one runs."""

from collections.abc import Callable
from pathlib import Path
from typing import Any

from hatchet_sdk import Hatchet
from hatchet_sdk.runnables.workflow import BaseWorkflow
from pydantic import Field

from projectq_workers import metrics, traces
from projectq_workers.control import Control
from projectq_workers.settings import Settings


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
    hatchet: Hatchet,
    work: list[BaseWorkflow[Any]],
    slots: int,
    ready: dict[str, Callable[[], bool]],
) -> None:
    """Until SIGTERM: then the worker takes nothing new, finishes what it has and delivers it, and ends."""
    traces.setup(part, settings.node_name, settings.build, settings.traces_endpoint)
    worker = hatchet.worker(settings.node_name, slots=slots, workflows=work)
    checks = ready | {"hatchet": lambda: worker.status == "HEALTHY"}
    metrics.serve(settings.listen_internal, settings.build, checks)
    worker.start()
