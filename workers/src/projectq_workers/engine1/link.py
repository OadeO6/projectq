"""Our side of engine1-fork: how its processes are started and what is asked of them. How they are kept is kept.py."""

import json
import logging
import os
import signal
import time
from pathlib import Path
from threading import Event

from projectq_contracts.recognition import Recognition

from projectq_workers.attempt import Stopped
from projectq_workers.engine1.recognition import TEXT, recognition
from projectq_workers.fault import Fault
from projectq_workers.kept import Died, Kept, Said
from projectq_workers.node import NodeSettings
from projectq_workers.processes import Process, begin

log = logging.getLogger(__name__)

_INSIDE = str(Path(__file__).with_name("inside.py"))
LOADING = 3600.0
"""Seconds after which an engine that still loads counts as gone. Nothing is stopped then, and if it loads after all,
that is forgotten: its worker ends kept.GONE later, and the next one would begin from nothing. It takes 70 s on a quiet
server, and took 1391 on a starved one (2026-12-28)."""
ROOM, AGAIN = 600.0, 30.0
"""Seconds in which a recording for which too little memory is free is asked again, and how often. engine1-fork says so
before it listens: given back at once, its three tries would be over in a moment, and so would those of all that waits
behind it. It is part of the time for listening (cpu.listening)."""
RENDERER_LOADING = 200.0
"""The same for the renderer: 4 on a quiet server, 158 the slowest seen, at a load of 144. With kept.GONE and
kept.LONGER it stays within the time that rendering may take (light.py). So one that hangs costs each run that waits for
it one try, not three."""


class Engine1Settings(NodeSettings):
    """For the workers that have engine1-fork in them, until the engine package takes its place (M3)."""

    engine1_root: Path
    """engine1-fork at one commit, named in its file COMMIT."""
    engine1_python: str = "/usr/bin/python3"
    quran: Path = Path("data/quran/tanzil-uthmani-1.1.txt")

    def engine1(self) -> "Engine1":
        return Engine1(self.engine1_root, self.engine1_python, self.quran)


class Engine1:
    """Where engine1-fork is, and how it is started."""

    def __init__(self, root: Path, python: str, quran: Path) -> None:
        # Whole paths: its processes run in its folder, and ours are named from where the worker was started.
        self.root, self.python, self.quran = root.resolve(), python, quran.resolve()
        self.build = (root / "COMMIT").read_text().strip()[:7]
        self._environment = {
            "PATH": os.environ["PATH"],
            "HOME": os.environ.get("HOME", "/tmp"),
            "QURAN_CONCURRENCY": "1",
            "QURAN_BACKEND": "local",
            "QURAN_DEVICE": "cpu",
        }  # nothing of ours: engine1-fork follows dozens of variables

    def begin(self, *arguments: str) -> Process:
        return begin([self.python, *arguments], self._environment, self.root)


class Renderer:
    """engine.md's `render`: a Recognition and a Source to the body of a caption file."""

    def __init__(self, engine: Engine1) -> None:
        if not engine.quran.is_file():
            raise FileNotFoundError(f"the text of the Quran is not at {engine.quran}")
        begin = lambda: engine.begin(_INSIDE, str(engine.root), str(engine.quran))  # noqa: E731
        self._process = Kept("render", begin, lambda said: "ready" in said, RENDERER_LOADING)
        self.loaded, self.gone_since = self._process.loaded, self._process.gone_since

    def render(self, recognised: Recognition, source: str, stop: Event) -> Said:
        if recognised.text.model_dump() != TEXT:  # its word numbers are those of another text
            raise Fault("render", "render_failed", False, f"heard with another text: {recognised.text.edition}")
        question = {"recognition": recognised.model_dump(by_alias=True, exclude_none=True), "source": source}
        try:
            said = self._process.ask(question, stop)
        except Died:
            raise Fault("render", "render_failed", True, "the process ended") from None
        if "ok" not in said:  # it cannot read this one: another try changes nothing
            raise Fault("render", "render_failed", False, str(said.get("error")))
        body: Said = said["ok"]
        return body


class Listener:
    """engine.md's `listen`, one recording at a time. It is loaded in about 70 s, and killed to stop it."""

    def __init__(self, engine: Engine1, name: str = "listen") -> None:
        self._engine = engine
        begin = lambda: engine.begin(str(engine.root / "quran_worker.py"))  # noqa: E731
        self._process = Kept(name, begin, lambda said: said.get("event") == "ready", LOADING)
        self.loaded, self.gone_since = self._process.loaded, self._process.gone_since

    def listen(self, sound: Path, stop: Event) -> Recognition:
        out = sound.with_suffix(".json")
        question = {"src": str(sound), "out": str(out), "preview": None, "device": "cpu", "backend": "local"}
        said, since = self._ask(question, stop), time.monotonic()
        if _no_room(said):
            why = {"cause": str(said.get("error"))}
            log.error("this node has too little memory: a recording waits for some (docs/engine.md)", extra=why)
        while _no_room(said) and time.monotonic() < since + ROOM:
            if stop.wait(AGAIN):
                raise Stopped
            said = self._ask(question, stop)
        if said.get("event") != "done":
            crashed = bool(said.get("fatal"))
            raise Fault("recognize", "engine_crashed" if crashed else "engine_failed", True, str(said.get("error")))
        made_by = {"engine": "0", "build": self._engine.build, "models": "engine1-fork", "mode": "cpu"}
        heard = recognition(json.loads(out.read_text()), made_by)
        if any(note.code == "third_ear_skipped_low_memory" for note in heard.notes):
            log.error("this node has too little memory: a model was left out, and words may be wrong (docs/engine.md)")
        return heard

    def _ask(self, question: Said, stop: Event) -> Said:
        try:
            return self._process.ask(question, stop)
        except Died as died:
            # Killed, and not by us: that is the kernel, for want of memory, whoever uses it. When the engine alone has
            # 90 % of what the machine has, its own watchdog ends it and says so: that is a crash.
            code = "engine_failed" if died.status == -signal.SIGKILL else "engine_crashed"
            raise Fault("recognize", code, True, f"the engine's process ended with {died.status}") from None


def _no_room(said: Said) -> bool:
    """Its name for it is about the memory that is free at this moment, and is no verdict on the recording: one that is
    longer than we accept is refused by `prepare`."""
    return said.get("code") == "audio_too_long"
