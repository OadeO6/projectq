"""OpenTelemetry for a worker, set up once (docs/operations.md, "Traces and metrics"). The backend has the same:
backend/internal/tracing.

We do not use the HatchetInstrumentor of Hatchet's SDK. Unless told otherwise it sends every span to Hatchet, where any
node's token can read it, and it works by replacing functions inside the SDK. All we need of it is `carried`.
"""

from collections.abc import Mapping
from typing import Any

from opentelemetry import trace
from opentelemetry.context import Context
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.sdk.trace.sampling import ALWAYS_OFF, ALWAYS_ON, ParentBased
from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator

_FORMAT = TraceContextTextMapPropagator()


def provider(part: str, build: str, endpoint: str | None) -> TracerProvider:
    """Without an endpoint nothing is recorded or sent. The ids still exist and travel on, for the log lines."""
    who = Resource({"service.name": f"projectq-{part}", "service.version": build})
    if not endpoint:
        return TracerProvider(resource=who, sampler=ALWAYS_OFF)
    made = TracerProvider(resource=who, sampler=ParentBased(ALWAYS_ON))
    made.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint, timeout=5), schedule_delay_millis=1000))
    return made


def setup(part: str, build: str, endpoint: str | None) -> None:
    """Once, when the program starts. What is waiting is sent when it ends."""
    trace.set_tracer_provider(provider(part, build, endpoint))


def carried(metadata: Mapping[str, Any]) -> Context:
    """The trace that came with a run: Hatchet's Go SDK puts it into the run's metadata when the backend starts it."""
    return _FORMAT.extract({k: v for k, v in metadata.items() if isinstance(v, str)}, context=Context())


def headers() -> dict[str, str]:
    """For a request to the backend: it goes on with the trace we are in."""
    out: dict[str, str] = {}
    _FORMAT.inject(out)
    return out
