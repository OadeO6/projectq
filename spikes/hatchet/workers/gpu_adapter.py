"""Turns GPU tasks into calls to a serverless provider.
SLOTS: calls this process follows at once. CAP: calls allowed at once across ALL adapters, enforced by Hatchet (0 = rely on SLOTS only)."""
import os, time
from datetime import timedelta
from hatchet_sdk import ConcurrencyStrategy, Context, Hatchet
import providers
from common import Job, Reporter, send

NAME, SLOTS, CAP = os.environ.get("NODE_NAME", "adapter"), int(os.environ.get("SLOTS", 2)), int(os.environ.get("CAP", 0))
P = providers.get()
h = Hatchet()


@h.task(name="recognize-gpu", input_validator=Job, retries=2, schedule_timeout=timedelta(hours=24), execution_timeout=timedelta(minutes=30),
        concurrency=[ConcurrencyStrategy(expression="'provider'", max_runs=CAP, strategy="GROUP_ROUND_ROBIN")] if CAP else None)
def recognize(job: Job, ctx: Context) -> dict:
    rep = Reporter(job, NAME)
    rep.stage("started", try_=ctx.retry_count, run=ctx.workflow_run_id)
    call = send("GET", "/calls/" + job.key)["call"]
    if call:
        rep.stage("reattached", call=call)
    else:
        call = P.submit(job)
        send("PUT", "/calls/" + job.key, dict(Call=call, Provider=P.name))
        rep.stage("submitted", call=call)
    while (res := P.poll(call)) is None:
        if ctx.is_cancelled:
            P.cancel(call)
            rep.stage("call_cancelled")
            rep.close()
            raise RuntimeError("cancelled")
        time.sleep(0.2)
    return {"accepted": rep.result(res), "node": NAME}


if __name__ == "__main__":
    h.worker(NAME, slots=SLOTS, workflows=[recognize]).start()
