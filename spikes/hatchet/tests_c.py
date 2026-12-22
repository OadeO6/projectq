"""Hatchet's database is lost completely. Can everything be rebuilt from our own records?"""
import re, time
from lib import *
up("a", SLOTS=1); warm()
jobs = [submit(seconds=20, user=f"u{i}")["job"] for i in range(5)]; wait(jobs[0], "acoustic"); t = time.time()
# 1. Hatchet and its database disappear; a new one is set up from nothing
sh("docker", "stop", "projectq-spike-hatchet-engine-1", "projectq-spike-hatchet-dashboard-1")
sh("docker", "exec", "projectq-spike-postgres-1", "psql", "-U", "hatchet", "-d", "projectq", "-c", "drop database hatchet with (force)")
sh("docker", "exec", "projectq-spike-postgres-1", "psql", "-U", "hatchet", "-d", "projectq", "-c", "create database hatchet")
sh("docker", "volume", "rm", "-f", "projectq-spike_config", check=False)
subprocess.run(["docker", "compose", "up", "-d", "--force-recreate", "migration", "setup-config", "hatchet-engine", "hatchet-dashboard"], cwd=HERE, capture_output=True, check=True)
time.sleep(10)
tok = subprocess.run(["docker", "compose", "run", "--rm", "--no-deps", "setup-config", "/hatchet/hatchet-admin", "token", "create", "--config", "/hatchet/config", "--tenant-id", "707d0855-80ab-4e1f-a156-f1c4546cbf52"], cwd=HERE, capture_output=True, text=True).stdout.strip().splitlines()[-1]
env = open(HERE + "/.env").read(); open(HERE + "/.env", "w").write(re.sub(r"HATCHET_CLIENT_TOKEN=.*", "HATCHET_CLIENT_TOKEN=" + tok, env)); os.environ["HATCHET_CLIENT_TOKEN"] = tok
rebuilt = time.time() - t
# 2. the control plane and the node restart with the new token; nothing else is done by hand
control(); up("a", SLOTS=1)
for j in jobs: wait(j, "completed", 400)
o = [db.execute("select count(*) c from results where key=(select key from jobs where id=%s)", (j,)).fetchone()["c"] for j in jobs]
report("14 Hatchet's database lost and rebuilt empty", all(x == 1 for x in o), jobs=len(jobs), results=sum(o), sent_again=sum(len(ev(j, "requeued")) for j in jobs), rebuild_s=round(rebuilt), all_done_after_s=round(time.time() - t))
