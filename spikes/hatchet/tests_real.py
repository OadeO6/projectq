"""The real path: Go control plane -> Hatchet -> Python node -> the real engine on this CPU, and -> adapter -> the live Modal app.
usage: tests_real.py AUDIO [cpu] [gpu] [crash]     Costs a few GPU seconds per gpu job."""
import signal, sys, time
from lib import *
audio, only = sys.argv[1], sys.argv[2:]
ROOT = "/home/ubuntu/quran_exp/engine1-fork"
M = json.load(open(ROOT + "/modal_settings.json"))
def host(script, log, **env):
    e = dict(os.environ, HATCHET_CLIENT_SERVER_URL="http://localhost:18080", CONTROL_URL=U, PYTHONUNBUFFERED="1", **env)
    return subprocess.Popen([HERE + "/.venv/bin/python", script], cwd=HERE + "/workers", env=e, stdout=open(HERE + "/out/" + log, "w"), stderr=subprocess.STDOUT, start_new_session=True)
def stop(p):
    os.killpg(p.pid, signal.SIGTERM)
    try: p.wait(20)
    except subprocess.TimeoutExpired: os.killpg(p.pid, signal.SIGKILL)
def show(j):
    e = ev(j); t0 = e[0]["t"]
    print("   ", " | ".join(f"{x['stage']} +{x['t']-t0:.1f}" for x in e))
def payload(key): return db.execute("select payload from results where key=%s", (key,)).fetchone()["payload"]
rm("a", "b", "adapter"); got = {}
if not only or "cpu" in only:
    p = host("node.py", "cpu.log", NODE_NAME="real-cpu", NODE_CLASS="cpu", SLOTS="1", ENGINE="quran", ENGINE_ROOT=ROOT)
    while "waiting for tasks" not in open(HERE + "/out/cpu.log").read(): time.sleep(1); assert p.poll() is None, open(HERE + "/out/cpu.log").read()[-800:]
    time.sleep(2); j = submit(mode="cpu", audio=audio, seconds=30); e = wait(j["job"], "completed", 300); show(j["job"]); got["cpu"] = payload(j["key"])
    q = ev(j["job"]); report("9 real engine on this CPU", len(got["cpu"]["json"]["segments"]) > 0, total_s=round(q[-1]["t"] - q[0]["t"], 1), engine_s=round(got["cpu"]["total"], 1), captions=len(got["cpu"]["json"]["segments"])); stop(p)
G = dict(NODE_NAME="real-gpu", SLOTS="4", CAP="2", PROVIDER="modal", MODAL_PROFILE=M["profile"], MODAL_APP=M["app"])
def adapter(log):
    p = host("gpu_adapter.py", log, **G)
    while "waiting for tasks" not in open(HERE + "/out/" + log).read(): time.sleep(.5); assert p.poll() is None, open(HERE + "/out/" + log).read()[-800:]
    time.sleep(2); return p
if not only or "gpu" in only:
    p = adapter("gpu.log")
    for name in ("cold container", "warm container"):
        j = submit(mode="gpu", audio=audio, seconds=30); wait(j["job"], "completed", 400); show(j["job"]); got["gpu"] = payload(j["key"]); q = ev(j["job"])
        report("9 real engine on Modal, " + name, len(got["gpu"]["json"]["segments"]) > 0, total_s=round(q[-1]["t"] - q[0]["t"], 1), engine_s=round(got["gpu"]["total"], 1), captions=len(got["gpu"]["json"]["segments"]))
    stop(p)
if "cpu" in got and "gpu" in got: report("9 CPU and GPU captions identical", got["cpu"]["json"]["segments"] == got["gpu"]["json"]["segments"])
if not only or "crash" in only:
    p = adapter("gpu2.log"); j = submit(mode="gpu", audio=audio, seconds=30); wait(j["job"], "submitted", 60); os.killpg(p.pid, signal.SIGKILL); t = time.time(); p.wait()
    p = adapter("gpu3.log"); wait(j["job"], "completed", 200); show(j["job"]); subs, re = len(ev(j["job"], "submitted")), len(ev(j["job"], "reattached"))
    report("4 adapter killed during a real Modal call", subs == 1 and re == 1, calls_paid=subs, reattached=re, finished_after_s=round(ev(j["job"], "completed")[0]["t"] - t, 1)); stop(p)
