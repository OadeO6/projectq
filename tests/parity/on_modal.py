"""Runs run_package.py on GPUs of Modal and brings here what it writes (docs/engine.md, "Where the tests run").

    uv run python -m tests.parity.on_modal MODELS RESULTS [--census] [--only NAME]... [--machines N] [--go]

MODELS and RESULTS are folders here, as for run_package.py. It says what the run will cost, and begins only with --go;
at its end it says what it did cost. What is in RESULTS already is not run again. What runs is the last commit of this
folder. RESULTS/logs has what each machine said, and on which card and processor: the second model hears on that one,
and it writes other texts on another kind (docs/engine.md, "Repeatable").

The code and the small files of MODELS go along with each run, so a new table needs no upload. What is large lies in the
volume: see VOLUME. Nothing is deployed, and every machine is gone when its part is done (R27).
"""

import argparse
import io
import json
import os
import subprocess
import sys
import tarfile
import tempfile
import time
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Any

from projectq_engine.runtime.models import LIST, named

from tests.parity.recordings import Recording, census, fast_set
from tests.parity.results import OWN, ROOT, SOURCE, commit, done
from tests.parity.run_engine1 import NOT_DONE

ACCOUNT = Path("/home/ubuntu/quran_exp/engine1-fork/modal_settings.json")
"""Names the one profile of Modal that we may use."""
VOLUME = "projectq-parity"
"""Private, because the recordings are other people's. It holds each folder of FOLDERS under the name given there, the
weights of the models in `models-3` and the tables of Yusuf Ali in `sources-two`. To put something there:
`modal volume put projectq-parity FILE /samples/FILE`."""
FOLDERS = {
    "reference": "/home/ubuntu/projectq-engine-reference",
    "samples": "/home/ubuntu/samples",
    "qab": "/home/ubuntu/quran_exp/reserch/sandbox/qab",
    "census": "/home/ubuntu/quran_exp_r25/census",
    "generated": "/home/ubuntu/quran_exp/generated_samples",
}
"""Where the recordings and their lists lie on this server. fast_set.toml names them so, and they have the same names on
a machine of Modal."""
LARGE = 50_000_000
"""Bytes. A file of MODELS from this size on is taken from the volume. `run_package` checks it like the others."""

GPU, CORES, MEMORY = "A10", 4.0, 16
"""Of each machine: the card of the deployed engine, processor cores, and GiB."""
PRICE = 0.000275 + CORES * 0.0000131 + MEMORY * 0.00000222
"""Dollars for a second of one machine (modal.com/pricing, 2027-01-01)."""
ENGINES = 3
"""On each machine, side by side: most of the time the card waits for the processor."""
START, PACE = 60, 6.0
"""Seconds until the engines of a machine have begun and compiled what they compile at first, and how many seconds of
sound one engine hears in a second: 5 to 15 in the first trial (2027-01-01)."""
LONGEST = 3600
"""Seconds after which a machine is ended, whatever it does."""

STORE, CODE, MODELS = "/store", "/code", "/models"
"""On a machine: the volume, the clone of this folder, and the folder of models."""


