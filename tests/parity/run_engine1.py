"""Runs the frozen engine1-fork over a list of recordings and keeps everything a comparison needs.

    python3 run_engine1.py REFERENCE LIST [--results DIR] [--logprobs DIR] [--mode gpu]

REFERENCE is the folder whose `tree/` holds the frozen copy (its README says how it was made); results go to
`results/<name>/` in it. LIST has one recording a line: its name, a tab, its file. The way is the one a caller's file
takes: the engine's own extraction, its models loaded once in this process, and, but for --mode gpu, the settings of its
CPU worker.

With --logprobs the main model is not run on the recording: its saved output is read from DIR/<file name>.npy, for the
census. No `logprobs-main.npy` is written then.

With --mode gpu engine1-fork runs in its own GPU mode, on a machine that on_modal.py brings, and with the libraries of
uv.lock there. That tells what a GPU changes apart from what our code does.

It can be stopped and started at any time: a recording that has a result that counts is not run again, and what a
stopped one had cached is thrown away. It ends with 0 when all are done, with 3 when some failed three times (the last
line names them), and with anything else when it could not go on.

Here it runs with the server's own Python, not with this workspace's: engine1-fork's libraries are installed there
(requirements-engine.txt), and `libraries.txt` in REFERENCE says which.

engine1-fork goes on when a model or a pass fails, with a poorer result and a line in its log. Such a result does not
count here: it is not kept, and the recording is tried again. A result kept earlier is held to the same, and moved to
`set-aside/` when it does not count. A recording that ends the whole process (out of memory) is found out at the next
start, and that was one of its tries: `crashes.txt` counts them.
"""

import argparse
import hashlib
import importlib
import json
import os
import shutil
import sys
import time
import traceback
from collections import Counter
from pathlib import Path
from typing import Any

HEAD = "6948987e7d098282bcf5caf4dc0dae4086fe10ec"
ROOM_GB = 3.6
"""The third model is loaded only when 2.9 GB are free at that moment, and left out otherwise. So a recording starts
only when there is room."""
FULLEST = 0.89
"""How full the disk may be when a recording begins. The owner is told before it is 90 % full, and others write too."""
NOT_DONE = 3
TRIES = 3
SETTINGS = {
    # as quran_worker.py sets them, for one engine in CPU mode
    "MKL_ENABLE_INSTRUCTIONS": "AVX512",
    "QURAN_DEVICE": "cpu",
    "QURAN_THREADS": "2",
    "QURAN_CTC_ACCEL": "compile",
    # the words after every pass, kept beside the result; it changes nothing else
    "QURAN_TRACE": "1",
    # nothing from the network: every model is on the disk
    "HF_HUB_OFFLINE": "1",
    "TRANSFORMERS_OFFLINE": "1",
}
ON_A_GPU = {"QURAN_DEVICE": "gpu", "QURAN_CTC_ACCEL": "off"}
"""What is set otherwise there. The rest of its GPU mode engine1-fork sets itself (tools/device.py). Its deployed app
has 4 threads; here it has 2, as our engine has."""


def load(module: str) -> Any:
    return importlib.import_module(module)


INHERITED = ("QURAN_", "V2_", "VF_", "MKL_", "OMP_", "TORCH", "HF_", "TRANSFORMERS_")
"""What engine1-fork and its libraries read from the environment. A switch left on in somebody's shell must not reach
them."""


def look_in(tree: Path) -> None:
    """From here on `load` finds the modules of engine1-fork, those of this copy, and they find no switch."""
    for name in [n for n in os.environ if n.startswith(INHERITED)]:
        del os.environ[name]
    sys.path[:0] = [str(tree), str(tree / "tools")]


