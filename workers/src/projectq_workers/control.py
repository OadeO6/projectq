"""The control plane, as a worker talks to it (docs/system-design.md, "Tasks and reports")."""

import logging
import time
from pathlib import Path
from threading import Event

import urllib3
from projectq_contracts.node import ORDER, Failure, Order, Progress, Receipt, Refusal, Standing, Start
from pydantic import BaseModel, ValidationError

from projectq_workers import traces
from projectq_workers.fault import Fault

log = logging.getLogger(__name__)

_AGAIN = {408, 429}  # and every 5xx: nobody has looked at the message


class Away(Exception):
    """Nobody answered, or a 5xx. The same message again may be taken."""


class Refused(Fault):
    """A message that is not taken. The same again would be refused again."""


class Control:
    def __init__(self, address: str, token: Path, node: str, build: str) -> None:
        self._address, self._token, self._node, self._build = address.rstrip("/"), token, node, build
        self._http = urllib3.PoolManager(maxsize=16, retries=False, timeout=urllib3.Timeout(connect=5, read=30))

    def start(self, dispatch: str, key: str, stop: Event | None = None) -> Order:
        """The order for a Dispatch, or `unwanted`. The same key again: the same Attempt, with fresh addresses."""
        message = Start(dispatch=dispatch, key=key, node=self._node, build=self._build)
        return ORDER.validate_json(self._until_answered("/node/v1/start", message, stop))

    def progress(self, attempt: str, said: Progress) -> bool:
        """Is the Attempt still wanted? Asked once: Away when nobody answers."""
        return Standing.model_validate_json(self._ask(f"/node/v1/attempts/{attempt}/progress", said)).wanted

    def result(self, attempt: str, found: BaseModel) -> Receipt:
        return Receipt.model_validate_json(self._until_answered(f"/node/v1/attempts/{attempt}/result", found))

    def failure(self, attempt: str, why: Failure) -> Receipt:
        return Receipt.model_validate_json(self._until_answered(f"/node/v1/attempts/{attempt}/failure", why))

    def _until_answered(self, path: str, message: BaseModel, stop: Event | None = None) -> bytes:
        """Keeps the message until somebody answers: that is how work survives a lost connection. `stop` ends it."""
        wait, said = 0.5, 0.0
        while True:
            try:
                return self._ask(path, message)
            except Away as error:
                if stop is not None and stop.is_set():
                    raise
                if time.monotonic() > said + 60:
                    said = time.monotonic()
                    log.warning("the control plane does not answer", extra={"path": path, "cause": str(error)})
            if stop is not None:
                stop.wait(wait)
            else:
                time.sleep(wait)
            wait = min(2 * wait, 15)

    def _ask(self, path: str, message: BaseModel) -> bytes:
        headers = {
            "authorization": f"Bearer {self._token.read_text().strip()}",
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
        return answer.data


def _refused(path: str, status: int, body: bytes) -> Refused:
    step = path.rsplit("/", 1)[-1]
    try:
        error = Refusal.model_validate_json(body).error
    except ValidationError:  # not from our control plane: something stands in between
        return Refused(step, "internal", False, f"refused with status {status}")
    return Refused(step, "internal", error.retryable, f"refused with status {status}: {error.code}: {error.message}")
