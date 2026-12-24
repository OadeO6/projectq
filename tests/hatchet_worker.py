"""A worker for test_hatchet.py, started as its own process like a real one: the workers' settings, the workers' token,
and one task that waits until it is cancelled."""

import time
from datetime import timedelta

from hatchet_sdk import Context
from projectq_workers.logs import setup
from projectq_workers.settings import Settings
from pydantic import BaseModel

setup("test-worker")
settings = Settings()
hatchet = settings.hatchet()


class Input(BaseModel):
    wait: bool


@hatchet.task(
    name="test-tokens",
    input_validator=Input,
    schedule_timeout=timedelta(minutes=2),  # never Hatchet's defaults: docs/research/orchestrator.md
    execution_timeout=timedelta(minutes=2),
)
def run(task: Input, ctx: Context) -> dict[str, str]:
    while task.wait and not ctx.is_cancelled:
        time.sleep(0.05)
    return {"node": settings.node_name}


if __name__ == "__main__":
    hatchet.worker(settings.node_name, slots=2, workflows=[run]).start()
