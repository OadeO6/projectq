"""The way of a recording through all of the parts: the running backend with its storage and Hatchet, the light worker,
and a CPU node. In place of its 4 GB engine the node has a small program that hears the same in everything; the drill
`path` has the real one (tests/test_drills.py)."""

import json
import subprocess
import time
import urllib.error
import urllib.request
import uuid
from collections.abc import Callable, Iterator
from email.message import Message
from pathlib import Path
from typing import IO, Any, TextIO

import pytest

from tests.local import ROOT, SECRETS, dev_settings, eventually, log_lines
from tests.test_api import api, ask
from tests.test_workers import ENGINE, Node

HEARD: dict[str, Any] = {
    "segments": [
        {"id": 1, "type": "basmala", "start": 0.5, "end": 2.0, "words": [[0.5, 0.8], [0.8, 1], [1, 1.5], [1.5, 2]]},
        {
            "id": 2,
            "type": "verse",
            "surah": 112,
            "ayah": 1,
            "word_range": [1, 4],
            "start": 2.5,
            "end": 5.0,
            "words": [[2.5, 3], [3, 3.5], [3.5, 4], [4, 5]],
        },
    ],
    "summary": {"duration": 7.0, "sound_seconds": 4.0, "unexplained_sound_seconds": 0.0, "warnings": []},
}


def node(name: str, folder: Path, plane: str | None = None, **more: Any) -> Node:
    """One that the running backend knows, by the name and the token that `make up` made for it. plane: another way to
    that backend, host:port."""
    who = {"NODE_NAME": name, "NODE_TOKEN_FILE": str(SECRETS / f"node_{name}")}
    where = {"CONTROL_PLANE": f"http://{plane or dev_settings()['LISTEN_INTERNAL']}"}
    return Node(name.partition("-")[0], folder / name, who | where, found=HEARD, **more)


@pytest.fixture(scope="module")
def light(alone: TextIO, tmp_path_factory: pytest.TempPathFactory) -> Iterator[Node]:
    if not (ROOT / "dev/run/sources").exists():
        pytest.skip("needs the translations' tables: dev/up.sh says where")
    made = node("light-1", tmp_path_factory.mktemp("light"))
    yield made
    made.end()


@pytest.fixture
def cpu(light: Node, tmp_path: Path) -> Iterator[Node]:
    made = node("cpu-1", tmp_path)
    yield made
    made.end()


Start = Callable[..., Node]
"""`start` of conftest.py: `node`, and it is ended whatever happens."""


def video(file: Path) -> bytes:
    """7 s of a noise that nobody has heard before."""
    noise = ["-f", "lavfi", "-i", f"anoisesrc=seed={uuid.uuid4().int % 2**32}:duration=7:amplitude=0.1"]
    picture = ["-f", "lavfi", "-i", "color=size=64x64:duration=7:rate=5"]
    subprocess.run(["ffmpeg", "-v", "error", "-y", *noise, *picture, "-c:a", "aac", str(file)], check=True)
    return file.read_bytes()


def told(file: Path, title: str) -> bytes:
    """The same video with a title: other bytes, the same sound."""
    other = file.with_name("told.mp4")
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-i", str(file), "-c", "copy", "-metadata", f"title={title}", str(other)],
        check=True,
    )
    return other.read_bytes()


def send(file: bytes, *sources: str, **more: Any) -> str:
    """As a caller does it. The id of its job."""
    wanted = {"mode": "cpu", "outputs": {"captions": {"sources": sources}}} | more
    wanted |= {"file": {"bytes": len(file), "type": "video/mp4"}}
    code, job = api("POST", "/v1/jobs", wanted, **{"idempotency-key": str(uuid.uuid4())})
    assert code == 201, job
    assert ask("PUT", job["upload"]["url"], file, job["upload"]["headers"])[0] == 200
    code, said = api("POST", f"/v1/jobs/{job['id']}/uploaded")
    assert code == 200, said
    return str(job["id"])


def now(job: str) -> dict[str, Any]:
    code, said = api("GET", f"/v1/jobs/{job}")
    assert code == 200, said
    return said


def ended(job: str, seconds: float = 120) -> dict[str, Any]:
    eventually(f"job {job} has ended", lambda: "ended" in now(job)["times"], seconds)
    return now(job)


def captions(job: dict[str, Any], source: str) -> dict[str, Any]:
    assert job["state"] == "completed", job
    code, file = ask("GET", job["outputs"]["captions"]["files"][source])
    assert code == 200, file
    found: dict[str, Any] = json.loads(file)
    return found


def offered(source: str) -> dict[str, Any]:
    """What the API says of a Source. A caption file names it with the same words, which are written elsewhere."""
    code, said = api("GET", "/v1/sources")
    assert code == 200, said
    found: dict[str, Any] = next(one for one in said["sources"] if one["id"] == source)
    return found


class _Stays(urllib.request.HTTPRedirectHandler):
    def redirect_request(
        self, req: urllib.request.Request, fp: IO[bytes], code: int, msg: str, headers: Message, newurl: str
    ) -> None:
        return None


