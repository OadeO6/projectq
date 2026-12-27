"""The control plane, as a worker talks to it (docs/system-design.md, "Tasks and reports")."""

import logging
import time
from collections.abc import Callable
from pathlib import Path

import urllib3
from projectq_contracts.node import ORDER, Failure, Order, Progress, Receipt, Refusal, Standing, Start
from pydantic import BaseModel, ValidationError

from projectq_workers import traces
from projectq_workers.fault import Fault

log = logging.getLogger(__name__)

_AGAIN = {408, 429}  # and every 5xx: nobody has looked at the message


Meanwhile = Callable[[float], None]
"""Called while nobody answers, before each pause, with its seconds. What it raises ends the waiting."""


class Away(Exception):
    """Nobody answered, or a 5xx, or something that is no answer of ours. The same message again may be taken."""


class Refused(Fault):
    """A message that is not taken. The same again would be refused again."""


class Control:
    def __init__(self, address: str, token: Path, node: str, build: str) -> None:
        self._address, self._token, self._node, self._build = address.rstrip("/"), token, node, build
        self._http = urllib3.PoolManager(maxsize=16, retries=False, timeout=urllib3.Timeout(connect=5, read=30))

    def start(self, dispatch: str, key: str, meanwhile: Meanwhile) -> Order:
        """The order for a Dispatch, or `unwanted`. The same key again: the same Attempt, with fresh addresses."""
        message = Start(dispatch=dispatch, key=key, node=self._node, build=self._build)
        return self._until_answered("/node/v1/start", message, ORDER.validate_json, meanwhile)

    def progress(self, attempt: str, said: Progress) -> bool:
        """Is the Attempt still wanted? Asked once: Away when nobody answers."""
        return self._ask(f"/node/v1/attempts/{attempt}/progress", said, Standing.model_validate_json).wanted

    def result(self, attempt: str, found: BaseModel) -> Receipt:
        return self._until_answered(f"/node/v1/attempts/{attempt}/result", found, Receipt.model_validate_json)

    def failure(self, attempt: str, why: Failure) -> Receipt:
        return self._until_answered(f"/node/v1/attempts/{attempt}/failure", why, Receipt.model_validate_json)

    def _until_answered[T](
        self, path: str, message: BaseModel, read: Callable[[bytes], T], meanwhile: Meanwhile = time.sleep
    ) -> T:
        """Keeps the message until somebody answers: that is how work survives a lost connection."""
        wait, said = 0.5, 0.0
        while True:
            try:
                return self._ask(path, message, read)
            except Away as error:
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
        if answer.status != 200:
            raise _refused(path, answer.status, answer.data)
        try:
            return read(answer.data)
        except ValidationError:  # something that stands in between, or half an answer
            raise Away("status 200, and no answer of ours") from None


def _refused(path: str, status: int, body: bytes) -> Refused:
    step = path.rsplit("/", 1)[-1]
    try:
        error = Refusal.model_validate_json(body).error
    except ValidationError:  # not from our control plane: something stands in between
        return Refused(step, "internal", False, f"refused with status {status}")
    return Refused(step, "internal", error.retryable, f"refused with status {status}: {error.code}: {error.message}")
