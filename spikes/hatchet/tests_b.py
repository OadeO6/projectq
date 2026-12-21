"""Failures: a killed node, a cut network, a crashed GPU adapter, a restart of Hatchet itself."""
import sys, time
from lib import *
only = sys.argv[1:]
def want(n): return not only or n in only
def one(q, *a): return db.execute(q, a).fetchone()["c"]
def outcome(key): return dict(results=one("select count(*) c from results where key=%s", key), refused=one("select count(*) c from refused where key=%s", key))

if want("2"):
    rm("b"); up("a", SLOTS=1); warm(); j = submit(seconds=20)["job"]; wait(j, "acoustic")
    up("b", SLOTS=1); time.sleep(5); t = time.time(); sh("docker", "kill", "-s", "KILL", "projectq-spike-a")
    wait(j, "completed", 200); s = [e for e in ev(j, "started")]
    report("2 node killed mid-job", outcome(j)["results"] == 1 and s[-1]["node"] == "b", restarted_elsewhere_after_s=round(s[-1]["t"] - t, 1), attempts=len(s), **outcome(j))
if want("3"):
    for cut, secs in ((12, 30), (120, 60)):
        rm("a", "b"); up("a", SLOTS=1); warm(); j = submit(seconds=secs)["job"]; wait(j, "acoustic"); up("b", SLOTS=1); time.sleep(5)
        t = time.time(); sh("docker", "network", "disconnect", NET, "projectq-spike-a"); time.sleep(cut); sh("docker", "network", "connect", "--alias", "a", NET, "projectq-spike-a")
        wait(j, "completed", 300); time.sleep(20); o = outcome(j)
        starts = [(e["node"], round(e["t"] - t, 1)) for e in ev(j, "started")]
        k = submit(seconds=0.2, user="after")["job"]; back = None
        for _ in range(12):          # does the node that was cut off take work again?
            k = [submit(seconds=2, user=f"x{i}", direct=True)["job"] for i in range(2)]; ns = {wait(x, "started", 60)["node"] for x in k}
            if "a" in ns: back = True; break
            time.sleep(3)
        report(f"3 network cut for {cut} s", o["results"] == 1 and bool(back), starts=starts, node_works_again=bool(back), **o)
if want("4"):
    rm("a", "b"); up("provider", "fake_provider.py"); st = lambda: json.loads(sh("docker", "exec", "projectq-spike-control", "python", "-c", "import requests;print(requests.get('http://provider:9100/stats').text)"))
    for name, cap in (("cap = the adapter's slots only", 0), ("cap = enforced by Hatchet for all adapters", 3)):
        up("provider", "fake_provider.py"); up("adapter", "gpu_adapter.py", SLOTS=3 if not cap else 6, CAP=cap); time.sleep(4); warm("gpu"); time.sleep(3)
        js = [submit(mode="gpu", seconds=45, direct=True, user=f"u{i}")["job"] for i in range(9)]
        while sum(bool(ev(j, "submitted")) for j in js) < 3: time.sleep(0.2)
        time.sleep(5); t = time.time(); sh("docker", "kill", "-s", "KILL", "projectq-spike-adapter"); up("adapter", "gpu_adapter.py", SLOTS=3 if not cap else 6, CAP=cap)
        for j in js: wait(j, "result_accepted", 400)
        s = st(); re = sum(len(ev(j, "reattached")) for j in js)
        report("4 GPU adapter crash, " + name, s["peak"] <= 3 and s["submitted"] - 1 == len(js), most_calls_at_once=s["peak"], allowed=3, calls_paid=s["submitted"] - 1, jobs=len(js), reattached=re)
    rm("adapter", "provider")
if want("10"):
    rm("a", "b"); up("a", SLOTS=2); warm(); js = [submit(seconds=25)["job"] for _ in range(4)]; wait(js[0], "acoustic"); t = time.time()
    subprocess.run(["docker", "compose", "restart", "hatchet-engine"], cwd=HERE, capture_output=True, check=True)
    for j in js: wait(j, "completed", 300)
    n = sum(len(ev(j, "started")) for j in js); o = [outcome(j) for j in js]
    report("10 Hatchet restarted while jobs run and wait", all(x["results"] == 1 for x in o), attempts=n, jobs=4, refused=sum(x["refused"] for x in o), all_done_after_s=round(time.time() - t, 1))
if want("11"):
    rm("a", "b"); up("a", SLOTS=2); warm(); js = [submit(seconds=25)["job"] for _ in range(4)]; wait(js[0], "acoustic"); t = time.time()
    sh("docker", "restart", "projectq-spike-control")
    for j in js: wait(j, "completed", 300)
    n = sum(len(ev(j, "started")) for j in js); o = [outcome(j) for j in js]
    report("11 our control plane restarted while jobs run and wait", all(x["results"] == 1 for x in o), attempts=n, jobs=4, all_done_after_s=round(time.time() - t, 1))
if want("12"):
    rm("a", "b"); up("a", SLOTS=1); warm(); j = submit(seconds=30)["job"]; wait(j, "acoustic"); up("b", SLOTS=1); time.sleep(8); t = time.time()
    p = subprocess.Popen(["docker", "stop", "-t", "90", "projectq-spike-a"], stdout=subprocess.DEVNULL); time.sleep(3)
    new = [submit(seconds=1)["job"] for _ in range(3)]; ns = {wait(x, "started", 60)["node"] for x in new}; wait(j, "completed", 100); p.wait()
    s = ev(j, "started"); report("12 node removed while working", len(s) == 1 and ns == {"b"} and outcome(j)["refused"] == 0, attempts=len(s), its_job_finished_on=s[-1]["node"], new_jobs_went_to=sorted(ns), node_gone_after_s=round(time.time() - t, 1))
if want("13"):
    rm("a", "b"); up("a", SLOTS=1); warm(); j = submit(seconds=-1)["job"]; ok = submit(seconds=1)["job"]; t = time.time()          # (a negative duration makes the stand-in engine crash)
    try: f = wait(j, "failed", 90)["t"] - t
    except TimeoutError: f = None
    wait(ok, "completed", 60); report("13 a recording that crashes the engine every time", f is not None and len(ev(j, "started")) == 3, attempts=len(ev(j, "started")), job_marked_failed_after_s=f and round(f, 1), next_job_unharmed=True)