class Engine1:
    """The frozen engine, and what it computed for the recording under way besides the result it returns."""

    def __init__(self, tree: Path, logprobs: Path | None, mode: str) -> None:
        look_in(tree)
        os.environ.update(SETTINGS | (ON_A_GPU if mode == "gpu" else {}))
        self.tree, self.saved, self.mode = tree, logprobs, mode
        self.numpy: Any = load("numpy")
        self.soundfile: Any = load("soundfile")
        self.pipeline: Any = load("pipeline2")
        if os.environ["QURAN_DEVICE"] != mode:
            raise SystemExit("engine1-fork found no GPU that it can use, and would go on with the processor")
        self.extraction: Any = load("audio_extract")
        self.timeline: Any = load("quran_timeline")
        self.repair: Any = load("repair")
        second, third, analysis = load("ear2"), load("ear3"), load("analysis2")
        if not (second.available() and third.available()):
            raise SystemExit("the second or the third model is missing: this would not be the reference")
        self._acoustic, self.timeline.ctc_logprobs = self.timeline.ctc_logprobs, self._keep_acoustic
        self._run_wav, self.pipeline.run_wav = self.pipeline.run_wav, self._keep_analysis
        for module, name in (
            (second, "logprobs"),
            (second, "read_text"),
            (third, "logprobs"),
            (analysis, "_enhance_fill"),
            (self.repair, "whisper_text"),
            (load("analyze_video"), "read_window"),
        ):
            self._tell_failures(module, name)
        self.timeline.get_ctc_model()
        self.compiled = self.timeline._CTC[0]
        self.kept: dict[str, Any] = {}
        self.logprobs: dict[str, Any] = {}
        self.failed: list[str] = []

    def _tell_failures(self, module: Any, name: str) -> None:
        """engine1-fork catches what these raise and goes on without them. It still does, but we know."""
        plain = getattr(module, name)

        def told(*args: Any, **more: Any) -> Any:
            try:
                return plain(*args, **more)
            except Exception as e:
                self.failed.append(f"{module.__name__}.{name}: {type(e).__name__}: {e}")
                raise

        setattr(module, name, told)

    def run(self, file: str) -> dict[str, Any]:
        self.file, self.kept, self.logprobs, self.failed = file, {}, {}, []
        self.timeline._CTC[0] = self.compiled  # after one failure engine1-fork would stay with the plain model
        stages: dict[str, float] = {}
        try:
            result: dict[str, Any] = self.pipeline.run(file, None, None, stages=stages, verbose=False)
        except self.extraction.AudioInputError as e:
            result = self.extraction.error_json(Path(file).name, e.code, e.message)
        self.check_tree()
        self.failed += told_by_the_engine(self.kept.get("diag"), self.kept.get("ear3_skipped"))
        if self.mode == "cpu" and self.timeline._CTC[0] is self.timeline._EAGER[0]:
            self.failed.append("the compiled main model failed, and the plain one took its place")
        if self.failed:
            raise RuntimeError("; ".join(dict.fromkeys(self.failed)))
        self.kept |= {"file": file, "stages": stages, "extracted": self.timeline.LAST_EXTRACT[0]}
        return result

    def _keep_acoustic(self, wav: str, *rest: Any, **more: Any) -> Any:
        # Asked a second time, it hears the enhanced copy (analysis2._enhance_fill); with a saved output, only then.
        which = "enhanced" if self.saved or "main" in self.logprobs else "main"
        self.logprobs[which] = self._acoustic(wav, *rest, **more)
        return self.logprobs[which]

    def _keep_analysis(self, wav: str, *rest: Any, **more: Any) -> Any:
        samples, _ = self.soundfile.read(wav, dtype="int16")
        self.kept |= {"sound": hashlib.sha256(samples.tobytes()).hexdigest(), "samples": len(samples)}
        key = hashlib.sha1(self.soundfile.read(wav, dtype="float32")[0]).hexdigest()[:32]  # the name of its caches
        for stale in self.tree.glob(f"work/*/{key}*"):
            stale.unlink()
        for cache in (self.repair._UCACHE, self.repair._WCACHE, self.repair._SCACHE):
            cache.pop(key, None)
        if self.saved:
            more["lp"] = self.numpy.load(self.saved / f"{Path(self.file).name}.npy").astype("float32")
        result, analysis = self._run_wav(wav, *rest, **more)
        self.kept |= {"key": key} | {k: analysis.get(k) for k in ("diag", "trace", "ear3_skipped")}
        return result, analysis

    def check_tree(self) -> None:
        """Every module comes from the copy: a copy that ran the original's code has cost engine1-fork days."""
        own = {f.stem for f in [*self.tree.glob("*.py"), *self.tree.glob("tools/*.py")]}
        for name, module in list(sys.modules.items()):
            file = getattr(module, "__file__", None)
            if name in own and file and not Path(file).is_relative_to(self.tree):
                raise SystemExit(f"{name} was loaded from {file}, not from {self.tree}")