def machine(parts: list[list[str]], census: bool) -> dict[str, Any]:
    """Runs there. One engine for each part, which is a list of recordings."""
    began = time.monotonic()
    for name, there in FOLDERS.items():
        Path(there).parent.mkdir(parents=True, exist_ok=True)
        Path(there).symlink_to(f"{STORE}/{name}")
    for name in json.loads(Path(MODELS, "models.json").read_text()):
        if not (file := Path(MODELS, name)).exists():
            file.parent.mkdir(exist_ok=True)
            file.symlink_to(f"{STORE}/models-3/{name}")
    environment = {
        "PATH": "/venv/bin:/usr/bin:/bin",
        "HOME": "/root",
        "PYTHONPATH": "packages/engine/src:packages/contracts/src:workers/src",
        "NUMBA_CACHE_DIR": "/tmp/numba",
        # The clone is of another user than the one here.
        **{"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "safe.directory", "GIT_CONFIG_VALUE_0": CODE},
    }
    run = ["python", "-B", "-u", "-m", "tests.parity.run_package", MODELS]
    how = ["--mode", "gpu", "--sources", f"{STORE}/sources-two", *(["--census"] if census else [])]
    engines = []
    for number, names in enumerate(parts):
        out = Path(f"/tmp/engine-{number}")
        with out.with_suffix(".log").open("w") as log:
            command = [*run, str(out), *how, *(f"--only={name}" for name in names)]
            engines.append(
                (out, subprocess.Popen(command, cwd=CODE, env=environment, stdout=log, stderr=subprocess.STDOUT))
            )
    codes = [engine.wait() for _, engine in engines]
    results = io.BytesIO()
    with tarfile.open(fileobj=results, mode="w:gz", compresslevel=1) as packed:
        for out, _ in engines:
            for result in out.glob("*/result.json"):
                if result.parent.name != "under-way":
                    packed.add(result.parent, result.parent.name)
    ask = ["nvidia-smi", "--query-gpu=name,driver_version", "--format=csv,noheader"]
    about = dict(line.split(":", 1) for line in Path("/proc/cpuinfo").read_text().splitlines() if ":" in line)
    cpu = {name.strip(): value.strip() for name, value in about.items()}
    return {
        "codes": codes,
        "card": subprocess.run(ask, capture_output=True, text=True).stdout.strip(),
        "processor": " ".join(cpu[key] for key in ("vendor_id", "cpu family", "model", "model name")),
        "said": "".join(out.with_suffix(".log").read_text() for out, _ in engines),
        "results": results.getvalue(),
        "seconds": time.monotonic() - began,
    }


def length(recording: Recording) -> float:
    """In seconds of sound, as the reference heard it. A file that was refused has none."""
    result = Path(FOLDERS["reference"], "results", recording.name, "result.json")
    return (json.loads(result.read_text(encoding="utf-8"))["about"].get("samples") or 0) / 16000


def shared(lengths: dict[str, float], parts: int) -> list[list[str]]:
    """The recordings in so many parts that take about as long, and none that is empty."""
    made: list[list[str]] = [[] for _ in range(min(parts, len(lengths)))]
    full = [0.0] * len(made)
    for name in sorted(lengths, key=lambda name: -lengths[name]):
        least = full.index(min(full))
        made[least].append(name)
        full[least] += lengths[name] + 1
    return made


def cost(longest_part: float, machines: int) -> float:
    """In dollars, when each machine is there until the longest part is heard. longest_part: in seconds of sound."""
    return machines * PRICE * (START + longest_part / PACE)


def image(modal: Any, code: Path, models: Path) -> Any:
    """Of a machine: the system of this server, whose ffmpeg gives the reference's samples, and the lockfile's libraries
    for a GPU."""
    system = "python3.12 python3-pip ffmpeg git ca-certificates curl libsndfile1"
    made = modal.Image.from_registry(
        "ubuntu:24.04",
        setup_dockerfile_commands=[
            f"RUN apt-get update && apt-get install -y --no-install-recommends {system}",
            "RUN ln -s /usr/bin/python3.12 /usr/local/bin/python && rm /usr/lib/python3.12/EXTERNALLY-MANAGED",
        ],
    ).run_commands("curl -LsSf https://astral.sh/uv/0.13.6/install.sh | env UV_INSTALL_DIR=/usr/local/bin sh")
    for file in ("uv.lock", *(str(f.relative_to(code)) for f in sorted(code.glob("**/pyproject.toml")))):
        made = made.add_local_file(code / file, f"/libraries/{file}", copy=True)
    made = made.run_commands(
        "cd /libraries && UV_PROJECT_ENVIRONMENT=/venv uv sync --all-packages --extra listen-gpu --no-dev --frozen"
        " --no-install-workspace --python /usr/bin/python3.12"
    ).add_local_dir(code, CODE)
    for name in (LIST, *json.loads((models / LIST).read_text(encoding="utf-8"))):
        if (models / name).stat().st_size < LARGE:
            made = made.add_local_file((models / name).resolve(), f"{MODELS}/{name}")
    return made


def run(calls: Sequence[tuple[list[list[str]], bool]], models: Path, results: Path) -> float:
    """Hands each machine its part, and keeps what comes back. The seconds that all of them took."""
    os.environ["MODAL_PROFILE"] = json.loads(ACCOUNT.read_text())["profile"]
    import modal  # only now: it reads the profile when it is imported

    (results / "logs").mkdir(parents=True, exist_ok=True)
    began, seconds = time.time(), 0.0
    with tempfile.TemporaryDirectory() as folder:
        code = Path(folder) / "code"
        subprocess.run(["git", "clone", "--quiet", "--single-branch", f"file://{ROOT}", str(code)], check=True)
        app = modal.App(VOLUME)
        there = app.function(
            image=image(modal, code, models),
            volumes={STORE: modal.Volume.from_name(VOLUME).read_only()},
            gpu=GPU,
            cpu=CORES,
            memory=MEMORY * 1024,
            timeout=LONGEST,
            max_containers=len(calls),
            single_use_containers=True,
            serialized=True,
        )(machine)
        with modal.enable_output(), app.run():
            ended: Iterable[Any] = there.starmap(calls, order_outputs=False, return_exceptions=True)
            for number, one in enumerate(ended, 1):
                if isinstance(one, BaseException):
                    print(f"{number}/{len(calls)} A MACHINE FAILED: {one!r}", flush=True)
                    continue
                seconds += one["seconds"]
                keep(one, results, f"{int(began)}-{number}")
                print(f"{number}/{len(calls)} {one['seconds']:.0f} s, {one['card']}, {one['processor']}", flush=True)
    return seconds


def keep(ended: dict[str, Any], results: Path, name: str) -> None:
    (results / "logs" / f"{name}.log").write_text(f"{ended['card']}\n{ended['processor']}\n{ended['said']}")
    with tarfile.open(fileobj=io.BytesIO(ended["results"])) as packed:
        packed.extractall(results, filter="data")


def main() -> int:
    args = argparse.ArgumentParser(prog="python -m tests.parity.on_modal")
    args.add_argument("models", type=Path)
    args.add_argument("results", type=Path)
    args.add_argument("--census", action="store_true")
    args.add_argument("--only", action="append", default=[], metavar="NAME")
    args.add_argument("--machines", type=int, default=4)
    args.add_argument("--go", action="store_true", help="begin, and not only say what it will cost")
    a = args.parse_args()
    listed = [r for r in (census() if a.census else fast_set()) if not a.only or r.name in a.only]
    if unknown := set(a.only) - {r.name for r in listed}:
        args.error(f"not in the list: {', '.join(sorted(unknown))}")
    build = commit(ROOT, and_=("packages", "workers", "tests", "pyproject.toml"))
    made_by = {"build": build, "models": named(a.models), "mode": "gpu", "numbers": OWN, "source": SOURCE}
    there = done(a.results, made_by)
    lengths = {r.name: length(r) for r in listed if r.name not in there}
    if not lengths:
        print("ALL DONE")
        return 0
    parts = shared(lengths, a.machines * ENGINES)
    calls = [(parts[n :: a.machines], a.census) for n in range(min(a.machines, len(parts)))]
    dollars = cost(max(sum(lengths[name] for name in part) for part in parts), len(calls))
    print(
        f"build {build}: {len(lengths)} recordings, {sum(lengths.values()) / 60:.0f} minutes of sound, on {len(calls)}"
        f" machines: about ${dollars:.2f}, and ${len(calls) * LONGEST * PRICE:.2f} at the very most",
        flush=True,
    )
    if not a.go:
        return 0
    seconds = run(calls, a.models, a.results)
    print(f"{seconds:.0f} seconds of machines: about ${seconds * PRICE:.2f}, without their start", flush=True)
    failed = lengths.keys() - done(a.results, made_by)
    print(f"FAILED: {' '.join(sorted(failed))}" if failed else "ALL DONE", flush=True)
    return NOT_DONE if failed else 0


if __name__ == "__main__":
    sys.exit(main())