def where(recognition: str, source: str) -> tuple[int, str]:
    """What the API answers who wants captions: the code, and the address of the file."""
    address = f"http://{dev_settings()['LISTEN_PUBLIC']}/v1/recognitions/{recognition}/captions?source={source}"
    key = {"authorization": f"Bearer {(SECRETS / 'api_key').read_text()}"}
    try:
        urllib.request.build_opener(_Stays).open(urllib.request.Request(address, headers=key), timeout=30)
    except urllib.error.HTTPError as answer:
        return answer.code, answer.headers.get("Location", "")
    return 202, ""


def test_from_a_recording_to_its_captions(cpu: Node, tmp_path: Path) -> None:
    file = tmp_path / "video.mp4"
    first = ended(send(video(file), "yusuf_ali"))
    made = captions(first, "yusuf_ali")
    assert [(c["start"], c["end"]) for c in made["captions"]] == [(500, 2000), (2500, 5000)]
    assert made["captions"][1]["text"] and made["source"] == offered("yusuf_ali")
    about = first["outputs"]["captions"]
    assert about["surahs"][0]["surah"] == 112 and about["made_by"]["mode"] == "cpu" and not about["made_by"]["reused"]
    assert len(cpu.heard()) == 1

    # The same sound in another file is known, and in another Source it is only rendered.
    again = ended(send(told(file, "again"), "yusuf_ali", "pickthall"))
    assert again["audio"] == first["audio"] and again["outputs"]["captions"]["made_by"]["reused"]
    assert captions(again, "yusuf_ali") == made
    other = captions(again, "pickthall")
    assert [c["start"] for c in other["captions"]] == [500, 2500]
    assert other["captions"][1]["text"] != made["captions"][1]["text"] and other["source"] == offered("pickthall")
    assert len(cpu.heard()) == 1, "it was not listened to again"

    # A last report that arrives after the result is answered, and changes nothing.
    begun = [line for line in log_lines(ROOT / "dev/run/backend.log") if line["msg"] == "started"]
    attempt = next(line["attempt"] for line in reversed(begun) if line["step"] == "recognize")
    late = {"n": 999, "at": first["since"], "stage": "decode"}
    token = {"authorization": f"Bearer {(SECRETS / 'node_cpu-1').read_text()}", "content-type": "application/json"}
    address = f"http://{dev_settings()['LISTEN_INTERNAL']}/node/v1/attempts/{attempt}/progress"
    assert ask("POST", address, json.dumps(late).encode(), token) == (200, b'{"wanted":false}\n')
    assert now(first["id"])["state"] == "completed"

    # Whoever knows the Recognition gets the file from storage.
    code, address = where(about["recognition"], "pickthall")
    assert code == 302 and json.loads(ask("GET", address)[1]) == other


def test_a_file_without_sound_costs_nobody_any_listening(cpu: Node) -> None:
    job = ended(send(b"no recording at all", "yusuf_ali"))
    assert (job["state"], job["error"]["code"], job["error"]["retryable"]) == ("failed", "not_audio", False)
    assert not cpu.heard()


def test_a_caller_who_cancels_stops_the_engine(cpu: Node, tmp_path: Path) -> None:
    (cpu.root / "hold").touch()
    job = send(video(tmp_path / "video.mp4"), "yusuf_ali")
    eventually("the engine works", lambda: len(cpu.heard()) == 1)
    assert api("POST", f"/v1/jobs/{job}/cancel")[1]["state"] == "cancelled"
    eventually("the engine is killed", lambda: "an engine ended" in cpu.log.read_text())
    (cpu.root / "hold").unlink()
    assert ended(send(video(tmp_path / "video.mp4"), "yusuf_ali"))["state"] == "completed", "the next one is heard"


def test_a_recording_that_crashes_the_engine_fails_and_harms_no_other(
    light: Node, start: Start, tmp_path: Path
) -> None:
    crashes = ENGINE.replace("    json.dump", "    os.path.exists('crash') and os._exit(9)\n    json.dump", 1)
    cpu = start("cpu-1", tmp_path, engine=crashes)
    (cpu.root / "crash").touch()
    job = ended(send(video(tmp_path / "video.mp4"), "yusuf_ali"), 240)
    assert job["state"] == "failed" and job["error"]["code"] == "processing_failed", job
    assert len(cpu.heard()) == 3, "three tries"
    (cpu.root / "crash").unlink()
    assert ended(send(video(tmp_path / "video.mp4"), "yusuf_ali"))["state"] == "completed"


def test_a_node_that_is_killed_leaves_its_work_to_another(light: Node, start: Start, tmp_path: Path) -> None:
    """Hatchet notices within half a minute."""
    first = start("cpu-1", tmp_path)
    (first.root / "hold").touch()
    job = send(video(tmp_path / "video.mp4"), "yusuf_ali")
    eventually("the engine works", lambda: len(first.heard()) == 1)
    first.process.kill()
    second = start("cpu-2", tmp_path)
    began = time.monotonic()
    assert ended(job, 240)["state"] == "completed" and len(second.heard()) == 1
    print(f"done elsewhere after {time.monotonic() - began:.0f} s")
