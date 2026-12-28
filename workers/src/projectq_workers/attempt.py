"""One Attempt at a Dispatch, from the order to the receipt: docs/system-design.md, "Tasks and reports".

The work runs in the task's own thread. Beside it a second thread tells the control plane where it is, at least every
30 s, and hears whether anybody still wants it: whoever hears nothing for 2 minutes concludes that nobody works on it.
"""

import logging
import time
import uuid
from collections import deque
from collections.abc import Callable
from contextvars import copy_context
from datetime import datetime, timedelta
from threading import Event, Lock, Thread
from typing import Literal, Protocol

from hatchet_sdk import NonRetryableError
from projectq_contracts.node import Address, Failure, Order, PrepareOrder, Progress, RecognizeOrder, RenderOrder
from projectq_contracts.tasks import Output
from pydantic import BaseModel

from projectq_workers.about import about
from projectq_workers.control import Away, Control, Refused
from projectq_workers.fault import Fault
from projectq_workers.logs import now

log = logging.getLogger(__name__)

HEARTBEAT = 20.0
"""Seconds. The control plane counts on 30."""
_LOOK = 0.1  # how soon a cancel is noticed
_PAUSE = 2.0  # before a report is said again
_RENEW = 60.0  # an address that lives for less than this is not begun with
_AFTER_US = 60.0  # Hatchet's limit comes so much later than ours
_ONE_QUESTION = 40.0  # the longest that one question to the control plane takes (control.py)

Given = PrepareOrder | RecognizeOrder | RenderOrder


class HatchetTask(Protocol):
    """What we need of Hatchet's context."""

    @property
    def is_cancelled(self) -> bool: ...
    def refresh_timeout(self, increment_by: timedelta) -> None: ...


class Stopped(Exception):
    """The work was ended before it was done. Attempt.why says for what reason."""


Why = Literal["unwanted", "cancelled", "timed_out", "refused"]


class Attempt:
    """What the work is given: its order, a way to say where it is, and `stop`, which is set when it must end.

    Three threads stand beside the work: one looks whether it must end, one reports, and one asks Hatchet for the time
    it needs. The last two may wait for the network, each without holding up the others.
    """

    def __init__(
        self, control: Control, dispatch: str, key: str, order: Given, task: HatchetTask, limit: float
    ) -> None:
        self.order = order
        self.stop = Event()
        self.why: Why | None = None
        self.refused: Refused | None = None
        self.now: str | None = None  # the stage
        self._control, self._dispatch, self._key, self._task = control, dispatch, key, task
        self._end = time.monotonic() + limit
        self._limit = limit
        self._lock = Lock()
        self._n = 0
        self._to_say: deque[Progress] = deque()
        self._done = Event()
        self._teller = self._thread(self._tell, "progress")
        self._others = [self._thread(self._watch, "watch"), self._thread(self._ask_for_time, "time")]

    @staticmethod
    def _thread(target: Callable[[], None], name: str) -> Thread:
        # With the ids of the log lines and the trace of the task, which a new thread does not get by itself.
        return Thread(target=copy_context().run, args=(target,), name=name, daemon=True)

    def stage(self, name: str, part: float | None = None) -> None:
        """A stage begins, or is so far. It is said from the other thread: the work does not wait for the network."""
        with self._lock:
            self._n += 1
            self.now = name
            self._to_say.append(Progress(n=self._n, at=now(), stage=name, part=part))

    def within(self, seconds: float) -> None:
        """From here on the work may take so long, and never longer than it was allowed at first."""
        self._end = min(self._end, time.monotonic() + seconds)

    def check(self) -> None:
        if self.stop.is_set():
            raise Stopped

    def address(self, pick: Callable[[Given], Address]) -> Callable[[bool], Address]:
        """The address of one of the order's files, with a new one when its time is nearly over (files.Fresh)."""

        def meanwhile(wait: float) -> None:
            self.stop.wait(wait)
            self.check()

        def fresh(refused: bool) -> Address:
            at = pick(self.order)
            if refused or datetime.fromisoformat(at.expires).timestamp() < time.time() + _RENEW:
                order = self._control.start(self._dispatch, self._key, meanwhile)
                if order.step == "none" or order.attempt != self.order.attempt:
                    self._end_with("unwanted")
                    raise Stopped
                self.order = order
            return pick(self.order)

        return fresh

    def __enter__(self) -> "Attempt":
        for thread in (self._teller, *self._others):
            thread.start()
        return self

    def __exit__(self, *_: object) -> None:
        self._done.set()
        self._teller.join(5)  # a last stage may still be on its way; the result is more important

    def _end_with(self, why: Why) -> None:
        with self._lock:
            if self.why is None:
                self.why = why
        self.stop.set()

    def _watch(self) -> None:
        while not self._done.wait(_LOOK):
            if self._task.is_cancelled:
                self._end_with("cancelled")
            elif time.monotonic() > self._end:
                self._end_with("timed_out")

    def _tell(self) -> None:
        """Says each stage, the oldest first, and the last one again when nothing new happens."""
        self._said = time.monotonic()
        while True:
            last = self._done.is_set()  # looked at first: what was said before the end still goes out
            try:
                wait = self._tell_one(last)
            except Exception:  # whatever it is, the reports go on: without them the work counts as abandoned
                log.exception("a report could not be made")
                wait = _PAUSE
            if last and wait is not None:
                return
            if wait is not None:
                self._done.wait(wait)

    def _tell_one(self, last: bool) -> float | None:
        """Returns how long to wait before the next look. None: there may be more to say at once."""
        # Work that was told to stop and hangs is not reported any more. The silence tells the control plane that
        # nothing will come of it: reports for as long as the thread lives would keep its job waiting for ever.
        silent = last or self.stop.is_set()
        with self._lock:
            if not self._to_say and not silent and self._n and time.monotonic() > self._said + HEARTBEAT:
                self._n += 1
                self._to_say.append(Progress(n=self._n, at=now(), stage=self.now or "read"))
            if not self._to_say:
                return _LOOK
            saying = self._to_say[0]
        try:
            if not self._control.progress(self.order.attempt, saying):
                self._end_with("unwanted")
        except Away:
            return _PAUSE  # it is said again; a result waits for an answer in any case
        except Refused as error:
            log.error("progress is refused: the work ends", extra={"error": error.fields()})
            self.refused = error
            self._end_with("refused")
        self._said = time.monotonic()
        with self._lock:
            self._to_say.popleft()
        return None

    def _ask_for_time(self) -> None:
        """Hatchet's own limit comes a little after ours, for a worker that hangs. While Hatchet does not answer, it is
        asked again and again: it would stop the run after its first few minutes."""
        while not _more_time(self._task, self._limit + _AFTER_US):
            if self._done.wait(5 * _PAUSE):
                return


