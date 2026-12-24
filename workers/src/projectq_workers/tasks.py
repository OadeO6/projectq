"""What every Hatchet task of ours does around its work: go on with the trace that came with the run, be measured."""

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

    An error passes through. A task that failed or was cancelled leaves a line inside the trace: Hatchet's SDK writes
    one too, but only when the trace is over. "Cancelled" is also what Hatchet's time limits look like from here.
    """
    start, error = time.monotonic(), None
    with span(name, carried(ctx.additional_metadata), SpanKind.CONSUMER):
        try:
            yield
        except BaseException as raised:
            error = raised
            raise
        finally:
            outcome = "cancelled" if ctx.is_cancelled else "ok" if error is None else "error"
            TASKS.labels(name, outcome).observe(time.monotonic() - start)
            if outcome == "error":
                log.error("task failed", exc_info=True, extra={"task": name})
            elif outcome == "cancelled":
                log.info("task cancelled", exc_info=error is not None, extra={"task": name})
