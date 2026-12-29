"""A stand-in for the control plane and the storage, for the workers' tests: it takes what the contract says, and fails
when told to."""

import json
import time
from datetime import timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Event, Thread
from typing import Any

from projectq_contracts.node import Failure, PrepareResult, Progress, RecognizeResult, RenderResult, Start
from projectq_workers.control import Control

ID = "019b4a10-7c00-7a10-8000-0000000000"
DISPATCH, ATTEMPT = ID + "10", ID + "20"
LATER, SOON = "2099-01-01T00:00:00.000Z", "2020-01-01T00:00:00.000Z"
SECRET = "X-Amz-Signature=5ecret"


class Plane:
    def __init__(self, folder: Path) -> None:
        self.asked: list[tuple[str, dict[str, Any]]] = []
        self.headers: list[dict[str, str]] = []
        self.files: dict[str, bytes] = {}
        self.types: dict[str, str | None] = {}
        self.order: dict[str, Any] = {"step": "none"}
        self.wanted = True
        self.ours = ""  # how the Dispatches of this test end: others are not wanted, as with the real control plane
        self.fail: list[int] = []  # the next answers of the control plane, instead of 200
        self.code = "unknown_attempt"  # what they say
        self.fail_files: list[int] = []
        self.slow = 0.0  # seconds before each answer to a report, and before each byte of a file
        self.short = 0  # so many files break off in the middle
        self.heard = Event()
        token = folder / "token"
        token.write_text("n0de-token\n")
        plane = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, format: str, *args: object) -> None: ...

            def _say(self, status: int, body: bytes = b"") -> None:
                self.send_response(status)
                self.send_header("content-length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def _body(self) -> bytes:
                return self.rfile.read(int(self.headers.get("content-length", 0)))

            def do_POST(self) -> None:
                body = self._body()
                if plane.fail:
                    status = plane.fail.pop(0)
                    error = {"error": {"code": plane.code, "message": "never heard of it", "retryable": False}}
                    return self._say(status, json.dumps(error).encode())
                if self.path.endswith("/progress"):
                    time.sleep(plane.slow)
                plane.headers.append({name.lower(): value for name, value in self.headers.items()})
                self._say(200, json.dumps(plane.take(self.path, body)).encode())

            def do_GET(self) -> None:
                if plane.fail_files:
                    return self._say(plane.fail_files.pop(0), b"<Error>")
                body = plane.files.get(self.path.split("?")[0])
                if body is None or not (plane.slow or plane.short):
                    return self._say(404 if body is None else 200, body or b"")
                self.send_response(200)
                self.send_header("content-length", str(len(body)))
                self.end_headers()
                if plane.short:
                    plane.short -= 1
                    self.wfile.write(body[:-1])
                    self.close_connection = True
                    return None
                for byte in body:
                    time.sleep(plane.slow)
                    self.wfile.write(bytes([byte]))
                    self.wfile.flush()
                return None

            def do_PUT(self) -> None:
                if self.headers.get("content-length") is None or self.headers.get("transfer-encoding"):
                    return self._say(411, b"<Error>")  # storage wants to know the length first
                left = int(self.headers.get("content-length", 0))
                while plane.slow and left > 0:  # a megabyte, and then a while nothing
                    if not self.rfile.read(min(left, 1 << 20)):
                        self.close_connection = True
                        return None
                    left -= 1 << 20
                    time.sleep(plane.slow)
                body = b"" if plane.slow else self._body()
                if plane.fail_files:
                    return self._say(plane.fail_files.pop(0), b"<Error>")
                plane.files[self.path.split("?")[0]] = body
                plane.types[self.path.split("?")[0]] = self.headers.get("content-type")
                self._say(200)

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.address = f"http://127.0.0.1:{self._server.server_port}"
        self.control = Control(self.address, token, "cpu-1", "b1")
        Thread(target=self._server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()

    def file(self, name: str, content: bytes | None = None, expires: str = LATER, kind: str = "") -> dict[str, Any]:
        if content is not None:
            self.files["/" + name] = content
        at: dict[str, Any] = {"url": f"{self.address}/{name}?{SECRET}", "expires": expires}
        return at | ({"headers": {"content-type": kind}} if kind else {})

    def take(self, path: str, body: bytes) -> dict[str, Any]:
        """Holds every message to the contract: a worker that breaks it fails its test here."""
        what = path.rsplit("/", 1)[-1]
        kinds: dict[str, Any] = {"start": Start, "progress": Progress, "failure": Failure}
        kinds["result"] = {"prepare": PrepareResult, "recognize": RecognizeResult, "render": RenderResult}.get(
            self.order["step"]
        )
        kinds[what].model_validate_json(body)
        said = json.loads(body)
        if what == "start" and not said["dispatch"].endswith(self.ours):
            return {"step": "none"}
        self.asked.append((what, said))
        self.heard.set()
        if what == "start":
            return self.order
        assert path == f"/node/v1/attempts/{ATTEMPT}/{what}"
        return {"wanted": self.wanted} if what == "progress" else {"outcome": "accepted"}

    def said(self, what: str) -> list[dict[str, Any]]:
        return [body for kind, body in self.asked if kind == what]


class Task:
    """Hatchet's context, as far as we use it."""

    def __init__(self) -> None:
        self.is_cancelled = False
        self.limit = timedelta()
        self.away = 0  # so many questions Hatchet does not answer

    def refresh_timeout(self, increment_by: timedelta) -> None:
        if self.away:
            self.away -= 1
            raise ConnectionError("Hatchet does not answer")
        self.limit += increment_by
