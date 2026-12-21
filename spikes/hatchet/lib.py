"""Helpers for the spike's tests: start/stop nodes as containers, submit jobs, read the control plane's own event log."""
import json, os, subprocess, time
import psycopg, requests
from psycopg.rows import dict_row
HERE = os.path.dirname(os.path.abspath(__file__))
for l in open(HERE + "/.env"):
    k, _, v = l.strip().partition("="); os.environ.setdefault(k, v)
A = {"Authorization": "Bearer " + os.environ["NODE_TOKEN"]}
U, NET = "http://127.0.0.1:18090", "projectq-spike_default"
db = psycopg.connect("postgresql://hatchet:hatchet@127.0.0.1:15435/projectq", autocommit=True, row_factory=dict_row)


def sh(*a, check=True):
    return subprocess.run(a, capture_output=True, text=True, check=check).stdout.strip()

def up(name, script="node.py", **env):
    rm(name)
    e = dict(NODE_NAME=name, CONTROL_URL="http://control:18090", HATCHET_CLIENT_HOST_PORT="hatchet-engine:7070", HATCHET_CLIENT_SERVER_URL="http://hatchet-dashboard:80", PYTHONUNBUFFERED="1") | {k: str(v) for k, v in env.items()}
    sh("docker", "run", "-d", "--name", "projectq-spike-" + name, "--network", NET, "--network-alias", name, "--env-file", HERE + "/.env", *[x for k, v in e.items() for x in ("-e", f"{k}={v}")],
       "-v", HERE + "/workers:/app/workers:ro", "projectq-spike-node", "python", script)

def control(**env):
    """(re)start the control plane container"""
    rm("control")
    e = dict(HATCHET_CLIENT_HOST_PORT="hatchet-engine:7070", HATCHET_CLIENT_SERVER_URL="http://hatchet-dashboard:80", CONTROL_DB="postgres://hatchet:hatchet@postgres:5432/projectq", RECONCILE="1") | env
    sh("docker", "run", "-d", "--name", "projectq-spike-control", "--network", NET, "--network-alias", "control", "-p", "127.0.0.1:18090:18090", "--env-file", HERE + "/.env", *[x for k, v in e.items() for x in ("-e", f"{k}={v}")],
       "-v", HERE + "/control/control:/control:ro", "projectq-spike-node", "/control")
    for _ in range(60):
        try: requests.get(U + "/health", timeout=1); return
        except requests.RequestException: time.sleep(0.5)

def rm(*names):
    for n in names: sh("docker", "rm", "-f", "projectq-spike-" + n, check=False)

def submit(**k):
    k = dict(user="u", mode="cpu", seconds=1, direct=True) | k
    r = requests.post(U + "/jobs", json=k, headers=A, timeout=30); r.raise_for_status(); return r.json()

def ev(job, stage=None):
    q = "select stage,node,attempt,extract(epoch from at)::float8 t,extract(epoch from received)::float8 r,info from events where job=%s" + (" and stage=%s" if stage else "") + " order by at,n"
    return db.execute(q, (job, stage) if stage else (job,)).fetchall()

def wait(job, stage, timeout=120):
    end = time.time() + timeout
    while time.time() < end:
        if e := ev(job, stage): return e[0]
        time.sleep(0.05)
    raise TimeoutError(f"{job}: no '{stage}' in {timeout} s; has {[e['stage'] for e in ev(job)]}")

def warm(mode="cpu", n=1, name=None):
    """a worker is ready once it has served a job; a task name is registered only once its worker is up, and a job sent before that is lost"""
    time.sleep(6)
    for _ in range(n): wait(submit(mode=mode, seconds=0.05, direct=True, user="warm")["job"], "result_accepted", 90)

RESULTS = HERE + "/out/results.json"
def report(test, ok, **numbers):
    os.makedirs(HERE + "/out", exist_ok=True)
    d = json.load(open(RESULTS)) if os.path.exists(RESULTS) else {}
    d[test] = dict(ok=ok, **numbers); json.dump(d, open(RESULTS, "w"), indent=1)
    print(("PASS " if ok else "FAIL ") + test, json.dumps(numbers), flush=True)
