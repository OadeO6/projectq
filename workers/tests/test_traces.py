"""The backend does the same: backend/internal/tracing and backend/internal/httpapi."""

import http.server
import io
import json
import logging
import threading
import time
from collections.abc import Iterator
from types import SimpleNamespace
from typing import Any, cast

import pytest
from hatchet_sdk import Context
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import SpanKind, StatusCode
from projectq_workers import traces
from projectq_workers.about import about
from projectq_workers.fault import Fault
from projectq_workers.logs import JsonLine
from projectq_workers.tasks import task
from prometheus_client import REGISTRY

TRACE, PARENT = "0af7651916cd43dd8448eb211c80319c", "b7ad6b7169203331"


def run(**metadata: Any) -> Context:
    return cast(Context, SimpleNamespace(additional_metadata=metadata))


@pytest.fixture
def spans(monkeypatch: pytest.MonkeyPatch) -> InMemorySpanExporter:
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    monkeypatch.setattr(trace, "get_tracer", provider.get_tracer)
    return exporter


def count(name: str, outcome: str) -> float:
    return REGISTRY.get_sample_value("task_duration_seconds_count", {"task": name, "outcome": outcome}) or 0


def test_a_task_goes_on_with_the_trace_of_its_run(spans: InMemorySpanExporter) -> None:
    out = io.StringIO()
    handler = logging.StreamHandler(out)
    handler.setFormatter(JsonLine("light"))
    log = logging.getLogger("in_a_task")
    log.addHandler(handler)
    before = count("prepare", "ok")
    with task("prepare", run(traceparent=f"00-{TRACE}-{PARENT}-01", other=7)), about(job="j1"):
        log.warning("inside")
        sent = traces.headers()
    (span,) = spans.get_finished_spans()
    assert span.parent and span.context
    assert (span.name, span.kind, span.attributes) == ("prepare", SpanKind.CONSUMER, {"job": "j1"})
    assert trace.format_trace_id(span.context.trace_id) == TRACE
    assert trace.format_span_id(span.parent.span_id) == PARENT
    ours = trace.format_span_id(span.context.span_id)
    assert sent == {"traceparent": f"00-{TRACE}-{ours}-01"}
    line = json.loads(out.getvalue())
    assert (line["trace"], line["span"], line["job"]) == (TRACE, ours, "j1")
    assert count("prepare", "ok") == before + 1


@pytest.mark.parametrize("metadata", [{}, {"traceparent": "nonsense"}, {"traceparent": 7}])
def test_a_run_without_a_trace_begins_one(spans: InMemorySpanExporter, metadata: dict[str, Any]) -> None:
    with task("prepare", run(**metadata)):
        pass
    (span,) = spans.get_finished_spans()
    assert span.parent is None


@pytest.mark.parametrize(
    ("error", "says"),
    [
        (Fault("read", "storage_failed", retryable=True, message="https://r2/x?X-Amz-Signature=1"), "storage_failed"),
        (OSError("https://r2/x?X-Amz-Signature=1"), "OSError"),
    ],
)
def test_a_failed_task_says_which_error_and_not_its_text(
    spans: InMemorySpanExporter, error: Exception, says: str
) -> None:
    before = count("render", "error")
    with pytest.raises(type(error)), task("render", run()):
        raise error
    (span,) = spans.get_finished_spans()
    assert (span.status.status_code, span.status.description) == (StatusCode.ERROR, says)
    assert "Signature" not in span.to_json()
    assert count("render", "error") == before + 1


def test_without_a_receiver_only_the_ids_exist() -> None:
    provider = traces.provider("light", "b1", None)
    with provider.get_tracer("test").start_as_current_span("x") as span:
        assert not span.is_recording()
        assert span.get_span_context().is_valid
        flags = int(traces.headers()["traceparent"][-2:], 16)
        assert flags & 1 == 0  # not sampled: nobody after us records it either


@pytest.fixture
def receiver() -> Iterator[tuple[str, list[bytes]]]:
    got: list[bytes] = []

    class Receive(http.server.BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            got.append(self.path.encode() + b" " + self.rfile.read(int(self.headers["Content-Length"])))
            self.send_response(200)
            self.end_headers()

        def log_message(self, *_: object) -> None: ...

    server = http.server.HTTPServer(("127.0.0.1", 0), Receive)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}/v1/traces", got
    server.shutdown()
    server.server_close()


def test_spans_arrive_at_the_receiver(receiver: tuple[str, list[bytes]]) -> None:
    endpoint, got = receiver
    provider = traces.provider("light", "b1", endpoint)
    with provider.get_tracer("test").start_as_current_span("a part of the work"):
        pass
    provider.shutdown()  # as when the program ends
    (body,) = got
    assert body.startswith(b"/v1/traces ")
    assert b"projectq-light" in body and b"a part of the work" in body


def test_a_receiver_that_is_away_does_not_hold_the_program() -> None:
    provider = traces.provider("light", "b1", "http://127.0.0.1:1/v1/traces")
    with provider.get_tracer("test").start_as_current_span("x"):
        pass
    start = time.monotonic()
    provider.shutdown()
    assert time.monotonic() - start < 6
