"""The backend does the same: backend/internal/tracing and backend/internal/httpapi."""

import asyncio
import contextlib
import http.server
import io
import json
import logging
import socket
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
from projectq_workers.logs import JsonLine, setup
from projectq_workers.tasks import task
from prometheus_client import REGISTRY

TRACE, PARENT = "0af7651916cd43dd8448eb211c80319c", "b7ad6b7169203331"
SAMPLED = f"00-{TRACE}-{PARENT}-01"


def run(metadata: dict[str, Any] | None = None, cancelled: bool = False) -> Context:
    return cast(Context, SimpleNamespace(additional_metadata=metadata, is_cancelled=cancelled))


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
    with task("prepare", run({"traceparent": f"00-{TRACE}-{PARENT}-01", "other": 7})), about(job="j1"):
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


@pytest.mark.parametrize("metadata", [None, {}, {"traceparent": "nonsense"}, {"traceparent": 7}])
def test_a_run_without_a_trace_begins_one(spans: InMemorySpanExporter, metadata: dict[str, Any] | None) -> None:
    with traces.span("whatever is open already"), task("prepare", run(metadata)):
        pass
    span, _ = spans.get_finished_spans()
    assert span.name == "prepare" and span.parent is None


def test_free_text_in_a_runs_metadata_does_not_travel_on(spans: InMemorySpanExporter) -> None:
    given = {"traceparent": f"00-{TRACE}-{PARENT}-01", "tracestate": "evil=https://r2/x?X-Amz-Signature:1"}
    with task("prepare", run(given)):
        assert set(traces.headers()) == {"traceparent"}
    (span,) = spans.get_finished_spans()
    assert "Signature" not in span.to_json()


@pytest.mark.parametrize(
    ("error", "says"),
    [
        (Fault("read", "storage_failed", retryable=True, message="https://r2/x?X-Amz-Signature=1"), "storage_failed"),
        (OSError("https://r2/x?X-Amz-Signature=1"), "OSError"),
    ],
)
def test_a_failed_task_says_which_error_and_not_its_text(
    spans: InMemorySpanExporter, caplog: pytest.LogCaptureFixture, error: Exception, says: str
) -> None:
    before = count("render", "error")
    caplog.handler.setFormatter(JsonLine("light"))
    with (
        pytest.raises(type(error)),
        task("render", run()),
        about(job="j1"),
        about(attempt="a1"),
        traces.span("a part of it"),
    ):
        raise error
    part, whole = spans.get_finished_spans()
    for span in (part, whole):
        assert (span.status.status_code, span.status.description) == (StatusCode.ERROR, says)
        assert "Signature" not in span.to_json()
    assert count("render", "error") == before + 1
    # The log line has the text, and leads to the trace.
    (line,) = [json.loads(text) for text in caplog.text.splitlines() if '"task failed"' in text]  # others also log
    assert whole.context and line["trace"] == trace.format_trace_id(whole.context.trace_id)
    assert (line["msg"], line["level"], line["task"]) == ("task failed", "ERROR", "render") and "stack" in line
    assert (line["job"], line["attempt"]) == ("j1", "a1")  # although nobody up there knows them any more


def test_an_error_that_looks_empty_is_still_an_error(caplog: pytest.LogCaptureFixture) -> None:
    class Empty(Exception):
        def __len__(self) -> int:
            return 0

    caplog.handler.setFormatter(JsonLine("light"))
    before = count("render", "error")
    with pytest.raises(Empty), task("render", run()):
        raise Empty
    assert count("render", "error") == before + 1
    assert "stack" in json.loads(caplog.text)


@pytest.mark.parametrize("error", [None, RuntimeError("stopped"), asyncio.CancelledError()])
def test_a_cancelled_task_counts_as_such_however_it_ends(
    spans: InMemorySpanExporter, caplog: pytest.LogCaptureFixture, error: BaseException | None
) -> None:
    before = count("render", "cancelled")
    caplog.set_level(logging.INFO)
    caplog.handler.setFormatter(JsonLine("light"))
    with contextlib.suppress(RuntimeError, asyncio.CancelledError), task("render", run(cancelled=True)):
        if error:
            raise error
    assert count("render", "cancelled") == before + 1
    line = json.loads(caplog.text)
    assert (line["msg"], line["level"], "trace" in line, "error" in line) == (
        "task cancelled",
        "INFO",
        True,
        bool(error),
    )


def test_the_time_a_task_takes_is_measured() -> None:
    def total() -> float:
        return REGISTRY.get_sample_value("task_duration_seconds_sum", {"task": "slow", "outcome": "ok"}) or 0

    before = total()
    with task("slow", run()):
        time.sleep(0.05)
    assert 0.05 <= total() - before < 5


def test_without_a_receiver_only_the_ids_exist() -> None:
    provider = traces.provider("light", "n1", "b1", None)
    tracer = provider.get_tracer("test")
    with tracer.start_as_current_span("x") as span:
        assert not span.is_recording()
        assert span.get_span_context().is_valid
        flags = int(traces.headers()["traceparent"][-2:], 16)
        assert flags & 1 == 0  # not sampled: nobody after us records it either
        unrecorded = traces.carried(traces.headers())
    recorded = traces.carried({"traceparent": SAMPLED})
    assert not tracer.start_span("y", context=recorded).is_recording()
    # With a receiver, a trace that is not recorded elsewhere is not recorded here: the backend decides.
    tracer = traces.provider("light", "n1", "b1", "http://127.0.0.1:1/v1/traces").get_tracer("test")
    assert not tracer.start_span("z", context=unrecorded).is_recording()
    assert tracer.start_span("z", context=recorded).is_recording()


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
    provider = traces.provider("light", "node-7", "1262c40", endpoint)
    with provider.get_tracer("test").start_as_current_span("a part of the work"):
        pass
    provider.shutdown()  # as when the program ends
    (body,) = got
    assert body.startswith(b"/v1/traces ")
    for want in (b"projectq-light", b"node-7", b"1262c40", b"a part of the work"):
        assert want in body


@pytest.fixture
def hanging() -> Iterator[str]:
    """Takes connections and never answers."""
    with socket.create_server(("127.0.0.1", 0), backlog=50) as s:
        yield f"http://127.0.0.1:{s.getsockname()[1]}/v1/traces"


@pytest.mark.parametrize("away", ["refusing", "hanging"])
def test_a_receiver_that_is_away_does_not_hold_the_program(away: str, hanging: str) -> None:
    endpoint = hanging if away == "hanging" else "http://127.0.0.1:1/v1/traces"
    provider = traces.provider("light", "n1", "b1", endpoint)
    tracer = provider.get_tracer("test")
    for _ in range(600):  # more than one batch
        tracer.start_span("x").end()
    time.sleep(0.2)  # one is on its way
    tracer.start_span("y").end()
    start = time.monotonic()
    provider.shutdown()
    assert time.monotonic() - start < 3


def test_a_receiver_that_is_away_does_not_fill_the_log() -> None:
    out = io.StringIO()
    root = logging.getLogger()
    before = root.handlers[:]
    try:
        setup("light", out)
        (handler,) = root.handlers
        for _ in range(5):
            logging.getLogger("opentelemetry.exporter.otlp").error("connection refused")
            logging.getLogger("projectq_workers").info("ours")
    finally:
        root.handlers[:] = before
    said = [json.loads(line)["msg"] for line in out.getvalue().splitlines()]
    assert (said.count("connection refused"), said.count("ours")) == (1, 5)
    record = logging.makeLogRecord({"name": "opentelemetry.exporter", "created": time.time() + 61})
    assert handler.filter(record)  # and a minute later it is said again
