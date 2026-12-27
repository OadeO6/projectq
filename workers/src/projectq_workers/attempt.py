"""One Attempt at a Dispatch, from the order to the receipt: docs/system-design.md, "Tasks and reports".

The work runs in the task's own thread. Beside it a second thread tells the control plane where it is, at least every
30 s, and hears whether anybody still wants it: whoever hears nothing for 2 minutes concludes that nobody works on it.
"""

import logging
import time
import uuid
from collections import deque
from collections.abc import Callable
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
_RENEW = 60.0  # an address that lives for less than this is not begun with

Given = PrepareOrder | RecognizeOrder | RenderOrder


class HatchetTask(Protocol):
    """What we need of Hatchet's context."""

    @property
    def is_cancelled(self) -> bool: ...
    def refresh_timeout(self, increment_by: timedelta) -> None: ...


class Stopped(Exception):
    """The work was ended before it was done. Attempt.why says for what reason."""


class Attempt:
    """What the work is given: its order, a way to say where it is, and `stop`, which is set when it must end."""

    def __init__(
        self, control: Control, dispatch: str, key: str, order: Given, task: HatchetTask, limit: float
    ) -> None:
        self.order = order
        self.stop = Event()
        self.why: Literal["unwanted", "cancelled", "timed_out"] | None = None
        self.now: str | None = None  # the stage
        self._control, self._dispatch, self._key, self._task = control, dispatch, key, task
        self._end = time.monotonic() + limit
        self._lock = Lock()
        self._n = 0
        self._to_say: deque[Progress] = deque()
        self._done = Event()
        self._teller = Thread(target=self._tell, name="progress", daemon=True)

    def stage(self, name: str, part: float | None = None) -> None:
        """A stage begins, or is so far. It is said from the other thread: the work does not wait for the network."""
        with self._lock:
            self._n += 1
            self.now = name
            self._to_say.append(Progress(n=self._n, at=now(), stage=name, part=part))

    def check(self) -> None:
        if self.stop.is_set():
            raise Stopped

    def address(self, pick: Callable[[Given], Address]) -> Callable[[bool], Address]:
        """The address of one of the order's files, with a new one when its time is nearly over (files.Fresh)."""

        def fresh(refused: bool) -> Address:
            at = pick(self.order)
            if refused or datetime.fromisoformat(at.expires).timestamp() < time.time() + _RENEW:
                order = self._control.start(self._dispatch, self._key, self.stop)
                if order.step == "none" or order.attempt != self.order.attempt:
                    self._end_with("unwanted")
                    raise Stopped
                self.order = order
            return pick(self.order)

        return fresh

    def __enter__(self) -> "Attempt":
        self._teller.start()
        return self

    def __exit__(self, *_: object) -> None:
        self._done.set()
        self._teller.join(5)  # a last stage may still be on its way; the result is more important

    def _end_with(self, why: Literal["unwanted", "cancelled", "timed_out"]) -> None:
        if self.why is None:
            self.why = why
            self.stop.set()

    def _tell(self) -> None:
        said, quiet = time.monotonic(), 0.0
        while True:
            last = self._done.is_set()
            if self._task.is_cancelled:
                self._end_with("cancelled")
            elif time.monotonic() > self._end:
                self._end_with("timed_out")
            # Work that was told to stop and hangs is not reported any more. The silence tells the control plane that
            # nothing will come of it: reports for as long as the thread lives would keep its job waiting for ever.
            silent = last or self.stop.is_set()
            with self._lock:
                if not self._to_say and not silent and self._n and time.monotonic() > said + HEARTBEAT:
                    self._n += 1
                    self._to_say.append(Progress(n=self._n, at=now(), stage=self.now or "read"))
                next_one = self._to_say[0] if self._to_say else None
            if next_one is not None and time.monotonic() >= quiet:
                try:
                    if not self._control.progress(self.order.attempt, next_one):
                        self._end_with("unwanted")
                except Away:
                    quiet = time.monotonic() + 2  # it is said again; a result waits for an answer in any case
                    if last:
                        return
                    continue
                except Refused as error:
                    log.error("progress is refused: the work ends", extra={"error": error.fields()})
                    self._end_with("unwanted")
                said = time.monotonic()
                with self._lock:
                    self._to_say.popleft()
                continue
            if last:
                return
            self._done.wait(_LOOK)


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
    except Refused as error:  # by the control plane, which does not know this Dispatch or does not take this result
        log.error("the control plane refused", exc_info=True)
        raise _ended(error.code, error.retryable) from None


def _carry_out(
    task: HatchetTask, control: Control, dispatch: str, limit: Callable[[Given], float], work: Work
) -> Output:
    key = str(uuid.uuid4())
    order: Order = control.start(dispatch, key)
    if order.step == "none":
        return Output(outcome="unwanted")
    seconds = limit(order)
    task.refresh_timeout(timedelta(seconds=seconds + 60))
    with about(attempt=order.attempt):
        a = Attempt(control, dispatch, key, order, task, seconds)
        try:
            with a:
                found = work(a)
        except BaseException as error:
            why = _failure(error, a)
            if why.code != "cancelled":
                log.warning("the attempt failed", exc_info=True, extra={"code": why.code, "retryable": why.retryable})
            control.failure(order.attempt, why)
            if a.why == "unwanted":
                return Output(attempt=order.attempt, outcome="unwanted")
            raise _ended(why.code, why.retryable or why.code == "cancelled") from None
        return Output(attempt=order.attempt, outcome=control.result(order.attempt, found).outcome)


def _ended(code: str, again: bool) -> Exception:
    """The error that ends a Hatchet task. again: Hatchet may begin another Attempt."""
    return RuntimeError(code) if again else NonRetryableError(code)


def _failure(error: BaseException, a: Attempt) -> Failure:
    at = now()
    # Whatever breaks once the work was told to stop breaks because of that. An engine that we killed has not crashed:
    # a sound that crashes a build is remembered, and refused.
    if a.why == "timed_out":
        return Failure(at=at, code="timed_out", retryable=True, stage=a.now)
    if a.why is not None:
        return Failure(at=at, code="cancelled", retryable=False, stage=a.now)
    if isinstance(error, Fault):
        detail = str(error)[:4000]
        return Failure(at=at, code=error.code, retryable=error.retryable, stage=a.now, detail=detail)
    # Not foreseen. Its text may hold anything, so only its kind is sent; the log has the rest.
    return Failure(at=at, code="internal", retryable=True, stage=a.now, detail=type(error).__name__)
