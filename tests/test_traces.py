"""One trace through every part, as the dev receiver shows it: docs/operations.md, "Traces and metrics"."""

import json
import os
import subprocess
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from tests.local import PATIENCE, ROOT, dev_settings, eventually, log_lines


def get(address: str, **headers: str) -> tuple[int, str, dict[str, str]]:
    asked = urllib.request.Request(f"http://{address}", headers=headers)
    try:
        with urllib.request.urlopen(asked, timeout=10) as answer:
            return answer.status, answer.read().decode(), dict(answer.headers)
    except urllib.error.HTTPError as error:
        return error.code, error.read().decode(), dict(error.headers)


def spans(trace: str) -> list[dict[str, Any]]:
    """What the receiver holds of a trace: each span's part, name, id, parent and links."""
    port = dict(line.split("=", 1) for line in (ROOT / "dev/.env").read_text().splitlines() if "=" in line)
    status, body, _ = get(f"127.0.0.1:{port['TRACES_UI_PORT']}/api/traces/{trace}")
    if status != 200:
        return []
    (found,) = json.loads(body)["data"]
    return [
        {
            "part": found["processes"][s["processID"]]["serviceName"],
            "name": s["operationName"],
            "id": s["spanID"],
            "parent": next((r["spanID"] for r in s["references"] if r["refType"] == "CHILD_OF"), None),
            "links": [r["traceID"] for r in s["references"] if r["refType"] == "FOLLOWS_FROM"],
        }
        for s in found["spans"]
    ]


def lines(log: Path, trace: str) -> list[dict[str, Any]]:
    return [line for line in log_lines(log) if line.get("trace") == trace]


def test_a_request_is_one_trace_and_its_log_line_leads_there() -> None:
    stranger = "0af7651916cd43dd8448eb211c80319c"
    address = dev_settings()["LISTEN_PUBLIC"] + "/v1/nothing-here"
    status, _, headers = get(address, traceparent=f"00-{stranger}-b7ad6b7169203331-01")
    assert status == 404
    log = log_lines(ROOT / "dev/run/backend.log")
    (line,) = (x for x in log if x.get("request") == headers["X-Request-Id"])
    eventually("the trace arrives", lambda: bool(spans(line["trace"])))
    (span,) = spans(line["trace"])
    assert (span["part"], span["name"], span["id"]) == ("projectq-backend", "GET unmatched", line["span"])
    assert span["parent"] is None and span["links"] == [stranger]


def test_a_run_goes_on_with_the_trace_of_the_request_that_caused_it(worker: Path) -> None:
    """The request, the start of the run, the worker's task and the worker's report: four parts, one trace, no gap."""
    ended = subprocess.run(
        ["go", "run", "./internal/processing/internal/dispatch/startrun", "test-task", '{"report": true}'],
        cwd=ROOT / "backend",
        env={**os.environ, **dev_settings()},
        capture_output=True,
        text=True,
        timeout=90 * PATIENCE,  # it is compiled first
    )
    assert ended.returncode == 0, ended.stderr
    trace, _ = ended.stdout.split()
    eventually("the whole trace arrives", lambda: len(spans(trace)) == 4)
    chain, parent = [], None
    for _ in range(4):
        (span,) = (s for s in spans(trace) if s["parent"] == parent)
        chain.append((span["part"], span["name"]))
        parent = span["id"]
    assert chain == [
        ("projectq-startrun", "a request"),
        ("projectq-startrun", "hatchet.run_workflow"),
        ("projectq-test-worker", "test-task"),
        ("projectq-backend", "POST /node/v1/start"),
    ]
    assert [line["msg"] for line in lines(worker, trace)] == ["working", "reported"]
    # The test's worker has no key of a node: the backend knows the address, refuses it and says so, in the same trace.
    said = [line["msg"] for line in lines(ROOT / "dev/run/backend.log", trace)]
    assert said == ["a worker's message is refused", "request"]


def test_metrics_are_on_the_internal_side_only(worker: Path) -> None:
    dev = dev_settings()
    assert get(dev["LISTEN_PUBLIC"] + "/metrics")[0] == 404
    status, body, _ = get(dev["LISTEN_INTERNAL"] + "/metrics")
    assert status == 200
    build = f'build_info{{build="{dev["BUILD"]}"}} 1'
    up = 'dependency_up{dependency="hatchet-engine"} 1'
    for want in (build, up, "db_pool_connections{", "http_request_duration_seconds"):
        assert want in body
    (listening,) = (x for x in log_lines(worker) if x["msg"] == "listening")
    assert listening["build"] == dev["BUILD"]
    status, body, _ = get(listening["address"] + "/metrics")
    assert status == 200 and build in body and "task_duration_seconds" in body
