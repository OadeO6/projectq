"""The control plane, as a worker talks to it (docs/system-design.md, "Tasks and reports")."""

import json
import logging
import math
import time
from collections.abc import Callable
from pathlib import Path

import urllib3
from projectq_contracts.node import ORDER, Failure, Order, Progress, Receipt, Refusal, Standing, Start
from pydantic import BaseModel, ValidationError

from projectq_workers import traces
from projectq_workers.fault import Fault

log = logging.getLogger(__name__)

_CONNECT, _READ = 5, 30
ONE_QUESTION = _CONNECT + _READ + 5.0
"""Seconds: the longest that one question takes, and a little more."""
_AGAIN = {408, 429}  # and every 5xx: nobody has looked at the message
_NOT_KNOWN = {401, 403}
_ENOUGH = 5  # answers that break the contract
_KNOWN_WITHIN = 90
"""Seconds for a key that is being replaced. Longer than a worker needs to stop taking work when it is not known any
more (node.LOST): a run that is given back earlier is handed to the same worker again, and a job has three tries."""
_NOBODYS = "019b4a10-7c00-7a14-8000-000000000014"  # always the same, to be recognised in the backend's log
_RESULT_KEPT = 600
"""The same for a result, which is worth more. Not longer: Hatchet sees a worker that is well, so nobody else is given
the work until this one gives it up."""


Meanwhile = Callable[[float], None]
"""Called while nobody answers, before each pause, with its seconds. What it raises ends the waiting."""


class Away(Exception):
    """Nobody answered, or a 5xx, or something that is no answer of ours. The same message again may be taken."""


class Broken(Away):
    """An answer in JSON that breaks the contract. It is not half of one, and may be the same the next time."""


class Unknown(Away):
    """Our token is not taken. That is about us and not about the message: the token may just be being replaced, and it
    is read again each time."""


class Refused(Fault):
    """A message that is not taken. The same again would be refused again."""

    answer = ""
    """The control plane's own code for why."""


class Control:
    def __init__(self, address: str, token: Path, node: str, build: str) -> None:
        self._address, self._token, self._node, self._build = address.rstrip("/"), token, node, build
        self._http = urllib3.PoolManager(
            maxsize=16, retries=False, timeout=urllib3.Timeout(connect=_CONNECT, read=_READ)
        )
        self.unknown = False
        """Our token was not taken when we last heard from the control plane."""

    def introduce(self) -> None:
        """Does it know us, by our token and our name? Asked before any work is taken, with a start for a Dispatch that
        nobody made: whoever knows us says that there is none. Unknown when not, Away when nobody answers."""
        nobodys = Start(dispatch=_NOBODYS, key=_NOBODYS, node=self._node, build=self._build)
        try:
            self._ask("/node/v1/start", nobodys, ORDER.validate_json)
        except Refused as error:
            if error.answer != "unknown_dispatch":  # a wrong address says 404 as well
                raise Unknown(error.message) from None

    def start(self, dispatch: str, key: str, meanwhile: Meanwhile) -> Order:
        """The order for a Dispatch, or `unwanted`. The same key again: the same Attempt, with fresh addresses."""
        message = Start(dispatch=dispatch, key=key, node=self._node, build=self._build)
        # Nothing is lost yet: a node that is not known must not sit on work that another could do.
        return self._until_answered("/node/v1/start", message, ORDER.validate_json, _KNOWN_WITHIN, meanwhile)

    def progress(self, attempt: str, said: Progress) -> bool:
        """Is the Attempt still wanted? Asked once: Away when nobody answers."""
        return self._ask(f"/node/v1/attempts/{attempt}/progress", said, Standing.model_validate_json).wanted

    def result(self, attempt: str, found: BaseModel) -> Receipt:
        path = f"/node/v1/attempts/{attempt}/result"
        return self._until_answered(path, found, Receipt.model_validate_json, _RESULT_KEPT)

    def failure(self, attempt: str, why: Failure) -> Receipt:
        path = f"/node/v1/attempts/{attempt}/failure"
        return self._until_answered(path, why, Receipt.model_validate_json, _KNOWN_WITHIN)

    def _until_answered[T](
        self,
        path: str,
        message: BaseModel,
        read: Callable[[bytes], T],
        known_within: float,
        meanwhile: Meanwhile = time.sleep,
    ) -> T:
        """Keeps the message until somebody answers: that is how work survives a lost connection, and a new key.

        known_within: seconds after which it is given up when our token is not taken."""
        wait, said, broken, unknown_since = 0.5, 0.0, 0, math.inf
        while True:
            try:
                return self._ask(path, message, read)
            except Away as error:
                broken += isinstance(error, Broken)
                if broken == _ENOUGH:  # one of the two sides is wrong, and waiting does not mend it
                    raise Refused(path.rsplit("/", 1)[-1], "internal", True, str(error)) from None
                unknown_since = min(unknown_since, time.monotonic()) if isinstance(error, Unknown) else math.inf
                if time.monotonic() > unknown_since + known_within:
                    raise Refused(path.rsplit("/", 1)[-1], "internal", True, str(error)) from None
                if time.monotonic() > said + 60:
                    said = time.monotonic()
                    log.warning("the control plane does not answer", extra={"path": path, "cause": str(error)})
            meanwhile(wait)
            wait = min(2 * wait, 15)

    def _ask[T](self, path: str, message: BaseModel, read: Callable[[bytes], T]) -> T:
        try:
            token = self._token.read_text().strip()
        except OSError as error:  # it is being replaced, or somebody took it away: nothing is lost by waiting
            raise Away(f"no token: {type(error).__name__}") from None
        headers = {
            "authorization": f"Bearer {token}",
            "content-type": "application/json",
            **traces.headers(),
        }
        body = message.model_dump_json(by_alias=True, exclude_none=True)
        try:
            answer = self._http.request("POST", self._address + path, body=body, headers=headers)
        except urllib3.exceptions.HTTPError as error:
            raise Away(type(error).__name__) from None
        if answer.status >= 500 or answer.status in _AGAIN:
            raise Away(f"status {answer.status}")
        if answer.status in _NOT_KNOWN:
            why = _refused(path, answer.status, answer.data).message
            if not self.unknown:
                log.warning("the control plane does not take our token", extra={"path": path, "cause": why})
            self.unknown = True
            raise Unknown(why)
        self.unknown = False
        if answer.status != 200:
            raise _refused(path, answer.status, answer.data)
        try:
            return read(answer.data)
        except ValidationError as error:
            if _is_json(answer.data):
                where = [".".join(map(str, e["loc"])) for e in error.errors(include_input=False)]
                raise Broken(f"an answer that breaks the contract at {', '.join(where)[:200]}") from None
            raise Away("status 200, and no answer of ours") from None  # half of one, or from something in between


def _is_json(body: bytes) -> bool:
    try:
        json.loads(body)
    except ValueError:
        return False
    return True


def _refused(path: str, status: int, body: bytes) -> Refused:
    step = path.rsplit("/", 1)[-1]
    try:
        error = Refusal.model_validate_json(body).error
    except ValidationError:  # not from our control plane: something stands in between
        return Refused(step, "internal", False, f"refused with status {status}")
    refused = Refused(step, "internal", error.retryable, f"refused with status {status}: {error.code}: {error.message}")
    refused.answer = error.code
    return refused
