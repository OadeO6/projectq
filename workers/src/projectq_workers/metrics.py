"""A worker's internal side: /metrics, in the Prometheus format, and its health (docs/operations.md).

The library's registry already holds the Python runtime and the process. Labels stay few and bounded: a task's name, an
outcome, a mode. Never an id.
"""

import json
import logging
from collections.abc import Callable, Iterable
from socketserver import ThreadingMixIn
from threading import Thread
from typing import TYPE_CHECKING, cast
from wsgiref.simple_server import WSGIRequestHandler, WSGIServer, make_server

from prometheus_client import Gauge, Histogram, make_wsgi_app

if TYPE_CHECKING:
    from _typeshed.wsgi import StartResponse, WSGIEnvironment

log = logging.getLogger(__name__)

BUILD = Gauge("build_info", "Always 1: the build that is running.", ["build"])
TASKS = Histogram(
    "task_duration_seconds",
    "Tasks that ended, by outcome, and how long they took.",
    ["task", "outcome"],
    buckets=(0.1, 0.5, 1, 2.5, 5, 10, 30, 60, 120, 300, 600, 1800),
)


Checks = dict[str, Callable[[], bool]]


class _Server(ThreadingMixIn, WSGIServer):
    daemon_threads = True


class _Quiet(WSGIRequestHandler):
    def log_message(self, format: str, *args: object) -> None: ...


def serve(address: str, build: str, ready: Checks | None = None) -> str:
    """Answers /metrics, /healthz and /readyz on the worker's internal side, from threads of its own. Returns the
    address it got: port 0 is any.

    /healthz: the program lives. /readyz: it can do its work: each of `ready` says yes. The same pair as the backend's.

    Call it under `if __name__ == "__main__"`: Hatchet's SDK starts a helper process that imports the worker's file
    again.
    """
    host, _, port = address.rpartition(":")
    BUILD.labels(build).set(1)
    figures = make_wsgi_app()

    def answer(environ: "WSGIEnvironment", start: "StartResponse") -> Iterable[bytes]:
        if environ["PATH_INFO"] not in ("/healthz", "/readyz"):
            return cast(Iterable[bytes], figures(environ, start))
        said: dict[str, object] = {"status": "ok"}
        good = True
        if environ["PATH_INFO"] == "/readyz":
            checks = [{"name": name, "ok": check()} for name, check in (ready or {}).items()]
            good = all(c["ok"] for c in checks)
            said = {"status": "ready" if good else "not_ready", "checks": checks}
        start("200 OK" if good else "503 Service Unavailable", [("Content-Type", "application/json")])
        return [json.dumps(said).encode()]

    server = make_server(host, int(port), answer, _Server, _Quiet)
    Thread(target=server.serve_forever, name="internal", daemon=True).start()
    at = f"{host}:{server.server_port}"
    log.info("listening", extra={"side": "internal", "address": at, "build": build})
    return at
