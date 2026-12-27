"""One JSON object per line, in the form of the backend's logs (backend/internal/logging).

    with about(work=order.work, attempt=order.attempt):
        log.info("stage began", extra={"stage": "read"})

`extra` holds the line's own fields. `time`, `level`, `msg`, `part`, `job`, `work`, `attempt`, `trace`, `span`, `error`
and `stack` are taken, and logging itself refuses the names of its own record, such as `name` and `module`.
"""

import json
import logging
import sys
from datetime import UTC, datetime
from typing import TextIO

from opentelemetry import trace

from projectq_workers.about import About, current
from projectq_workers.fault import Fault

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
        error = record.exc_info[1] if record.exc_info else None
        if isinstance(was := getattr(error, "about", None), About):
            line |= was.ids()
        line |= current().ids()
        span = trace.get_current_span().get_span_context()
        if span.is_valid:
            line |= {"trace": trace.format_trace_id(span.trace_id), "span": trace.format_span_id(span.span_id)}
        if error is not None and record.exc_info:
            line["error"] = error.fields() if isinstance(error, Fault) else f"{type(error).__name__}: {error}"
            line["stack"] = self.formatException(record.exc_info)
        try:
            return json.dumps(line, allow_nan=False, default=str)
        except (TypeError, ValueError):  # a field JSON cannot hold must not cost the line
            return json.dumps({k: v if isinstance(v, str | int) else str(v) for k, v in line.items()})


def moment(seconds: float) -> str:
    """A moment as it is written everywhere: UTC, to the millisecond."""
    return datetime.fromtimestamp(seconds, UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def now() -> str:
    return moment(datetime.now(UTC).timestamp())


class _Seldom(logging.Filter):
    """The tracing library says with every batch that its receiver is away. Once a minute is enough."""

    def __init__(self) -> None:
        super().__init__()
        self.next = 0.0

    def filter(self, record: logging.LogRecord) -> bool:
        if not record.name.startswith("opentelemetry."):
            return True
        if record.created < self.next:
            return False
        self.next = record.created + 60
        return True


def setup(part: str, stream: TextIO = sys.stdout) -> None:
    """Everything this program logs, its libraries included, goes out in this form. part names the program: "light".

    Call it where the worker's file is imported, not under `if __name__ == "__main__"`: Hatchet's SDK starts a helper
    process that imports the file again and logs too.
    """
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonLine(part))
    handler.addFilter(_Seldom())
    logging.basicConfig(level=logging.INFO, handlers=[handler], force=True)
    for name in list(logging.root.manager.loggerDict):  # some libraries bring a handler of their own
        library = logging.getLogger(name)
        library.handlers.clear()
        library.propagate = True
    # Its warnings about an answer's headers name the whole address, and a signed one is a secret.
    logging.getLogger("urllib3.connectionpool").setLevel(logging.ERROR)
