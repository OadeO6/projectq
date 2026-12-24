"""A worker for the tests here, started as its own process like a real one: the workers' settings, the workers' token,
their logs, traces and metrics, and one task."""

import logging
import time
import urllib.error
import urllib.request
from datetime import timedelta

from hatchet_sdk import Context
from projectq_workers import metrics, traces
from projectq_workers.logs import setup
from projectq_workers.settings import Settings
from projectq_workers.tasks import task
from pydantic import BaseModel


class TestSettings(Settings):
    backend: str = ""
    """Its internal side: where a report goes."""


setup("test-worker")
settings = TestSettings()
hatchet = settings.hatchet()
log = logging.getLogger("hatchet_worker")


class Input(BaseModel):
    wait: bool = False
    """Until it is cancelled."""
    report: bool = False
    """Tell the backend, as a real task does with its result."""


@hatchet.task(
    name="test-task",
    input_validator=Input,
    schedule_timeout=timedelta(minutes=2),  # never Hatchet's defaults: docs/research/orchestrator.md
    execution_timeout=timedelta(minutes=2),
)
def run(given: Input, ctx: Context) -> dict[str, str]:
    with task("test-task", ctx):
        log.info("working")
        while given.wait and not ctx.is_cancelled:
            time.sleep(0.05)
        if given.report:
            report = urllib.request.Request(settings.backend + "/node/v1/start", b"{}", traces.headers())
            try:
                urllib.request.urlopen(report, timeout=10)
            except urllib.error.HTTPError as answer:
                log.info(
                    "reported", extra={"status": answer.code}
                )  # 404 until M1 builds it: the way there is what counts
    return {"node": settings.node_name}


if __name__ == "__main__":
    traces.setup("test-worker", settings.node_name, settings.build, settings.traces_endpoint)
    metrics.serve(settings.listen_internal, settings.build)
    hatchet.worker(settings.node_name, slots=2, workflows=[run]).start()