def told_by_the_engine(diag: list[dict[str, Any]] | None, third_left_out: bool | None) -> list[str]:
    """What went wrong by engine1-fork's own account, which it writes into its diagnostics and nowhere else."""
    wrong = [f"pass {d['p']}: {d.get('error')}" for d in diag or [] if "-error" in d["p"]]
    return wrong + (["the third model was left out, for want of memory"] if third_left_out else [])


def why_not(out: Path) -> str:
    """Why the result in this folder does not count; empty when it does."""
    try:
        about = json.loads((out / "result.json").read_text(encoding="utf-8"))["about"]
        diag = json.loads((out / "passes.json").read_text(encoding="utf-8"))["diag"]
        return "; ".join(told_by_the_engine(diag, about.get("ear3_skipped")))
    except (OSError, ValueError, LookupError, TypeError, AttributeError) as e:
        return f"it cannot be read: {type(e).__name__}: {e}"


def is_done(reference: Path, out: Path) -> bool:
    if out.exists() and (why := why_not(out)):
        print(f"{out.name}: what is there does not count, and is set aside: {why}", flush=True)
        (reference / "set-aside").mkdir(exist_ok=True)
        out.rename(reference / "set-aside" / f"{out.name}-{time.time_ns()}")
    return out.exists()


class UnderWay:
    """The folder for the recording under way: its name, and its result until all of it is written. When it is there at
    the start, that recording took the process with it."""

    def __init__(self, reference: Path) -> None:
        self.folder, self.crashes = reference / "under-way", reference / "crashes.txt"

    def tries(self) -> Counter[str]:
        """What the crashes so far have cost each recording."""
        if (self.folder / "name").exists():
            with self.crashes.open("a") as f:
                f.write((self.folder / "name").read_text() + "\n")
            self.end()
        return Counter(self.crashes.read_text().splitlines() if self.crashes.exists() else [])

    def begin(self, name: str) -> None:
        self.end()  # of one that was killed before its name was written
        (self.folder / "result").mkdir(parents=True)
        (self.folder / "name").write_text(name)

    def keep(self, out: Path) -> None:
        out.parent.mkdir(exist_ok=True)
        (self.folder / "result").rename(out)

    def end(self) -> None:
        shutil.rmtree(self.folder, ignore_errors=True)


def check_disk(folder: Path) -> None:
    disk = shutil.disk_usage(folder)
    if disk.used / (disk.used + disk.free) > FULLEST:
        raise SystemExit(f"the disk is more than {100 * FULLEST:.0f} % full")


def available_gb() -> float:
    for line in Path("/proc/meminfo").read_text().splitlines():
        if line.startswith("MemAvailable"):
            return int(line.split()[1]) / 1e6
    raise RuntimeError("no MemAvailable in /proc/meminfo")


def machine(mode: str) -> str:
    """Its kind of card, if the models hear on one, and its kind of processor: on another kind the second model and, on
    the CPU, the reading model write other texts (docs/engine.md, "Repeatable")."""
    lines = (line.partition(":") for line in Path("/proc/cpuinfo").read_text(encoding="utf-8").splitlines())
    about = {name.strip(): value.strip() for name, _, value in lines}
    processor = " ".join(about.get(name, "?") for name in ("vendor_id", "cpu family", "model"))
    return f"{load('torch').cuda.get_device_name()} with {processor}" if mode == "gpu" else processor


