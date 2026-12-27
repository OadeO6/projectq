"""One Dispatch, one run (README.md, test 15). After `make up`: uv run python spikes/hatchet/keys/test.py"""
import json, os, subprocess, sys, time, uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parents[3]))
from tests.local import ROOT, dev_settings, eventually, log_lines, worker_settings
here = Path(__file__).parent; out_dir = ROOT / "dev/run"; log = out_dir / "keys-worker.log"; exe = out_dir / "startrun"
subprocess.run(["go", "build", "-o", str(exe), "./internal/processing/internal/dispatch/startrun"], cwd=ROOT / "backend", check=True)
env = {**os.environ, **dev_settings()}
def start(**given):
    r = subprocess.run([str(exe), "pq-key-test", json.dumps(given)], env=env, capture_output=True, text=True, timeout=60)
    return ("run", r.stdout.split()[1]) if r.returncode == 0 else ("refused", r.stderr.strip().splitlines()[-1][-130:])
with log.open("w") as out:
    w = subprocess.Popen([sys.executable, str(here / "worker.py")], env=worker_settings("hatchet_worker_token"), stdout=out, stderr=out)
ran = lambda k: sum(l.get("msg") == "ran" and l.get("dispatch") == k for l in log_lines(log))
try:
    eventually("connected", lambda: "waiting for tasks" in log.read_text())
    a = f"a-{uuid.uuid4()}"; first = start(dispatch=a, seconds=3); eventually("a runs", lambda: ran(a) == 1)
    again = start(dispatch=a, seconds=3); print("while it runs: ", first[0], "then", again[0], "| names the first run:", first[1] in again[1]); print("   says:", again[1])
    time.sleep(4); late = start(dispatch=a, seconds=3); print("after it ended:", late[0], "| names the first run:", first[1] in late[1])
    f = f"f-{uuid.uuid4()}"; ff = start(dispatch=f, fail=True); eventually("f ran", lambda: ran(f) == 1); time.sleep(2); fa = start(dispatch=f); print("after it failed:", fa[0], "| names the first run:", ff[1] in fa[1])
    c = f"c-{uuid.uuid4()}"
    with ThreadPoolExecutor(12) as pool: many = list(pool.map(lambda _: start(dispatch=c), range(24)))
    ids = [x[1] for x in many if x[0] == "run"]; print("24 at once:", len(ids), "started,", sum(x[0] == "refused" for x in many), "refused, all naming it:", all(ids and ids[0] in x[1] for x in many if x[0] == "refused"))
    time.sleep(3); print("times the worker ran them: a", ran(a), "f", ran(f), "c", ran(c))
finally:
    w.terminate(); w.wait(25)
