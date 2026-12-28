"""An engine, or a renderer, that is a process of its own: started, asked, killed and started again, and for how long
one is waited for. Whatever engine it is."""

import fcntl
import itertools
import json
import logging
import queue
import subprocess
import sys
import termios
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
ENDING = 5.0
"""Seconds that one which has closed its output, or said its last word, has to end by itself, so that we know with what:
that decides whether a recording is blamed (engine1/link.py)."""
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
    """The process had read the question, and ended without an answer."""

    def __init__(self, status: int | None) -> None:
        """status: as subprocess gives it, so below 0 the signal that ended it. None: not known."""
        super().__init__(status)
        self.status = status


def given_up(gone_since: float | None) -> bool:
    """May what waits for an engine be given back? As long as one is to be expected it waits, and once it is gone, for
    longer than its worker needs to stop taking work (node.py): given back earlier, a run would be handed to the same
    worker again. It counts from when the engine went, so a run that comes late does not hold up the worker's end."""
    return gone_since is not None and time.monotonic() > gone_since + GONE + LONGER


class _Life:
    """One process, from its start to its end, and all that is known of it. The next one has a life of its own, so what
    was meant for one is never taken for the other. What is set here is never taken back."""

    def __init__(self, process: Process) -> None:
        self.process = process
        self.over = Event()
        """It is not to be asked any more: it was stopped, takes no question, has said its last word, or has ended."""
        self.put_out = False
        """We have killed it over a question. Then how it ended says nothing."""
        self.said: queue.Queue[Said | None] = queue.Queue()
        """None: it has ended, and nothing more comes."""
        self.left_unread = False
        """It ended with a question in its pipe. Known once it has ended, like `status`."""
        self.status: int | None = None
        """What it ended with by itself."""

    def end(self) -> None:
        self.put_out = self.process.poll() is None
        self.over.set()
        kill(self.process)


class Kept:
    """A process that stays, loaded, and answers one question at a time. One thread owns it for as long as the node
    lives: it starts it, reads it, and starts it again when it has ended or was killed.

    Each question has a number, and only what carries that number is its answer: an engine also prints other things, and
    the answer to one question must never be taken for that to the next. What it says with `fatal` is its last word."""

    def __init__(self, name: str, begin: Callable[[], Process], ready: Callable[[Said], bool], loading: float) -> None:
        """loading: seconds that it may take to load."""
        self.name, self._begin, self._is_ready, self._loading = name, begin, ready, loading
        self._life: _Life | None = None  # the last one that was loaded
        self._asking, self._numbers = Lock(), itertools.count(1)
        self._began: float | None = None  # when the one that loads was started
        self._failed = 0  # so many in a row ended before they were loaded
        self._failed_since: float | None = None  # when they were too many
        self._pause = 1.0  # before the next start, when the last one came to nothing
        Thread(target=self._keep, name=name, daemon=True).start()

    def loaded(self) -> bool:
        life = self._life
        return life is not None and not life.over.is_set()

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
                life = self._life
                if life is None or life.over.is_set():
                    stop.wait(_POLL)
                elif (answer := self._ask(life, question | {"id": next(self._numbers)}, stop)) is not None:
                    return answer
        finally:
            self._asking.release()

    def _ask(self, life: _Life, question: Said, stop: Event) -> Said | None:
        """None: it went without having had to do with this question, which is for the next one then."""
        line, given = json.dumps(question) + "\n", Event()
        asked, before = time.monotonic(), worked(life.process)
        # Not from this thread: a long question to an engine that does not read would hold up its stop for ever.
        giver = Thread(target=_give, args=(life.process, line, given), name=f"{self.name} is asked", daemon=True)
        giver.start()

        def note(what: str) -> None:
            """Without its processor time nobody can say of one that took long whether it was slow or hung."""
            more = {"engine": self.name, "took": round((time.monotonic() - asked) * 1000)}
            if before is not None and (now := worked(life.process)) is not None:
                more["worked"] = round((now - before) * 1000)
            log.info(what, extra=more)

        while True:
            if stop.is_set():
                note("an engine is stopped")
                life.end()
                raise Stopped
            try:
                said = life.said.get(timeout=_POLL)
            except queue.Empty:
                if giver.is_alive() or given.is_set() or life.process.poll() is not None:
                    continue
                note("an engine takes no question")  # its input is closed, and it does not end by itself
                life.end()
                return None
            if said is None:
                giver.join()
                if given.is_set() and not life.left_unread:
                    raise Died(life.status)
                return None
            if said.get("id") == question["id"]:
                note("an engine has said its last word" if said.get("fatal") else "an engine has answered")
                return said
            if said.get("fatal"):  # of another question, or of none
                return None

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
            if loaded:
                self._pause = 1.0
            else:  # not again and again at once
                time.sleep(self._pause)
                self._pause = min(2 * self._pause, 60)

    def _one_life(self) -> bool:
        """From its start to its end. Was it ever loaded?"""
        began = self._began = time.monotonic()
        life, loaded = _Life(self._begin()), False
        process = life.process
        last: deque[str] = deque(maxlen=5)
        last_word: list[str] = []
        beside = Thread(target=lambda: last.extend(process.stderr or ()), daemon=True)
        try:
            beside.start()
            assert process.stdout is not None
            for line in process.stdout:
                said = _answer(line)
                if said is None:
                    continue
                if said.get("fatal"):  # it may take seconds to end: nobody is to ask it meanwhile
                    life.over.set()
                    life.said.put(said)
                    last_word.append(str(said.get("error")))
                    break
                if loaded:
                    life.said.put(said)
                elif self._is_ready(said):
                    took = round((time.monotonic() - began) * 1000)
                    log.info("an engine is loaded", extra={"engine": self.name, "took": took})
                    loaded, self._failed, self._failed_since = True, 0, None
                    self._life = life
                    self._began = None  # it loads no more: when it is stopped, one that loads is to be expected
        finally:
            life.over.set()
            status = _status(process)
            life.status = None if life.put_out else status
            kill(process)  # whatever it had started, too
            life.left_unread = _unread(process) > 0
            if beside.ident is not None:
                beside.join(1)
            _close(process)
            life.said.put(None)
        why = [line.strip()[:300] for line in (*last, *last_word)]
        more = {"engine": self.name, "status": life.status, "loaded": loaded, "said": why}
        log.warning("an engine ended", extra=more)
        return loaded


def _give(process: Process, line: str, given: Event) -> None:
    assert process.stdin is not None
    try:
        process.stdin.write(line)
        process.stdin.flush()
    except (OSError, ValueError):  # it ended meanwhile, and its pipe is closed
        return
    given.set()


def _unread(process: Process) -> int:
    """Bytes that were given to it and that it has not read."""
    assert process.stdin is not None
    count = fcntl.ioctl(process.stdin.fileno(), termios.FIONREAD, bytes(4))
    return int.from_bytes(count, sys.byteorder)


def _answer(line: str) -> Said | None:
    try:
        said = json.loads(line)
    except ValueError:
        return None
    return said if isinstance(said, dict) else None


def _status(process: Process) -> int | None:
    """What it ended with by itself. None: it has closed its output, or said its last word, and is still there."""
    try:
        return process.wait(ENDING)
    except subprocess.TimeoutExpired:
        return None
