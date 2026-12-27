"""The CPU node: listens to recordings, one at a time for each engine it has loaded.

    python -m projectq_workers.cpu

Hatchet's SDK starts a helper process that imports this file again: an engine loaded at import would be loaded twice.
"""

import queue
import tempfile
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from datetime import timedelta
from pathlib import Path
from threading import Event
from typing import Any, Protocol

from hatchet_sdk import Context, Hatchet
from hatchet_sdk.runnables.workflow import BaseWorkflow
from projectq_contracts.node import RecognizeOrder, RecognizeResult
from projectq_contracts.recognition import Recognition
from projectq_contracts.tasks import Output, RecognizeInput

from projectq_workers import files, logs, node
from projectq_workers.about import about
from projectq_workers.attempt import Attempt, Given, carry_out
from projectq_workers.control import Control
from projectq_workers.engine1.link import Engine1, Listener
from projectq_workers.tasks import ONE_RUN, WAITING, task


class CpuSettings(node.NodeSettings):
    engines: int = 1
    """Each takes 3 to 4 GB, 6 at the peak of an hour's recording. Two fit on 4 vCPU and 16 GB (docs/engine.md)."""


class Listens(Protocol):
    """engine.md's `listen`, and `wait`: until it is loaded."""

    def wait(self, stop: Event) -> None: ...
    def listen(self, sound: Path, stop: Event) -> Recognition: ...


def limit(order: Given) -> float:
    """Seconds. A CPU needs about a third of a recording's length; a hard one can take several times what its length
    suggests, and an engine that was killed for the one before is loaded first (docs/engine.md)."""
    assert isinstance(order, RecognizeOrder)
    return 300 + 6 * order.duration / 1000


class Ears:
    """The engines, handed out one at a time. There are as many slots as engines."""

    def __init__(self, engines: Sequence[Listens]) -> None:
        self._free: queue.SimpleQueue[Listens] = queue.SimpleQueue()
        for engine in engines:
            self._free.put(engine)

    @contextmanager
    def _one(self, a: Attempt) -> Iterator[Listens]:
        while True:  # after a cancel Hatchet hands out the slot at once, and the engine follows
            a.check()
            try:
                engine = self._free.get(timeout=0.1)
                break
            except queue.Empty:
                continue
        try:
            yield engine
        finally:
            self._free.put(engine)

    def listen(self, a: Attempt) -> RecognizeResult:
        with self._one(a) as engine, tempfile.TemporaryDirectory() as folder:
            sound = Path(folder) / "sound.flac"
            a.stage("read")
            files.fetch(a.address(lambda order: order.read), sound, a.stop)
            a.check()
            engine.wait(a.stop)
            a.stage("acoustic")  # the first of the engine's stages. engine1-fork says the others only at its end
            return RecognizeResult(at=logs.now(), recognition=engine.listen(sound, a.stop))


def tasks(hatchet: Hatchet, ears: Ears, control: Control) -> list[BaseWorkflow[Any]]:
    @hatchet.task(
        name="recognize-cpu",
        input_validator=RecognizeInput,
        idempotency=ONE_RUN,
        schedule_timeout=WAITING,
        execution_timeout=timedelta(minutes=5),  # carry_out makes it as long as the recording needs
        retries=2,
    )
    def recognize(given: RecognizeInput, ctx: Context) -> Output:
        with task("recognize-cpu", ctx), about(work=given.work):
            return carry_out(ctx, control, given.dispatch, limit, ears.listen)

    return [recognize]


def main() -> None:
    settings = CpuSettings()
    engine = Engine1(settings.engine1_root, settings.engine1_python, settings.quran)
    hatchet = settings.hatchet()
    listeners = [Listener(engine, f"engine-{n + 1}") for n in range(settings.engines)]
    ready: dict[str, Callable[[], bool]] = {f"engine-{n + 1}": e.loaded for n, e in enumerate(listeners)}
    node.run(
        "cpu", settings, hatchet, tasks(hatchet, Ears(listeners), settings.control(engine.build)), len(listeners), ready
    )


logs.setup("cpu")
if __name__ == "__main__":
    main()
