"""An engine, or a renderer, that is a process of its own: started, asked, killed and started again, and for how long
one is waited for. Whatever engine it is."""

import itertools
import json
import logging
import queue
import subprocess
import time
from collections import deque
from collections.abc import Callable
from threading import Event, Lock, Thread
from typing import Any

from projectq_workers.attempt import Stopped
from projectq_workers.fault import Fault
from projectq_workers.processes import Process, kill, worked

log = logging.getLogger(__name__)

_POLL = 0.1  # how soon a stop is noticed
GONE = 300.0
"""Seconds after an engine has gone (Kept.gone_since): then the worker ends itself, to be started again."""
LONGER = 60.0
"""So much later what waits for the engine is given back (given_up)."""
FAILED = 3
"""Loads in a row that came to nothing, after which no engine is expected any more. One can fail for want of memory."""
Said = dict[str, Any]


def _close(process: Process) -> None:
    for pipe in (process.stdin, process.stdout, process.stderr):
        if pipe is not None:
            try:
                pipe.close()
            except OSError:  # a question that never got through
                pass


class Died(Exception):
    """The process ended in the middle of a question."""


def given_up(gone_since: float | None) -> bool:
    """May what waits for an engine be given back? As long as one is to be expected it waits, and once it is gone, for
    longer than its worker needs to stop taking work (node.py): given back earlier, a run would be handed to the same
    worker again. It counts from when the engine went, so a run that comes late does not hold up the worker's end."""
    return gone_since is not None and time.monotonic() > gone_since + GONE + LONGER


