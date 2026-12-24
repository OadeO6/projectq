"""One JSON object per line, in the form of the backend's logs (backend/internal/logging).

What a line is about, its job, Work and attempt, is said once and then carried by every line written on the way:

    with about(work=order.work, attempt=order.attempt):
        log.info("stage began", extra={"stage": "read"})

A new thread starts without it: say it again there.
"""

import json
import logging
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import TextIO

from projectq_workers.fault import Fault


@dataclass(frozen=True)
class About:
    job: str | None = None
    work: str | None = None
    attempt: str | None = None


_NOTHING = About()
_about: ContextVar[About] = ContextVar("about", default=_NOTHING)


def current() -> About:
    return _about.get()


@contextmanager
def about(*, job: str | None = None, work: str | None = None, attempt: str | None = None) -> Iterator[None]:
    """Lines written inside carry these ids, and those already known."""
    known = _about.get()
    token = _about.set(replace(known, job=job or known.job, work=work or known.work, attempt=attempt or known.attempt))
    try:
        yield
    finally:
        _about.reset(token)


_LEVELS = {"WARNING": "WARN", "CRITICAL": "ERROR"}
_STANDARD = set(vars(logging.makeLogRecord({}))) | {"message", "asctime", "taskName"}


class JsonLine(logging.Formatter):
    def __init__(self, part: str) -> None:
        super().__init__()
        self.part = part

    def format(self, record: logging.LogRecord) -> str:
        line: dict[str, object] = {
            "time": moment(record.created),
            "level": _LEVELS.get(record.levelname, record.levelname),
            "msg": record.getMessage(),
            "part": self.part,
        }
        line |= {k: v for k, v in vars(record).items() if k not in _STANDARD and k not in line}
        line |= {k: v for k, v in vars(current()).items() if v is not None}
        if record.exc_info and record.exc_info[1]:
            error = record.exc_info[1]
            line["error"] = error.fields() if isinstance(error, Fault) else f"{type(error).__name__}: {error}"
            line["stack"] = self.formatException(record.exc_info)
        return json.dumps(line, ensure_ascii=False, default=str)


def moment(seconds: float) -> str:
    """A moment as it is written everywhere: UTC, to the millisecond."""
    return datetime.fromtimestamp(seconds, UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def setup(part: str, stream: TextIO = sys.stdout) -> None:
    """Everything this program logs, its libraries included, goes out in this form. part names the program: "light".

    Call it where the worker's file is imported, not under `if __name__ == "__main__"`: Hatchet's SDK starts a helper
    process that imports the file again and logs too.
    """
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonLine(part))
    logging.basicConfig(level=logging.INFO, handlers=[handler], force=True)
    for name in list(logging.root.manager.loggerDict):  # some libraries bring a handler of their own
        library = logging.getLogger(name)
        library.handlers.clear()
        library.propagate = True
