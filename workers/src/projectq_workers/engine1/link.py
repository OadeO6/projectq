"""Our side of engine1-fork: its processes, started, asked, killed and started again."""

import json
import logging
import os
import queue
import signal
import subprocess
import time
from collections.abc import Callable
from pathlib import Path
from threading import Event, Lock, Thread
from typing import Any

from projectq_contracts.recognition import Recognition

from projectq_workers.attempt import Stopped
from projectq_workers.engine1.recognition import recognition
from projectq_workers.fault import Fault

log = logging.getLogger(__name__)

_INSIDE = str(Path(__file__).with_name("inside.py"))
_POLL = 0.1  # how soon a stop is noticed
Said = dict[str, Any]


class Engine1:
    """Where engine1-fork is, and how it is started."""

    def __init__(self, root: Path, python: str, quran: Path) -> None:
        self.root, self.python, self.quran = root, python, quran
        self.build = (root / "COMMIT").read_text().strip()[:7]
        self._environment = {
            "PATH": os.environ["PATH"],
            "HOME": os.environ.get("HOME", "/tmp"),
            "QURAN_CONCURRENCY": "1",
            "QURAN_BACKEND": "local",
            "QURAN_DEVICE": "cpu",
        }  # nothing of ours: engine1-fork follows dozens of variables

    def begin(self, *arguments: str) -> "subprocess.Popen[str]":
        """A process of engine1's Python that is killed when the thread that started it ends, and so never outlives the
        node. That it is the thread, and not the program, is how Linux does it: whoever calls must stay."""
        return subprocess.Popen(
            ["setpriv", "--pdeathsig", "KILL", self.python, *arguments],
            cwd=self.root,
            env=self._environment,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            start_new_session=True,  # it starts others: they are killed with it
        )

    def prepare(self, file: Path, sound: Path, track: Path, longest: int, stop: Event) -> Said:
        """engine.md's `prepare`, in a process of its own for each file: it opens what a stranger sent."""
        process = self.begin(_INSIDE, str(self.root), "prepare", "-")
        asked = json.dumps({"file": str(file), "sound": str(sound), "track": str(track), "longest": longest})
        answer: list[str] = []
        reader = Thread(target=lambda: answer.append(process.communicate(asked + "\n")[0]), daemon=True)
        reader.start()
        while reader.is_alive():
            if stop.is_set():
                _kill(process)
                raise Stopped
            reader.join(_POLL)
        said: Said = json.loads(answer[0]) if answer and answer[0].strip() else {}
        if "no" in said:
            raise Fault("prepare", str(said["no"]), False)
        if "ok" not in said:
            raise Fault("prepare", "internal", True, f"the process ended with {process.returncode}")
        found: Said = said["ok"]
        return found


def _kill(process: "subprocess.Popen[str]") -> None:
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    process.wait()


def _close(process: "subprocess.Popen[str]") -> None:
    for pipe in (process.stdin, process.stdout):
        if pipe is not None:
            try:
                pipe.close()
            except OSError:  # a question that never got through
                pass


class Died(Exception):
    """The process ended in the middle of a question."""


class Kept:
    """A process that stays, loaded, and answers one question at a time. One thread owns it for as long as the node
    lives: it starts it, reads it, and starts it again when it has ended or was killed."""

    def __init__(self, name: str, begin: Callable[[], "subprocess.Popen[str]"], ready: Callable[[Said], bool]) -> None:
        self.name, self._begin, self._is_ready = name, begin, ready
        self._process: subprocess.Popen[str] | None = None
        self._said: queue.Queue[Said | None] = queue.Queue()  # None: it has ended
        self._ready, self._asking = Event(), Lock()
        Thread(target=self._keep, name=name, daemon=True).start()

    def loaded(self) -> bool:
        return self._ready.is_set()

    def wait(self, stop: Event) -> None:
        while not self._ready.wait(_POLL):
            if stop.is_set():
                raise Stopped

    def ask(self, question: Said, stop: Event) -> Said:
        """The next thing it says. A stop kills it, and it is loaded again at once, for whoever comes next."""
        with self._asking:
            self.wait(stop)
            process = self._process
            assert process is not None and process.stdin is not None
            while not self._said.empty():  # what an earlier question left behind
                self._said.get_nowait()
            try:
                process.stdin.write(json.dumps(question) + "\n")
                process.stdin.flush()
            except (OSError, ValueError):  # it ended just now, and its pipe is closed
                raise Died from None
            while True:
                if stop.is_set():
                    self._ready.clear()
                    _kill(process)
                    raise Stopped
                try:
                    said = self._said.get(timeout=_POLL)
                except queue.Empty:
                    continue
                if said is None:
                    raise Died
                return said

    def _keep(self) -> None:
        wait = 1.0
        while True:
            began = time.monotonic()
            process = self._process = self._begin()
            loaded = False
            assert process.stdout is not None
            for line in process.stdout:
                try:
                    said = json.loads(line)
                except ValueError:
                    continue
                if loaded:
                    self._said.put(said)
                elif self._is_ready(said):
                    took = round((time.monotonic() - began) * 1000)
                    log.info("an engine is loaded", extra={"engine": self.name, "took": took})
                    loaded, wait = True, 1.0
                    self._ready.set()
            self._ready.clear()
            _kill(process)  # whatever it had started, too
            _close(process)
            self._said.put(None)
            log.warning("an engine ended", extra={"engine": self.name, "status": process.returncode})
            if not loaded:  # it does not even start: not again and again at once
                time.sleep(wait)
                wait = min(2 * wait, 60)


class Renderer:
    """engine.md's `render`: a Recognition and a Source to the body of a caption file."""

    def __init__(self, engine: Engine1) -> None:
        begin = lambda: engine.begin(_INSIDE, str(engine.root), "render", str(engine.quran))  # noqa: E731
        self._process = Kept("render", begin, lambda said: "ready" in said)
        self.loaded = self._process.loaded

    def render(self, recognised: Recognition, source: str, stop: Event) -> Said:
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
        self._process = Kept(name, begin, lambda said: said.get("event") == "ready")
        self.loaded, self.wait = self._process.loaded, self._process.wait

    def listen(self, sound: Path, stop: Event) -> Recognition:
        out = sound.with_suffix(".json")
        question = {"id": 1, "src": str(sound), "out": str(out), "preview": None, "device": "cpu", "backend": "local"}
        try:
            said = self._process.ask(question, stop)
        except Died:
            raise Fault("recognize", "engine_crashed", True, "the engine's process ended") from None
        if said.get("event") != "done":
            code = said.get("code")
            if code == "audio_too_long":
                raise Fault("recognize", "too_long", False)
            crashed = bool(said.get("fatal"))
            raise Fault("recognize", "engine_crashed" if crashed else "engine_failed", True, str(said.get("error")))
        made_by = {"engine": "0", "build": self._engine.build, "models": "engine1-fork", "mode": "cpu"}
        heard = recognition(json.loads(out.read_text()), made_by)
        if any(note.code == "third_ear_skipped_low_memory" for note in heard.notes):
            log.error("this node has too little memory: a model was left out, and words may be wrong (docs/engine.md)")
        return heard