class Kept:
    """A process that stays, loaded, and answers one question at a time. One thread owns it for as long as the node
    lives: it starts it, reads it, and starts it again when it has ended or was killed.

    Each question has a number, and only what carries that number is its answer: an engine also prints other things, and
    the answer to one question must never be taken for that to the next. What it says with `fatal` is its last word."""

    def __init__(self, name: str, begin: Callable[[], Process], ready: Callable[[Said], bool], loading: float) -> None:
        """loading: seconds that it may take to load."""
        self.name, self._begin, self._is_ready, self._loading = name, begin, ready, loading
        # Each is written by one thread at a time, and names its process: whoever is held up speaks of no other one.
        self._loaded: Process | None = None  # by the thread that keeps it
        self._stopped: Process | None = None  # by the one that asks
        self._said: queue.Queue[Said | None] = queue.Queue()  # None: it has ended
        self._asking, self._numbers = Lock(), itertools.count(1)
        self._began: float | None = None  # when the one that loads was started
        self._failed = 0  # so many in a row ended before they were loaded
        self._failed_since: float | None = None  # when they were too many
        self._pause = 1.0  # before the next start, when the last one came to nothing
        Thread(target=self._keep, name=name, daemon=True).start()

    def loaded(self) -> bool:
        return self._there() is not None

    def _there(self) -> Process | None:
        """The one that can be asked."""
        process = self._loaded
        return None if process is self._stopped else process

    def gone_since(self) -> float | None:
        """Since when it is not loaded and one that loads is not to be expected; None: it is, or it may still come. On a
        server without processor time to spare an engine takes twenty times as long to load as on a quiet one
        (measured), and that is no reason to give it up."""
        began, failed = self._began, self._failed_since
        if self.loaded():
            return None
        hangs = began + self._loading if began is not None and time.monotonic() > began + self._loading else None
        return min((since for since in (hangs, failed) if since is not None), default=None)

    def ask(self, question: Said, stop: Event) -> Said:
        """What it answers. A stop kills it, and it is loaded again at once, for whoever comes next. One that comes
        before the question is asked costs nobody an engine."""

        def look() -> None:
            if stop.is_set():
                raise Stopped
            if given_up(self.gone_since()):
                raise Fault("load", "internal", True, f"{self.name} does not load")

        while not self._asking.acquire(timeout=_POLL):
            look()
        try:
            while True:
                look()
                process = self._there()
                if process is None:
                    stop.wait(_POLL)
                elif (answer := self._ask(process, question | {"id": next(self._numbers)}, stop)) is not None:
                    return answer
        finally:
            self._asking.release()

    def _ask(self, process: Process, question: Said, stop: Event) -> Said | None:
        """None: it ended before it had the whole question. That says nothing about the question, and the next one may
        be asked."""
        while not self._said.empty():  # what an earlier question left behind
            self._said.get_nowait()
        asked, before, given = time.monotonic(), worked(process), Event()
        # Not from this thread: a long question to an engine that does not read would hold up its stop for ever.
        giver = Thread(target=_give, args=(process, question, given), name=f"{self.name} is asked", daemon=True)
        giver.start()

        def note(what: str) -> None:
            """Without its processor time nobody can say of one that took long whether it was slow or hung."""
            more = {"engine": self.name, "took": round((time.monotonic() - asked) * 1000)}
            if before is not None and (now := worked(process)) is not None:
                more["worked"] = round((now - before) * 1000)
            log.info(what, extra=more)

        while True:
            if stop.is_set():
                note("an engine is stopped")
                self._stopped = process
                kill(process)
                raise Stopped
            try:
                said = self._said.get(timeout=_POLL)
            except queue.Empty:
                if giver.is_alive() or given.is_set():
                    continue
                return None
            if said is None:
                giver.join(_POLL)
                if given.is_set():
                    raise Died
                return None
            if said.get("id") == question["id"]:
                note("an engine has answered")
                return said

    def _keep(self) -> None:
        while True:
            try:
                loaded = self._one_life()
            except Exception:  # it could not even be started, for want of memory for example
                log.exception("an engine could not be kept", extra={"engine": self.name})
                loaded = False
            self._began, self._failed = None, 0 if loaded else self._failed + 1
            if self._failed == FAILED:
                self._failed_since = time.monotonic()
            self._said.put(None)
            if loaded:
                self._pause = 1.0
            else:  # not again and again at once
                time.sleep(self._pause)
                self._pause = min(2 * self._pause, 60)

    def _one_life(self) -> bool:
        """From its start to its end. Was it ever loaded?"""
        began = self._began = time.monotonic()
        loaded = False
        process = self._begin()
        last: deque[str] = deque(maxlen=5)
        beside = Thread(target=lambda: last.extend(process.stderr or ()), daemon=True)
        try:
            beside.start()
            assert process.stdout is not None
            for line in process.stdout:
                said = _answer(line)
                if said is None:
                    continue
                if loaded:
                    if last_one := said.get("fatal"):  # it may take seconds to end: nobody is to ask it meanwhile
                        self._loaded = None
                    self._said.put(said)
                    if last_one:
                        break
                elif self._is_ready(said):
                    took = round((time.monotonic() - began) * 1000)
                    log.info("an engine is loaded", extra={"engine": self.name, "took": took})
                    loaded, self._failed, self._failed_since = True, 0, None
                    self._began = None  # it loads no more: when it is stopped, one that loads is to be expected
                    self._loaded = process
        finally:
            self._loaded = None
            status = _status(process)
            kill(process)  # whatever it had started, too
            if beside.ident is not None:
                beside.join(1)
            _close(process)
        more = {"engine": self.name, "status": status, "loaded": loaded, "said": [line.strip()[:300] for line in last]}
        log.warning("an engine ended", extra=more)
        return loaded


def _give(process: Process, question: Said, given: Event) -> None:
    assert process.stdin is not None
    try:
        process.stdin.write(json.dumps(question) + "\n")
        process.stdin.flush()
    except (OSError, ValueError):  # it ended meanwhile, and its pipe is closed
        return
    given.set()


def _answer(line: str) -> Said | None:
    try:
        said = json.loads(line)
    except ValueError:
        return None
    return said if isinstance(said, dict) else None


def _status(process: Process) -> int | None:
    """What it ended with by itself. None: it has only closed its output."""
    try:
        return process.wait(1)
    except subprocess.TimeoutExpired:
        return None