def data(reference: Path) -> dict[str, str]:
    """The sha256 of each file that it reads, by its name in `tree/data`."""
    lines = (reference / "data.sha256").read_text().splitlines()
    return {name: checksum for checksum, name in (line.split(maxsplit=1) for line in lines)}


def check_data(reference: Path) -> None:
    """The models and tables are not copied but linked. They must still be what the first run read."""
    for name, expected in data(reference).items():
        with (reference / "tree/data" / name).open("rb") as f:
            if hashlib.file_digest(f, "sha256").hexdigest() != expected:
                raise SystemExit(f"{name} is not the file the reference was made with")


def write(path: Path, document: object) -> None:
    path.write_text(json.dumps(document, ensure_ascii=False, default=lambda o: o.item()), encoding="utf-8")


def one(engine: Engine1, file: str, out: Path) -> str:
    """Runs one recording and writes what it gave to `out`. The answer is for the log. Raises when it does not count."""
    check_disk(engine.tree)
    while (free := available_gb()) < ROOM_GB:
        print(f"waiting for memory: {free:.1f} GB available", flush=True)
        time.sleep(60)
    began = time.time()
    result = engine.run(file)
    seconds = time.time() - began
    for which, lp in engine.logprobs.items():
        engine.numpy.save(out / f"logprobs-{which}.npy", lp)
    write(out / "passes.json", {k: engine.kept.pop(k, None) for k in ("diag", "trace")})
    about = {"seconds": round(seconds, 1), "load": os.getloadavg()[1], **engine.kept}
    made_by = {"mode": engine.mode, "machine": machine(engine.mode)}
    write(out / "result.json", made_by | {"json": result, "about": about})
    length = engine.kept.get("samples", 0) / 16000
    return f"{length:.0f} s of sound in {seconds:.0f} s, {len(result.get('segments', []))} captions"


def main() -> None:
    args = argparse.ArgumentParser()
    args.add_argument("reference", type=Path)
    args.add_argument("list", type=Path)
    args.add_argument("--results", type=Path)
    args.add_argument("--logprobs", type=Path)
    args.add_argument("--mode", choices=("cpu", "gpu"), default="cpu")
    a = args.parse_args()
    reference: Path = a.reference.resolve()
    results: Path = (a.results or reference / "results").resolve()
    if a.mode == "gpu" and (a.logprobs or results == reference / "results"):
        args.error("--mode gpu hears everything itself, and not into the reference: give --results, and no --logprobs")
    if (reference / "commit.txt").read_text().strip() != HEAD:
        raise SystemExit("the frozen copy is not the commit this script is for")
    under_way, given_up = UnderWay(reference), []
    tries = under_way.tries()  # before anything can end this process: what is noted there counts once
    check_data(reference)
    recordings = [line.split("\t")[:2] for line in a.list.read_text().splitlines() if line.strip()]
    left = [(name, file) for name, file in recordings if not is_done(reference, results / name)]
    print(f"{len(recordings)} recordings, {len(left)} to run", flush=True)
    engine = Engine1(reference / "tree", a.logprobs, a.mode)
    engine.check_tree()
    while left:
        again = []
        for i, (name, file) in enumerate(left, 1):
            if tries[name] >= TRIES:
                given_up.append(name)
                continue
            tries[name] += 1
            under_way.begin(name)
            try:
                said = one(engine, file, under_way.folder / "result")
                under_way.keep(results / name)
                print(f"{i}/{len(left)} {name}: {said}", flush=True)
            except Exception:
                print(f"{i}/{len(left)} {name}: FAILED\n{traceback.format_exc()}", flush=True)
                again.append((name, file))
            finally:
                under_way.end()
        left = again
    if given_up:
        print(f"NOT DONE: {' '.join(given_up)}", flush=True)
        sys.exit(NOT_DONE)
    print("REFERENCE_DONE", flush=True)


if __name__ == "__main__":
    main()
