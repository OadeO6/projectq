"""Runs our engine, or engine1-fork, on GPUs of Modal and brings here what it gives (docs/engine.md, "On a GPU").

    uv run python -m tests.parity.on_modal MODELS RESULTS [--census] [--only NAME]... [--machines N] [--engine1] [--go]

MODELS and RESULTS are folders here, as for run_package.py. It says what the run will cost, and begins only with --go;
at its end it says what it did cost. What is in RESULTS already is not run again. What runs is the last commit of this
folder. RESULTS/logs has what each machine said.

The code and the small files of MODELS go along with each run, so a new table needs no upload. What is large lies in the
volume: see VOLUME. Nothing is deployed, and every machine is gone when its part is done (R27).

What runs is run_package.py, or with --engine1 the frozen engine1-fork in its own GPU mode (run_engine1.py). That one
gets the libraries of our engine and the weights of MODELS, which are the same files as its own. So two such runs differ
in the code alone, when Modal gave them the same kind of processor: `compare` says so.
"""

import argparse
import io
import json
import math
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from projectq_engine.runtime.models import LIST, named

from tests.parity.make_models import TOKENS
from tests.parity.recordings import Recording, census, fast_set
from tests.parity.results import MADE_BY, OWN, ROOT, SOURCE, alone, commit, done
from tests.parity.run_engine1 import NOT_DONE, check_disk, data

ACCOUNT = Path("/home/ubuntu/quran_exp/engine1-fork/modal_settings.json")
"""Names the one profile of Modal that we may use."""
VOLUME = "projectq-parity"
"""Private, because the recordings are other people's. It holds each folder of FOLDERS under the name given there, the
weights of the models in `models-3` and, in `sources-two`, the tables of Yusuf Ali as engine1-fork has him. To put
something there: `modal volume put projectq-parity FILE /samples/FILE`."""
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

GPU, CORES, MEMORY = "A10", 8.0, 32
"""Of each machine: the card of the deployed engine, processor cores, and GiB. It gets no more than these.
Each engine held up to 8.3 GB (2027-01-01). When they want more than there is, Modal ends the machine, and what they
have done is lost."""
PRICE = 0.000275 + CORES * 0.0000131 + MEMORY * 0.00000222
"""Dollars for a second of one machine (modal.com/pricing, 2027-01-01)."""
MOST = 10.0
"""Dollars that a run may cost at the very worst. It is the limit for a whole day (R30), and other runs are not known
here: whoever begins one adds them up."""
ENGINES = 3
"""On each machine, side by side: most of the time the card waits for the processor. They keep 7 to 8 cores busy."""
UNSEEN, BEGINNING, PACE = 70, 60, 6.0
"""Seconds that a machine is paid for before it does anything, as Modal's bill has it (30 to 70); seconds until its
engines have begun and compiled what they compile at first; and how many seconds of sound one engine hears in a second.
So the fast set is foretold at $0.67. On 2027-01-01 it was billed at $0.54."""
STARTING, LONGEST, SENDING = 600, 3600, 300
"""Seconds: what a machine may take until it is there, what it may take then, and how long before that it ends its
engines, so that what they have done is not lost."""

STORE, CODE, MODELS, WORK, ENGINE1 = "/store", "/code", "/models", "/tmp", "/engine1"
"""On a machine: the volume, the clone of this folder, the folder of models, where the engines write, and the frozen
engine1-fork without its weights."""


