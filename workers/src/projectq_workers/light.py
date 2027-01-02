"""The light worker: prepares uploads and renders caption files. No models; several at once.

    python -m projectq_workers.light

Hatchet's SDK starts a helper process that imports this file again: only the form of the log lines is set at import.
"""

import gzip
import hashlib
import json
import logging
import sys
import tempfile
import zlib
from collections.abc import Callable
from datetime import timedelta
from pathlib import Path
from threading import Event
from typing import Any, Protocol

from hatchet_sdk import Context, Hatchet
from hatchet_sdk.runnables.workflow import BaseWorkflow
from projectq_contracts.captions import Captions
from projectq_contracts.node import Address, PrepareOrder, PrepareResult, RenderOrder, RenderResult, Track
from projectq_contracts.recognition import Recognition
from projectq_contracts.tasks import Output, PrepareInput, RenderInput
from projectq_engine import EngineError, Sources, render
from pydantic import ValidationError

from projectq_workers import files, logs, node, preparing
from projectq_workers.about import about
from projectq_workers.attempt import Attempt, Given, carry_out
from projectq_workers.control import Control
from projectq_workers.fault import Fault
from projectq_workers.tasks import ONE_RUN, WAITING, task

log = logging.getLogger(__name__)

RENDERER = "2"
"""The version of what renders: in each caption file, and in its name (docs/storage.md). It goes up when the same
Recognition would give another file, be it for a change of the code or of the Sources' tables. 0 was engine1-fork."""
RENDERING = 600.0
"""Seconds. Rendering takes a moment. The rest is for storage that is away for a while."""


class LightSettings(node.NodeSettings):
    slots: int = 4
    sources: Path
    """The folder of translations and their tables (docs/deployment.md)."""


class Prepares(Protocol):
    """engine.md's `prepare`: writes the sound (FLAC) and a video's own track."""

    def __call__(self, file: Path, sound: Path, track: Path, longest: int, stop: Event) -> dict[str, Any]: ...


class Renders(Protocol):
    """engine.md's `render`, with the Source by its id."""

    def __call__(self, recognised: Recognition, source: str) -> Captions: ...


class Light:
    """What the two tasks do once they have their order."""

    def __init__(self, prepares: Prepares, renders: Renders, version: str) -> None:
        self._prepares, self._renders, self._version = prepares, renders, version

    def prepare(self, a: Attempt) -> PrepareResult:
        assert isinstance(a.order, PrepareOrder)
        with tempfile.TemporaryDirectory() as folder:
            file, sound, track = (Path(folder) / name for name in ("upload", "sound.flac", "track"))
            a.stage("read")
            files.fetch(a.address(_file("read")), file, a.stop)
            a.check()
            a.stage("decode")
            found = self._prepares(file, sound, track, a.order.longest, a.stop)
            a.check()
            a.stage("write")
            files.store(a.address(_file("write_sound")), sound, a.stop)
            kept = None
            if found["track"]:
                files.store(a.address(_file("write_track")), track, a.stop, kind=found["track"])
                kept = Track(type=found["track"], bytes=track.stat().st_size)
            a.check()
        told = {name: found[name] for name in ("sound_hash", "duration", "decoder", "warnings")}
        return PrepareResult(at=logs.now(), track=kept, **told)

    def render(self, a: Attempt) -> RenderResult:
        assert isinstance(a.order, RenderOrder)
        recognition, source = a.order.recognition, a.order.source
        with tempfile.TemporaryDirectory() as folder:
            file, out = Path(folder) / "recognition", Path(folder) / "captions.json"
            a.stage("read")
            files.fetch(a.address(_file("read")), file, a.stop)
            a.check()
            try:
                recognised = Recognition.model_validate_json(gzip.decompress(file.read_bytes()))
            except (OSError, EOFError, zlib.error, ValidationError) as error:
                raise Fault("render", "render_failed", False, f"not a Recognition: {type(error).__name__}") from error
            a.stage("render")
            try:
                captions = self._renders(recognised, source)
            except EngineError as error:
                raise Fault("render", error.code, error.retryable, error.message) from error
            text = {"format": "captions/1", "recognition": recognition, "renderer": self._version}
            text |= captions.model_dump(by_alias=True, exclude_none=True)
            body = json.dumps(text, ensure_ascii=False, separators=(",", ":")).encode()
            out.write_bytes(body)
            a.stage("write")
            files.store(a.address(_file("write")), out, a.stop)
            a.check()
        return RenderResult(
            at=logs.now(),
            bytes=len(body),
            sha256=hashlib.sha256(body).hexdigest(),
            recitation_percent=captions.recitation_percent,
            surahs=captions.surahs,
            review=captions.review,
        )


def tasks(hatchet: Hatchet, light: Light, preparer: Control, renderer: Control) -> list[BaseWorkflow[Any]]:
    """preparer, renderer: the control plane, told which build prepares and which renders."""

    # Hatchet's defaults cancel a run that waited 5 minutes and one that works for 60 seconds. Each task sets its own.
    @hatchet.task(
        name="prepare",
        input_validator=PrepareInput,
        idempotency=ONE_RUN,
        schedule_timeout=WAITING,
        execution_timeout=timedelta(minutes=5),  # carry_out makes it as long as the order needs
        retries=2,
    )
    def prepare(given: PrepareInput, ctx: Context) -> Output:
        with task("prepare", ctx), about(job=given.job):
            return carry_out(ctx, preparer, given.dispatch, lambda _: 60 * 60, light.prepare)

    @hatchet.task(
        name="render",
        input_validator=RenderInput,
        idempotency=ONE_RUN,
        schedule_timeout=WAITING,
        execution_timeout=timedelta(minutes=5),
        retries=2,
    )
    def render(given: RenderInput, ctx: Context) -> Output:
        with task("render", ctx):
            return carry_out(ctx, renderer, given.dispatch, lambda _: RENDERING, light.render)

    return [prepare, render]


def _file(name: str) -> Callable[[Given], Address]:
    """Which file of an order: the order itself may be renewed while it is under way."""

    def pick(order: Given) -> Address:
        address = getattr(order, name)
        assert isinstance(address, Address)
        return address

    return pick


def main() -> None:
    settings = LightSettings()
    try:
        sources = Sources(settings.sources)
    except Exception:  # damaged, not there, or not what it says: a new start does not help
        log.exception("the Sources cannot be read")
        sys.exit(1)
    log.info("the Sources are read", extra={"sources": sources.ids, "set": sources.name, "renderer": RENDERER})
    light = Light(preparing.prepare, lambda recognised, source: render(recognised, sources[source]), RENDERER)
    controls = [settings.control(settings.build), settings.control(RENDERER)]
    node.run("light", settings, lambda hatchet: tasks(hatchet, light, *controls), settings.slots, {}, controls)


logs.setup("light")
if __name__ == "__main__":
    main()
