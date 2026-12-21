"""Many callers, nodes and cancellations at once on few Audios; then the rules that must hold are checked. usage: test.py [nolock]"""
import random, sys, threading, time
import psycopg, model as M
DSN = "postgresql://postgres:x@127.0.0.1:15436/postgres"
M.LOCK = "nolock" not in sys.argv
setup = psycopg.connect(DSN, autocommit=True)
for t in ("events", "job_outputs", "recognitions", "dispatches", "jobs", "works", "audios", "engine_builds"): setup.execute(f"drop table if exists {t} cascade")
setup.execute(open("schema.sql").read()); setup.execute("insert into engine_builds values('0+a','0')")
AUD = [setup.execute("insert into audios(sound_hash) values(%s) returning id", (f"h{i}",)).fetchone()[0] for i in range(60)]
CRASH = set(AUD[:5]); how, errors, stop, lock = {}, {}, threading.Event(), threading.Lock()
def count(d, k):
    with lock: d[k] = d.get(k, 0) + 1
def tx(conn, f, *a):
    for _ in range(5):
        try:
            with conn.transaction(): return f(conn, *a)
        except (psycopg.errors.DeadlockDetected, psycopg.errors.UniqueViolation) as e: count(errors, type(e).__name__)
def caller(i):
    c = psycopg.connect(DSN, autocommit=True); r = random.Random(i)
    for n in range(100):
        key = f"{i}-{n}"; a = r.choice(AUD); jid, new = tx(c, M.create, "app", key, r.choice(["cpu", "gpu"]), r.choice([1, 2, 3]), r.random() < .05)
        if r.random() < .2: again, new2 = tx(c, M.create, "app", key, "cpu", 1, False); assert again == jid and not new2
        count(how, tx(c, M.attach, jid, a, "0+a"))
        if r.random() < .25: time.sleep(r.random() * .01); tx(c, M.cancel, jid)
def node(i):
    c = psycopg.connect(DSN, autocommit=True); r = random.Random(1000 + i)
    while not stop.is_set():
        d = c.execute("select d.work,d.mode,w.audio from dispatches d join works w on w.id=d.work where not d.stopped or random()<.02 order by random() limit 1").fetchone()          # (now and then a stopped one: the late copy of a cut-off node)
        if not d: time.sleep(.002); continue
        time.sleep(r.random() * .01)
        count(how, "node:" + str(tx(c, M.fail, d[0], "engine_crashed") if d[2] in CRASH else tx(c, M.accept, d[0], f"n{i}", d[1], "{}")))
ns = [threading.Thread(target=node, args=(i,)) for i in range(8)]; cs = [threading.Thread(target=caller, args=(i,)) for i in range(24)]
t = time.time(); [x.start() for x in ns + cs]; [x.join() for x in cs]
end = time.time() + 20
while time.time() < end and setup.execute("select 1 from works where state='open' limit 1").fetchone(): time.sleep(.05)
stop.set(); [x.join() for x in ns]
q = lambda s: setup.execute(s).fetchone()[0]
rules = {
 "every job has ended": q("select count(*) from jobs where state not in ('completed','failed','cancelled')"),
 "each job ended exactly once (one notice)": q("select count(*) from (select j.id from jobs j left join events e on e.job=j.id and e.stage in ('completed','failed','cancelled') group by j.id having count(e.n)<>1) x"),
 "a completed job has a Recognition of its own Audio": q("select count(*) from jobs j join job_outputs o on o.job=j.id left join recognitions r on r.id=o.recognition where j.state='completed' and (r.id is null or r.audio<>j.audio)"),
 "no Audio is processed again without force or a cancel before it": q("""select count(*) from works w where w.state='done' and exists(select 1 from recognitions r where r.audio=w.audio and r.created<w.created)
                                                             and not exists(select 1 from job_outputs o join jobs j on j.id=o.job where o.work=w.id and j.force)"""),
 "no job waits on work that has stopped": q("select count(*) from job_outputs o join works w on w.id=o.work where o.state='waiting' and w.state<>'open'"),
 "cancelled work had nobody left waiting": q("select count(*) from works w where w.state='cancelled' and exists(select 1 from job_outputs o where o.work=w.id and o.state in ('waiting','done'))"),
 "a sound that crashes this build is tried once": q("select count(*) from (select audio from works w where state='failed' and not exists(select 1 from job_outputs o join jobs j on j.id=o.job where o.work=w.id and j.force) group by audio having count(*)>1) x"),
}
print(f"{q('select count(*) from jobs')} jobs on {len(AUD)} Audios by 24 callers and 8 nodes in {time.time()-t:.1f} s, locking {'on' if M.LOCK else 'OFF'}"); print(dict(sorted(how.items()))); print("retried after:", errors or "nothing")
for k, v in rules.items(): print("ok  " if v == 0 else f"BROKEN {v}x", k)