def on_a_machine(parts: list[list[str]], census: bool, engine1: bool) -> dict[str, Any]:
    """Runs there. One engine for each part, which is a list of recordings. An engine that is not done in time is ended,
    and what it has done until then counts."""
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
        "NUMBA_CACHE_DIR": f"{WORK}/numba",
        # The clone is of another user than the one here.
        **{"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "safe.directory", "GIT_CONFIG_VALUE_0": CODE},
    }
    engines = []
    for number, names in enumerate(parts):
        out = Path(WORK, f"engine-{number}")
        out.parent.mkdir(exist_ok=True)
        chosen = [*(["--census"] if census else []), *(f"--only={name}" for name in names)]
        if engine1:
            run = [
                "-P",
                "tests/parity/run_engine1.py",
                *copy_of_engine1(number, chosen, environment),
                "--results",
                str(out),
            ]
        else:
            run = ["-m", "tests.parity.run_package", MODELS, str(out), "--sources", f"{STORE}/sources-two", *chosen]
        command = ["python", "-B", "-u", *run, "--mode", "gpu"]
        with out.with_suffix(".log").open("w") as log:
            engines.append(
                (out, subprocess.Popen(command, cwd=CODE, env=environment, stdout=log, stderr=subprocess.STDOUT))
            )
    for out, engine in engines:
        try:
            engine.wait(max(0.0, began + LONGEST - SENDING - time.monotonic()))
        except subprocess.TimeoutExpired:
            engine.kill()
            with out.with_suffix(".log").open("a") as log:
                log.write("ENDED: it took too long\n")
        if engine.wait() not in (0, NOT_DONE):  # the system ends one without a word when there is no memory
            with out.with_suffix(".log").open("a") as log:
                log.write(f"AN ENGINE ENDED with code {engine.returncode}, and its recordings are not all done\n")
    results = io.BytesIO()
    with tarfile.open(fileobj=results, mode="w:gz", compresslevel=1) as packed:
        for out, _ in engines:
            for result in out.glob("*/result.json"):
                if result.parent.name != "under-way":
                    packed.add(result.parent, result.parent.name)
    return {
        "said": "".join(out.with_suffix(".log").read_text() for out, _ in engines),
        "results": results.getvalue(),
        "seconds": time.monotonic() - began,
    }


def copy_of_engine1(number: int, chosen: list[str], environment: dict[str, str]) -> list[str]:
    """On a machine: the folder of engine1-fork for one engine, and its list. Each engine has a copy, because it writes
    beside its code. Its weights are those of our models, by their checksums."""
    copy = Path(WORK, f"engine1-{number}")
    shutil.copytree(ENGINE1, copy)
    of_models = {checksum: name for name, checksum in json.loads(Path(MODELS, LIST).read_text()).items()}
    # As `data` reads it, which cannot be imported here: this function is sent, and not its module.
    for line in (copy / "data.sha256").read_text().splitlines():
        checksum, name = line.split(maxsplit=1)
        if not (file := copy / "tree/data" / name).exists():
            file.symlink_to(Path(MODELS, of_models[checksum]))
    # Here its library finds this one in the cache of the server: make_models.py.
    (copy / "tree/data/models/fw-base-quran/tokenizer.json").symlink_to(Path(MODELS, TOKENS))
    command = ["python", "-B", "-m", "tests.parity", *chosen, "list"]
    (copy / "list.tsv").write_bytes(subprocess.check_output(command, cwd=CODE, env=environment))
    return [str(copy), str(copy / "list.tsv")]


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


def needed(longest_part: float) -> float:
    """Seconds that a machine works. longest_part: in seconds of sound."""
    return BEGINNING + longest_part / PACE


def cost(seconds: float, machines: int) -> float:
    """In dollars. seconds: what all of them worked."""
    return (seconds + machines * UNSEEN) * PRICE


