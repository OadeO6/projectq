"""Can a job be lost while no node is there to take it?"""
from lib import *
import datetime
from hatchet_sdk import Hatchet
os.environ["HATCHET_CLIENT_SERVER_URL"] = "http://localhost:18080"
h = Hatchet()
def status(run):
    try: return str(h.runs.get(run).run.status)
    except Exception as e: return f"{type(e).__name__} {str(e)[:90]!r}".replace("\n", " ")
RES = lambda j, s=60: wait(j["job"], "completed", s)
up("a", SLOTS=1); warm(); rm("a"); time.sleep(35)
j = submit(seconds=0.1); time.sleep(15); print("known task, no node online:", status(j["run"])); up("a", SLOTS=1)
try: RES(j); ok = True
except TimeoutError: ok = False
report("0a job sent while no node is online runs when one arrives", ok)
# a task name nobody has registered (as in a first deployment, or a new engine version with its own task name)
name = "new%d" % time.time()
j = submit(seconds=0.1, mode=name); time.sleep(3); first = status(j["run"]); print("unregistered task:", first)
time.sleep(12); up("g", NODE_CLASS=name, SLOTS=1)
try: RES(j); ok = True
except TimeoutError: ok = False
report("0b job for a task nobody registered yet", ok, hatchet_says=first.split(" ")[0], sent_again=len(ev(j["job"], "requeued")), times_run=len(ev(j["job"], "started")))
rm("g")
