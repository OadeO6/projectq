"""The worker of test.py: one task whose idempotency key is the Dispatch's id."""
import logging, time
from datetime import timedelta
from hatchet_sdk import Context
from hatchet_sdk.types.idempotency import TTLBasedIdempotencyConfig
from pydantic import BaseModel
from projectq_workers.logs import setup
from projectq_workers.settings import Settings
setup("key-test"); settings = Settings(); hatchet = settings.hatchet(); log = logging.getLogger("key")
class Input(BaseModel):
    dispatch: str
    seconds: float = 0
    fail: bool = False
@hatchet.task(name="pq-key-test", input_validator=Input, retries=0, schedule_timeout=timedelta(minutes=1), execution_timeout=timedelta(minutes=1),
              idempotency=TTLBasedIdempotencyConfig(key_expression="input.dispatch", ttl=timedelta(days=1)))
def run(given: Input, ctx: Context) -> dict[str, str]:
    log.info("ran", extra={"dispatch": given.dispatch}); time.sleep(given.seconds)
    if given.fail: raise RuntimeError("on purpose")
    return {"ok": "1"}
if __name__ == "__main__": hatchet.worker(settings.node_name, slots=10, workflows=[run]).start()
