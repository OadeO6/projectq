"""What every Hatchet task of ours does around its work: go on with the trace that came with the run, be measured."""

import asyncio
import logging
import time
from collections.abc import Iterator
from contextlib import contextmanager

from hatchet_sdk import Context
from opentelemetry.trace import SpanKind

from projectq_workers.metrics import TASKS
from projectq_workers.traces import carried, span

log = logging.getLogger(__name__)


@contextmanager
def task(name: str, ctx: Context) -> Iterator[None]:
    """The whole body of a task goes inside. `name` is a constant: it is a label of the metrics.

    An error passes through, after a log line inside the trace: Hatchet's SDK logs it too, but only when the trace is
    over. A task that was cancelled counts as such, however it ended.
    """
    start, outcome = time.monotonic(), "ok"
    with span(name, carried(ctx.additional_metadata), SpanKind.CONSUMER):
        try:
            yield
        except BaseException as error:
            outcome = "error"
            if not ctx.is_cancelled and not isinstance(error, asyncio.CancelledError):
                log.exception("task failed", extra={"task": name})
            else:
                outcome = "cancelled"
            raise
        finally:
            if ctx.is_cancelled:
                outcome = "cancelled"
            TASKS.labels(name, outcome).observe(time.monotonic() - start)
