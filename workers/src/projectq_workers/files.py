"""Files behind signed addresses. A worker holds no storage key: each order names the few files it may touch.

An address is a secret while it lasts, and the texts of the library's errors contain it: no error of the library leaves
this file, not even as the cause of ours.
"""

import logging
import math
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from threading import Event
from typing import BinaryIO

import urllib3
from projectq_contracts.node import Address

from projectq_workers.attempt import Stopped
from projectq_workers.fault import Fault

log = logging.getLogger(__name__)

_http = urllib3.PoolManager(maxsize=16, retries=False, timeout=urllib3.Timeout(connect=10, read=60))
_PATIENCE = 600.0
"""Seconds in which storage is tried again, from the first failure on: a large file may take longer than this before its
line breaks. While storage is away no other work could be done either, and what is finished would have to be made once
more. Then the Attempt fails, and Hatchet begins another."""
_CHUNK = 1 << 20
_PART = 1 << 16  # small, so that a stop is noticed on a slow line

Fresh = Callable[[bool], Address]
"""Gives the address of a file. True: the last one was refused, a new one is needed."""


def fetch(address: Fresh, to: Path, stop: Event) -> None:
    def once(at: Address) -> int:
        with (
            _http.request("GET", at.url, headers=at.headers or {}, preload_content=False) as answer,
            to.open("wb") as out,
        ):
            if answer.status == 200:
                while chunk := answer.read1(_CHUNK):  # what is there, so that a stop is noticed on a slow line too
                    out.write(chunk)
                    if stop.is_set():
                        break
            return int(answer.status)

    _keep_trying("read", once, address, stop)


def store(address: Fresh, file: Path, stop: Event, kind: str | None = None) -> None:
    """`kind`: the Content-Type, where the order leaves it to us (a video's own sound)."""

    def once(at: Address) -> int:
        headers = dict(at.headers or {}) | ({"content-type": kind} if kind else {})
        headers["content-length"] = str(file.stat().st_size)
        with file.open("rb") as data:
            return int(_http.request("PUT", at.url, body=_parts(data, stop), headers=headers).status)

    _keep_trying("write", once, address, stop)


def _parts(data: BinaryIO, stop: Event) -> Iterator[bytes]:
    while part := data.read(_PART):
        if stop.is_set():
            raise Stopped
        yield part


def _keep_trying(step: str, once: Callable[[Address], int], address: Fresh, stop: Event) -> None:
    refused, wait, since = False, 1.0, math.inf
    while not stop.is_set():  # when it is, whoever called looks at the reason
        try:
            status = once(address(refused))
        except urllib3.exceptions.HTTPError as error:
            refused, why = False, type(error).__name__
        else:
            if status in (200, 201):
                return
            if status == 412:  # the address asks for the content that was told of, and another is there now
                raise Fault(step, "upload_replaced", False, "the upload was replaced after it was told of")
            # 403: its time is over, or the signature is wrong. Once more with a new one, and then it is the signature.
            if refused or (status < 500 and status not in (403, 408, 429)):
                raise Fault(step, "storage_failed", True, f"storage answers {status}")
            refused, why = status == 403, f"status {status}"
        since = min(since, time.monotonic())
        if time.monotonic() > since + _PATIENCE:
            raise Fault(step, "storage_failed", True, f"storage: {why}")
        log.warning("storage did not take it, trying again", extra={"step": step, "cause": why})
        stop.wait(wait)
        wait = min(2 * wait, 15)
