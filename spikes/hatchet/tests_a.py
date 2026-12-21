"""Latency, priority, fairness, cancellation, timing."""
import statistics as st, sys, time
from lib import *
only = sys.argv[1:]
def want(n): return not only or n in only

if want("1"):
    up("a", SLOTS=2); warm(n=3)
    for direct in (True, False):
        d = []
        for _ in range(100):
            j = submit(seconds=0.05, direct=direct)["job"]; s = wait(j, "started")["t"]; q = ev(j, "queued")[0]["t"]; d.append((s - q) * 1000)
            wait(j, "result_accepted" if direct else "completed")
        d.sort(); report("1 latency " + ("task alone" if direct else "through the parent workflow"), d[94] < 100, median_ms=round(st.median(d)), p95_ms=round(d[94]), max_ms=round(d[-1]))
if want("6"):
    up("a", SLOTS=1); warm()
    back = [submit(seconds=1, priority=1, user=f"u{i%5}", direct=True)["job"] for i in range(30)]
    wait(back[2], "started"); t = time.time(); hi = submit(seconds=1, priority=3, user="vip", direct=True)["job"]
    s = wait(hi, "started")["t"]; ahead = sum(1 for b in back if any(t < e["t"] < s for e in ev(b, "started")))
    report("6 priority", ahead <= 1, started_after_s=round(s - t, 2), backlog_jobs_that_started_first=ahead, backlog=30)
    wait(back[-1], "result_accepted", 90)
if want("5"):
    for cap in (100, 2):
        up("a", SLOTS=4, USER_MAX=cap); time.sleep(3); warm()
        n = 300; many = [submit(seconds=0.5, user="heavy", direct=True)["job"] for _ in range(n)]
        t = time.time(); one = submit(seconds=0.5, user="light", direct=True)["job"]; s = wait(one, "started", 200)["t"]
        left = n - db.execute("select count(distinct job) c from events where stage='started' and job=any(%s) and at<to_timestamp(%s)", (many, s)).fetchone()["c"]
        report(f"5 fairness, one user may run {cap} at once (4 slots)", s - t < 3 and left > 20, second_user_waited_s=round(s - t, 2), first_users_jobs_still_waiting=left)
        while db.execute("select count(distinct job) c from events where stage='result_accepted' and job=any(%s)", (many,)).fetchone()["c"] < n: time.sleep(1)
if want("8"):
    procs = lambda: sum("fake_engine.py" in l for l in sh("docker", "top", "projectq-spike-a", "-eo", "pid,args").splitlines())
    for direct in (False, True):
        up("a", SLOTS=1); warm(); how = "started by the control plane" if direct else "through a parent workflow"
        j = submit(seconds=40, direct=direct)["job"]; wait(j, "acoustic"); waiting = submit(seconds=1)["job"]; nxt = submit(seconds=1)["job"]
        before = procs(); t = time.time()
        for x in (waiting, j): requests.delete(f"{U}/jobs/{x}", headers=A).raise_for_status()
        try: k = wait(j, "engine_killed", 20)["t"] - t; s = wait(nxt, "started", 20)["t"] - t
        except TimeoutError: k = s = None
        time.sleep(3); report("8 cancel, " + how, k is not None and procs() == 0 and not ev(waiting, "started"), engine_stopped_after_s=k and round(k, 2), slot_reused_after_s=s and round(s, 2), engines_before=before, engines_after=procs(), cancelled_waiting_job_ran=bool(ev(waiting, "started")))
