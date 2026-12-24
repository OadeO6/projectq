"""OpenTelemetry for a worker, set up once (docs/operations.md, "Traces and metrics"). The backend has the same:
backend/internal/tracing.

We do not use the HatchetInstrumentor of Hatchet's SDK. Unless told otherwise it sends every span to Hatchet, where any
node's token can read it, and it works by replacing functions inside the SDK. All we need of it is `carried`.
"""

from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from typing import Any

from opentelemetry import trace
from opentelemetry.context import Context
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.sdk.trace.sampling import ALWAYS_OFF, ALWAYS_ON, ParentBased
from opentelemetry.trace import SpanKind, StatusCode
from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator

from projectq_workers.fault import Fault

_FORMAT = TraceContextTextMapPropagator()


class _Sender(BatchSpanProcessor):
    """Sends spans from a thread of its own. When the worker ends, what is waiting gets 2 seconds in all: with a
    receiver that hangs, the library's own limit is 30, and a worker is killed after 10."""

    def shutdown(self) -> None:
        self._batch_processor.shutdown(timeout_millis=2000)


def provider(part: str, node: str, build: str, endpoint: str | None) -> TracerProvider:
    """Without an endpoint nothing is recorded or sent. The ids still exist and travel on, for the log lines."""
    who = Resource({"service.name": f"projectq-{part}", "service.instance.id": node, "service.version": build})
    if not endpoint:
        return TracerProvider(resource=who, sampler=ALWAYS_OFF)
    made = TracerProvider(resource=who, sampler=ParentBased(ALWAYS_ON))
    made.add_span_processor(_Sender(OTLPSpanExporter(endpoint, timeout=5), schedule_delay_millis=1000))
    return made


def setup(part: str, node: str, build: str, endpoint: str | None) -> None:
    """Once, when the program starts. What is waiting is sent when it ends."""
    trace.set_tracer_provider(provider(part, node, build, endpoint))


@contextmanager
def span(name: str, context: Context | None = None, kind: SpanKind = SpanKind.INTERNAL) -> Iterator[None]:
    """Every span of ours is made here, because spans leave the program. On an error the library would write its text
    into the span, and the text of an HTTP error holds the address, signature included. We write only which error."""
    with trace.get_tracer(__name__).start_as_current_span(
        name, context=context, kind=kind, record_exception=False, set_status_on_exception=False
    ) as made:
        try:
            yield
        except BaseException as error:
            made.set_status(StatusCode.ERROR, error.code if isinstance(error, Fault) else type(error).__name__)
            raise


def carried(metadata: Mapping[str, Any] | None) -> Context:
    """The trace that came with a run: Hatchet's Go SDK puts it into the run's metadata when the backend starts it.

    Only that one field is read. Any node's token can start a run with any metadata, and the standard's other field,
    `tracestate`, is free text that would travel on into our spans and requests.
    """
    given = (metadata or {}).get("traceparent")
    return _FORMAT.extract({"traceparent": given} if isinstance(given, str) else {}, context=Context())


def headers() -> dict[str, str]:
    """For a request to the backend: it goes on with the trace we are in."""
    out: dict[str, str] = {}
    _FORMAT.inject(out)
    return out