Work = Callable[[Attempt], BaseModel]
"""Does what the order says and returns the result. Ends with Stopped soon after attempt.stop is set."""


def carry_out(
    task: HatchetTask, control: Control, dispatch: str, limit: Callable[[Given], float], work: Work
) -> Output:
    """The body of every task of ours. What it raises is shown by Hatchet to every node: a code and nothing else.

    limit: seconds the work may take. Hatchet's own limit comes a little later, for a worker that hangs.
    """
    try:
        return _carry_out(task, control, dispatch, limit, work)
    except _Ended as end:
        raise _shown(end.code, end.again) from None
    except Refused as error:  # by the control plane, which does not know this Dispatch or does not take this result
        log.error("the control plane refused", exc_info=True)
        raise _shown(error.code, error.retryable) from None
    except Exception:  # a fault of ours, outside the work
        log.exception("the task failed")
        raise _shown("internal", True) from None


def _carry_out(
    task: HatchetTask, control: Control, dispatch: str, limit: Callable[[Given], float], work: Work
) -> Output:
    key = str(uuid.uuid4())

    def meanwhile(wait: float) -> None:
        """Nobody gives the order: the run waits here, and Hatchet does not count it as a try that failed."""
        _more_time(task, wait + _ONE_QUESTION)
        end = time.monotonic() + wait
        while time.monotonic() < end:
            if task.is_cancelled:
                raise _Ended("cancelled", True)
            time.sleep(_LOOK)

    order: Order = control.start(dispatch, key, meanwhile)
    if order.step == "none":
        return Output(outcome="unwanted")
    with about(attempt=order.attempt):
        a: Attempt | None = None
        try:
            a = Attempt(control, dispatch, key, order, task, limit(order))
            with a:
                found = work(a)
        except BaseException as error:
            if a is not None and a.refused is not None and not isinstance(error, Fault):
                raise a.refused from None  # and what the work itself found out is told all the same
            why = _failure(error, a)
            if why.code != "cancelled":
                log.warning("the attempt failed", exc_info=True, extra={"code": why.code, "retryable": why.retryable})
            control.failure(order.attempt, why)
            if a is not None and a.why == "unwanted":
                return Output(attempt=order.attempt, outcome="unwanted")
            raise _Ended(why.code, why.retryable or why.code == "cancelled") from None
        return Output(attempt=order.attempt, outcome=control.result(order.attempt, found).outcome)


class _Ended(Exception):
    """The task ends with this code. again: Hatchet may begin another Attempt."""

    def __init__(self, code: str, again: bool) -> None:
        super().__init__(code, again)
        self.code, self.again = code, again


def _shown(code: str, again: bool) -> Exception:
    return RuntimeError(code) if again else NonRetryableError(code)


def _more_time(task: HatchetTask, seconds: float) -> bool:
    try:
        task.refresh_timeout(timedelta(seconds=seconds))
    except Exception as error:  # Hatchet is away: its library's errors are of many kinds
        log.warning("Hatchet did not give more time", extra={"cause": type(error).__name__})
        return False
    return True


def _failure(error: BaseException, a: Attempt | None) -> Failure:
    at, why, stage = now(), a.why if a else None, a.now if a else None
    # Whatever breaks once the work was told to stop breaks because of that. An engine that we killed has not crashed:
    # a sound that crashes a build is remembered, and refused.
    if why == "timed_out":
        return Failure(at=at, code="timed_out", retryable=True, stage=stage)
    if why is not None and why != "refused":
        return Failure(at=at, code="cancelled", retryable=False, stage=stage)
    if isinstance(error, Fault):
        detail = str(error)[:4000]
        return Failure(at=at, code=error.code, retryable=error.retryable, stage=stage, detail=detail)
    # Not foreseen. Its text may hold anything, so only its kind is sent; the log has the rest.
    return Failure(at=at, code="internal", retryable=True, stage=stage, detail=type(error).__name__)
