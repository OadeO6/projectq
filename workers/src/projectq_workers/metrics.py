"""A worker's /metrics, in the Prometheus format (docs/operations.md, "Traces and metrics").

The library's registry already holds the Python runtime and the process. Labels stay few and bounded: a task's name, an
outcome, a mode. Never an id.
"""

import logging

from prometheus_client import Gauge, Histogram, start_http_server

log = logging.getLogger(__name__)

BUILD = Gauge("build_info", "Always 1: the build that is running.", ["build"])
TASKS = Histogram(
    "task_duration_seconds",
    "Tasks that ended, by outcome, and how long they took.",
    ["task", "outcome"],
    buckets=(0.1, 0.5, 1, 2.5, 5, 10, 30, 60, 120, 300, 600, 1800),
)


def serve(address: str, build: str) -> str:
    """Answers on the worker's internal side, from a thread of its own. Returns the address it got: port 0 is any.

    Call it under `if __name__ == "__main__"`: Hatchet's SDK starts a helper process that imports the worker's file
    again.
    """
    host, _, port = address.rpartition(":")
    BUILD.labels(build).set(1)
    server, _ = start_http_server(int(port), host)
    at = "{}:{}".format(*server.server_address[:2])
    log.info("listening", extra={"side": "internal", "address": at, "build": build})
    return at
