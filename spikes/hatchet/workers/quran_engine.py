"""The REAL engine behind the same interface: engine1-fork's worker, loaded once, killed and reloaded on cancel.
load() is called by the node's main process only: Hatchet's SDK starts a helper process that imports the node's file again, and an engine loaded at import time was loaded twice."""
import ctypes, json, os, signal, queue, subprocess, sys, tempfile, threading, time
ROOT = os.environ["ENGINE_ROOT"]
_p = _q = None


def _die_with_node(): ctypes.CDLL("libc.so.6").prctl(1, signal.SIGKILL)          # PR_SET_PDEATHSIG: no engine outlives its node


def load():
    global _p, _q
    _q = queue.Queue()
    _p = subprocess.Popen([os.environ.get("ENGINE_PYTHON", "/usr/bin/python3"), ROOT + "/quran_worker.py"], cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, text=True, start_new_session=True, preexec_fn=_die_with_node, env=dict(os.environ, QURAN_CONCURRENCY="1", QURAN_BACKEND="local"))
    def read(p, q):
        for line in p.stdout: q.put(json.loads(line))
        q.put({"event": "error", "error": "engine process ended"})
    threading.Thread(target=read, args=(_p, _q), daemon=True).start()
    while (e := _q.get())["event"] != "ready":
        if e["event"] == "error": raise RuntimeError(e["error"])


def run(job, stage, cancelled):
    if _p is None or _p.poll() is not None: load()
    out = tempfile.mktemp(suffix=".json")
    stage("engine_begin")
    _p.stdin.write(json.dumps(dict(id=1, src=job.audio, out=out, preview=None, device="cpu", backend="local")) + "\n"); _p.stdin.flush()
    while True:
        if cancelled():
            os.killpg(_p.pid, 9); _p.wait()
            from node import Cancelled
            raise Cancelled()
        try: e = _q.get(timeout=0.2)
        except queue.Empty: continue
        if e["event"] == "error": raise RuntimeError(e["error"])
        if e["event"] == "done": return {"json": json.load(open(out)), "stages": e["stages"], "total": e["total"]}

