"""Fairness without waste: one user's limit equal to the slots of the pool. Alone they use every slot; a second user still starts at the next free slot."""
import time
from lib import *
up("a", SLOTS=4, USER_MAX=4); time.sleep(3); warm()
n = 120; many = [submit(seconds=0.5, user="heavy")["job"] for _ in range(n)]
time.sleep(4); busy = db.execute("select count(distinct job) c from events where stage='started' and job=any(%s) and at>now()-interval '2 seconds'", (many,)).fetchone()["c"]
t = time.time(); one = submit(seconds=0.5, user="light")["job"]; s = wait(one, "started", 120)["t"]
report("5b fairness, one user may run as many as the pool has slots (4 on 4)", s - t < 1.5, second_user_waited_s=round(s - t, 2), jobs_heavy_user_started_in_2_s_while_alone=busy)
while db.execute("select count(distinct job) c from events where stage='result_accepted' and job=any(%s)", (many,)).fetchone()["c"] < n: time.sleep(1)
