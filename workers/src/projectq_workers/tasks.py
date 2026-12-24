"""What every Hatchet task of ours does around its work: go on with the trace that came with the run, be measured."""

import time
from collections.abc import Iterator
from contextlib import contextmanager

from hatchet_sdk import Context
from opentelemetry import trace
from opentelemetry.trace import SpanKind, StatusCode

from projectq_workers.fault import Fault
from projectq_workers.metrics import TASKS
from projectq_workers.traces import carried


@contextmanager
def task(name: str, ctx: Context) -> Iterator[None]:
    """The whole body of a task goes inside. An error passes through."""
    start, outcome = time.monotonic(), "ok"
    with trace.get_tracer(__name__).start_as_current_span(
        name,
        context=carried(ctx.additional_metadata),
        kind=SpanKind.CONSUMER,
        record_exception=False,  # an error's text can hold a signed address, and spans leave the program
        set_status_on_exception=False,
    ) as span:
        try:
            yield
        except BaseException as error:
            outcome = "error"
            span.set_status(StatusCode.ERROR, error.code if isinstance(error, Fault) else type(error).__name__)
            raise
        finally:
            TASKS.labels(name, outcome).observe(time.monotonic() - start)
