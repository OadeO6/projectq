"""A pull node: any machine that dials out to Hatchet and runs engine processes, one per slot.
NODE_NAME, NODE_CLASS (cpu | gpu), SLOTS, USER_MAX (jobs one user may have running at once), ENGINE (fake | quran)."""
import json, os, subprocess, sys, threading, time
from datetime import timedelta
from hatchet_sdk import ConcurrencyStrategy, Context, Hatchet
from common import Job, Reporter

NAME, CLASS = os.environ.get("NODE_NAME", "node"), os.environ.get("NODE_CLASS", "cpu")
SLOTS, USER_MAX = int(os.environ.get("SLOTS", 1)), int(os.environ.get("USER_MAX", 100))
HERE = os.path.dirname(os.path.abspath(__file__))


class Cancelled(Exception):
    pass


def run_fake(job, stage, cancelled):
    p = subprocess.Popen([sys.executable, HERE + "/fake_engine.py", str(job.seconds)], stdout=subprocess.PIPE, text=True)
    out = {}

    def read():
        for line in p.stdout:
            e = json.loads(line)
            if "stage" in e:
                stage(e["stage"])
            else:
                out.update(e["done"])

    t = threading.Thread(target=read, daemon=True)
    t.start()
    while p.poll() is None:
        if cancelled():
            p.kill()
            p.wait()
            raise Cancelled()
        time.sleep(0.05)
    t.join()
    if p.returncode:
        raise RuntimeError("engine exit %s" % p.returncode)
    return out


ENGINE = run_fake
if os.environ.get("ENGINE") == "quran":
    from quran_engine import load, run as ENGINE

h = Hatchet()


@h.task(name="recognize-" + CLASS, input_validator=Job, retries=2,
        schedule_timeout=timedelta(hours=24),          # Hatchet's default CANCELS a job that waited 5 minutes
        execution_timeout=timedelta(seconds=60),       # extended below from the recording's length
        concurrency=[ConcurrencyStrategy(expression="input.user", max_runs=USER_MAX, strategy="GROUP_ROUND_ROBIN")])
def recognize(job: Job, ctx: Context) -> dict:
    rep = Reporter(job, NAME)
    rep.stage("started", try_=ctx.retry_count, run=ctx.workflow_run_id)
    ctx.refresh_timeout(timedelta(seconds=60 + 6 * job.seconds))
    try:
        res = ENGINE(job, rep.stage, lambda: ctx.is_cancelled)
    except Cancelled:
        rep.stage("engine_killed")
        rep.close()
        raise RuntimeError("cancelled")
    return {"accepted": rep.result(res), "node": NAME}


if __name__ == "__main__":
    if ENGINE is not run_fake:
        load()
    h.worker(NAME, slots=SLOTS, workflows=[recognize]).start()