def image(modal: Any, code: Path, models: Path, engine1: Path | None) -> Any:
    """Of a machine: the system of this server, whose ffmpeg gives the reference's samples, and the lockfile's libraries
    for a GPU. engine1: the folder of the frozen engine1-fork, if that is to run."""
    system = "python3.12 python3-pip ffmpeg git ca-certificates curl libsndfile1"
    made = modal.Image.from_registry(
        "ubuntu:24.04",
        setup_dockerfile_commands=[
            f"RUN apt-get update && apt-get install -y --no-install-recommends {system}",
            "RUN ln -s /usr/bin/python3.12 /usr/local/bin/python && rm /usr/lib/python3.12/EXTERNALLY-MANAGED",
        ],
        # uv: the same version as in .github/workflows/run.yml
    ).run_commands("curl -LsSf https://astral.sh/uv/0.13.6/install.sh | env UV_INSTALL_DIR=/usr/local/bin sh")
    for file in ("uv.lock", *(str(f.relative_to(code)) for f in sorted(code.glob("**/pyproject.toml")))):
        made = made.add_local_file(code / file, f"/libraries/{file}", copy=True)
    made = made.run_commands(
        "cd /libraries && UV_PROJECT_ENVIRONMENT=/venv uv sync --all-packages --extra listen-gpu --no-dev --frozen"
        " --no-install-workspace --python /usr/bin/python3.12"
    )
    if engine1:
        made = with_engine1(made, engine1)
    made = made.add_local_dir(code, CODE)
    for name in (LIST, *json.loads((models / LIST).read_text(encoding="utf-8"))):
        if (models / name).stat().st_size < LARGE:
            made = made.add_local_file((models / name).resolve(), f"{MODELS}/{name}")
    return made


def with_engine1(made: Any, folder: Path) -> Any:
    """What the frozen engine1-fork needs beside our engine's libraries and weights."""
    [cuts_with] = [line for line in (folder / "libraries.txt").read_text().splitlines() if "scikit-learn" in line]
    made = made.run_commands(f"uv pip install --python /venv/bin/python {cuts_with}")
    made = made.add_local_dir(folder / "tree/tools", f"{ENGINE1}/tree/tools", ignore=["**/__pycache__"])
    for file in (
        "commit.txt",
        "data.sha256",
        "tree/quran_timeline.py",
        *(f"tree/data/{name}" for name in data(folder)),
    ):
        if (folder / file).stat().st_size < LARGE:
            made = made.add_local_file((folder / file).resolve(), f"{ENGINE1}/{file}")
    return made


def clone(root: Path, code: Path) -> Path:
    """The last commit of `root`, such that git still knows it on a machine."""
    subprocess.run(["git", "clone", "--quiet", "--single-branch", f"file://{root}", str(code)], check=True)
    # Modal leaves empty folders out. When the commit is the last one of no branch, the clone has no file in .git/refs,
    # and without that folder git takes it for no repository.
    subprocess.run(["git", "-C", str(code), "update-ref", "refs/sent", "HEAD"], check=True)
    return code


def use_our_account() -> None:
    """For this process, and for what it starts."""
    for name in ("MODAL_TOKEN_ID", "MODAL_TOKEN_SECRET"):  # another account's would go before the profile
        os.environ.pop(name, None)
    os.environ["MODAL_PROFILE"] = json.loads(ACCOUNT.read_text())["profile"]


def run(calls: Sequence[tuple[list[list[str]], bool, bool]], models: Path, results: Path) -> float:
    """Hands each machine its part, and keeps what comes back. The seconds that all of them took: for one that failed,
    all that it may take."""
    use_our_account()
    import modal  # only now: it reads the profile when it is imported

    (results / "logs").mkdir(exist_ok=True)
    began, seconds = time.time(), 0.0
    with tempfile.TemporaryDirectory() as folder:
        code = clone(ROOT, Path(folder) / "code")
        app = modal.App(VOLUME)
        there = app.function(
            image=image(modal, code, models, Path(FOLDERS["reference"]) if any(call[2] for call in calls) else None),
            volumes={STORE: modal.Volume.from_name(VOLUME).read_only()},
            gpu=GPU,
            cpu=(CORES, CORES),
            memory=(MEMORY * 1024, MEMORY * 1024),
            startup_timeout=STARTING,
            timeout=LONGEST,
            max_containers=len(calls),
            single_use_containers=True,
            serialized=True,
        )(on_a_machine)
        with modal.enable_output(), app.run():
            ended = there.starmap(calls, order_outputs=False, return_exceptions=True)
            for number, one in enumerate(ended, 1):
                try:
                    if isinstance(one, BaseException):
                        seconds += LONGEST
                        raise one
                    seconds += one["seconds"]
                    keep(one, results, f"{int(began)}-{number}")
                    print(f"{number}/{len(calls)} {one['seconds']:.0f} s", flush=True)
                    for line in one["said"].splitlines():
                        if "ENDED" in line:
                            print(f"  {line}", flush=True)
                except Exception as failed:  # the other machines are paid for too
                    print(f"{number}/{len(calls)} A MACHINE FAILED: {failed!r}", flush=True)
    return seconds


