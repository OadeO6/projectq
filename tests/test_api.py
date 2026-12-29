"""The API of the running backend with the real storage: what no test inside one part shows. A few bytes go to the
bucket projectq-dev. The way through the workers: tests/test_path.py."""

import json
import urllib.error
import urllib.request
import uuid
from typing import Any

from tests.local import SECRETS, dev_settings

BODY = b"no recording, and nobody prepares it"


def ask(method: str, url: str, body: bytes | None = None, headers: dict[str, str] | None = None) -> tuple[int, bytes]:
    try:
        with urllib.request.urlopen(
            urllib.request.Request(url, body, headers or {}, method=method), timeout=30
        ) as answer:
            return answer.status, answer.read()
    except urllib.error.HTTPError as error:
        return error.code, error.read()


def api(method: str, path: str, body: Any = None, **headers: str) -> tuple[int, dict[str, Any]]:
    key = (SECRETS / "api_key").read_text()
    said = {"authorization": f"Bearer {key}", "content-type": "application/json"} | headers
    code, answer = ask(
        method,
        f"http://{dev_settings()['LISTEN_PUBLIC']}{path}",
        json.dumps(body).encode() if body is not None else None,
        said,
    )
    return code, json.loads(answer)


def test_a_file_goes_straight_to_storage() -> None:
    wanted = {"mode": "cpu", "outputs": {"captions": {}}, "file": {"bytes": len(BODY), "type": "audio/mp4"}}
    code, job = api("POST", "/v1/jobs", wanted, **{"idempotency-key": str(uuid.uuid4())})
    assert code == 201, job
    path, at = f"/v1/jobs/{job['id']}", job["upload"]
    try:
        assert api("POST", path + "/uploaded")[1]["error"]["code"] == "upload_missing"
        assert ask("PUT", at["url"], BODY + b"!", at["headers"])[0] == 403, "another size"
        assert ask("PUT", at["url"], BODY, {"content-type": "video/mp4"})[0] == 403, "another type"
        assert ask("PUT", at["url"], BODY, at["headers"])[0] == 200
        code, job = api("POST", path + "/uploaded")
        assert code == 200 and job["state"] == "checking"
    finally:
        assert api("POST", path + "/cancel")[1]["state"] == "cancelled"


def test_nobody_gets_in_without_a_key() -> None:
    public = f"http://{dev_settings()['LISTEN_PUBLIC']}"
    for path in ("/v1/sources", "/v1/capacity", "/v1/events", "/v1/jobs/019b4a10-7c00-7a14-8000-000000000014"):
        assert ask("GET", public + path)[0] == 401
    assert ask("POST", public + "/node/v1/start", b"{}")[0] == 404, "the workers' calls are on the internal side only"
