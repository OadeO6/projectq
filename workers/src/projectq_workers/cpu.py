"""The CPU node: listens to recordings, one at a time for each engine it has loaded.

    python -m projectq_workers.cpu

Hatchet's SDK starts a helper process that imports this file again: an engine loaded at import would be loaded twice.
"""

import tempfile
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from datetime import timedelta
from pathlib import Path
from threading import Event, Lock
from typing import Any, Protocol

from hatchet_sdk import Context, Hatchet
from hatchet_sdk.runnables.workflow import BaseWorkflow
from projectq_contracts.node import RecognizeOrder, RecognizeResult
from projectq_contracts.recognition import Recognition
from projectq_contracts.tasks import Output, RecognizeInput

from projectq_workers import files, kept, logs, node
from projectq_workers.about import about
from projectq_workers.attempt import Attempt, Given, Stopped, carry_out
from projectq_workers.control import Control
from projectq_workers.engine1.link import LOADING, Engine1Settings, Listener
from projectq_workers.fault import Fault
from projectq_workers.tasks import ONE_RUN, WAITING, task


class CpuSettings(Engine1Settings):
    engines: int = 1
    """Each takes 3 to 4 GB, 6 at the peak of an hour's recording. Two fit on 4 vCPU and 16 GB (docs/engine.md)."""


class Listens(Protocol):
    """engine.md's `listen`, and how the engine is (kept.Kept)."""

    def loaded(self) -> bool: ...
    def gone_since(self) -> float | None: ...
    def listen(self, sound: Path, stop: Event) -> Recognition: ...


def listening(order: Given) -> float:
    """Seconds. A CPU needs about a third of a recording's length, and a hard one several times that (docs/engine.md).
    The half hour is for a server without processor time to spare: there 12 s of sound took 409 s, with the engine at
    work all the time (2026-12-28). One that hangs is noticed that late. But none has been seen to hang for certain, and
    a good recording that is stopped three times is a job that fails."""
    assert isinstance(order, RecognizeOrder)
    return 1800 + 6 * order.duration / 1000


def limit(order: Given) -> float:
    """With the longest wait for an engine: one that was killed for the recording before is loaded first."""
    return LOADING + kept.GONE + kept.LONGER + listening(order)


class Ears:
    """The engines, each given to one recording at a time. There are as many slots as engines."""

    def __init__(self, engines: Sequence[Listens]) -> None:
        self._free, self._lock = list(engines), Lock()

    @contextmanager
    def _one(self, a: Attempt) -> Iterator[Listens]:
        """One that is loaded: after a cancel an engine is away for a minute, and another may be idle."""
        while (engine := self._take()) is None:
            if a.stop.wait(0.1):
                raise Stopped
            if kept.given_up(self._gone_since()):
                raise Fault("recognize", "engine_failed", True, "no engine is loaded")
        try:
            yield engine
        finally:
            with self._lock:
                self._free.append(engine)

    def _gone_since(self) -> float | None:
        """Since when none is to be expected: since the last one went."""
        with self._lock:
            since = [engine.gone_since() for engine in self._free]
        gone = [one for one in since if one is not None]
        return max(gone, default=None) if len(gone) == len(since) else None

    def _take(self) -> Listens | None:
        with self._lock:
            engine = next((e for e in self._free if e.loaded()), None)
            if engine is not None:
                self._free.remove(engine)
            return engine

    def listen(self, a: Attempt) -> RecognizeResult:
        with tempfile.TemporaryDirectory() as folder:
            sound = Path(folder) / "sound.flac"
            a.stage("read")
            files.fetch(a.address(lambda order: order.read), sound, a.stop)
            a.check()
            with self._one(a) as engine:
                a.within(listening(a.order))  # one that hangs is noticed now, and not after the time for loading too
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
    engine = settings.engine1()
    listeners = [Listener(engine, f"engine-{n + 1}") for n in range(settings.engines)]
    ears, control = Ears(listeners), settings.control(engine.build)
    engines = {f"engine-{n + 1}": engine for n, engine in enumerate(listeners)}
    node.run("cpu", settings, lambda hatchet: tasks(hatchet, ears, control), len(listeners), engines, [control])


logs.setup("cpu")
if __name__ == "__main__":
    main()