def keep(ended: dict[str, Any], results: Path, name: str) -> None:
    (results / "logs" / f"{name}.log").write_text(ended["said"])
    with tarfile.open(fileobj=io.BytesIO(ended["results"])) as packed:
        packed.extractall(results, filter="data")


def main() -> int:
    args = argparse.ArgumentParser(prog="python -m tests.parity.on_modal")
    args.add_argument("models", type=Path)
    args.add_argument("results", type=Path)
    args.add_argument("--census", action="store_true")
    args.add_argument("--only", action="append", default=[], metavar="NAME")
    args.add_argument("--machines", type=int, default=4)
    args.add_argument("--engine1", action="store_true", help="run the frozen engine1-fork, and not our engine")
    args.add_argument("--go", action="store_true", help="begin, and not only say what it will cost")
    a = args.parse_args()
    listed = [r for r in (census() if a.census else fast_set()) if not a.only or r.name in a.only]
    if unknown := set(a.only) - {r.name for r in listed}:
        args.error(f"not in the list: {', '.join(sorted(unknown))}")
    build = commit(ROOT, and_=("packages", "workers", "tests", "pyproject.toml"))
    what = f"build {build}"
    made_by: dict[str, str | None] = {"mode": "gpu", "build": build, "models": named(a.models)}
    made_by |= {"numbers": OWN, "source": SOURCE}
    if a.engine1:
        what, made_by = f"engine1-fork {MADE_BY['build']}", {"mode": "gpu", "build": None}
    with alone(a.results):
        check_disk(a.results)
        there = done(a.results, made_by)
        lengths = {r.name: length(r) for r in listed if r.name not in there}
        if not lengths:
            print("ALL DONE")
            return 0
        machines = min(a.machines, math.ceil(len(lengths) / ENGINES))
        parts = shared(lengths, machines * ENGINES)
        calls = [(parts[n::machines], a.census, a.engine1) for n in range(machines)]
        seconds = needed(max(sum(lengths[name] for name in part) for part in parts))
        worst = len(calls) * (STARTING + LONGEST) * PRICE
        dollars = cost(len(calls) * seconds, len(calls))
        print(
            f"{what}: {len(lengths)} recordings, {sum(lengths.values()) / 60:.0f} minutes of sound, on"
            f" {len(calls)} machines: about ${dollars:.2f}, and ${worst:.2f} if each of them takes all of the time that"
            " it may",
            flush=True,
        )
        if seconds > (LONGEST - SENDING) / 2:  # hard recordings take several times what their length suggests
            raise SystemExit(f"each machine would need {seconds:.0f} s of its {LONGEST}: take more of them")
        if worst > MOST:
            raise SystemExit(f"that could be more than ${MOST:.0f}: take fewer machines")
        if not a.go:
            return 0
        took = run(calls, a.models, a.results)
        print(f"{took:.0f} seconds of machines: about ${cost(took, len(calls)):.2f}", flush=True)
        failed = lengths.keys() - done(a.results, made_by)
    print(f"FAILED: {' '.join(sorted(failed))}" if failed else "ALL DONE", flush=True)
    return NOT_DONE if failed else 0


if __name__ == "__main__":
    sys.exit(main())
