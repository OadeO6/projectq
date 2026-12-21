"""The four moves of the model. Each is one transaction that first locks the Audio, so moves on the same Audio happen one after the other.
LOCK=False shows what goes wrong without it."""
LOCK = True


def _lock(c, audio):
    if LOCK: c.execute("select 1 from audios where id=%s for update", (audio,))

def _finish(c, job, state, error=None):
    r = c.execute("update jobs set state=%s, error=%s where id=%s and state not in ('completed','failed','cancelled') returning id", (state, error, job)).fetchone()
    if r: c.execute("insert into events(job,stage) values(%s,%s)", (job, state))          # the notice to the caller: same transaction as the change

def create(c, product, key, mode, priority, force):
    """the same idempotency key gives the same job"""
    r = c.execute("insert into jobs(product,idempotency_key,mode,priority,force) values(%s,%s,%s,%s,%s) on conflict do nothing returning id", (product, key, mode, priority, force)).fetchone()
    return (r[0], True) if r else (c.execute("select id from jobs where product=%s and idempotency_key=%s", (product, key)).fetchone()[0], False)

def attach(c, job, audio, build, kind="recognition"):
    """the job's Audio is known: reuse a Recognition, join open work, or start work"""
    _lock(c, audio)
    st, mode, prio, force = c.execute("select state,mode,priority,force from jobs where id=%s for update", (job,)).fetchone()
    if st == "cancelled": return "cancelled"
    c.execute("update jobs set audio=%s where id=%s", (audio, job))
    if not force:
        r = c.execute("""select r.id from recognitions r left join engine_builds b on b.build=r.build where r.audio=%s and (r.made_by='person' or b.status='accepted')
                         order by (r.made_by='person') desc, r.created desc limit 1""", (audio,)).fetchone()
        if r:
            c.execute("insert into job_outputs(job,kind,recognition,state) values(%s,%s,%s,'done')", (job, kind, r[0])); _finish(c, job, "completed"); return "reused"
        f = c.execute("select error from works where audio=%s and kind=%s and build=%s and state='failed' and error='engine_crashed' limit 1", (audio, kind, build)).fetchone()
        if f:          # this build has crashed on this very sound before: do not crash three more times
            c.execute("insert into job_outputs(job,kind,state) values(%s,%s,'failed')", (job, kind)); _finish(c, job, "failed", f[0]); return "known_failure"
    w = c.execute("select id,mode,priority from works where audio=%s and kind=%s and state='open'", (audio, kind)).fetchone()
    if w is None:
        wid = c.execute("insert into works(audio,kind,build,mode,priority) values(%s,%s,%s,%s,%s) returning id", (audio, kind, build, mode, prio)).fetchone()[0]
        c.execute("insert into dispatches(work,mode,priority) values(%s,%s,%s)", (wid, mode, prio)); how = "started"
    else:
        wid, how = w[0], "joined"
        if (mode == "gpu" and w[1] == "cpu") or (prio > w[2]):          # someone more urgent joins: send the work again, better placed; whichever copy finishes first counts
            c.execute("update works set mode=%s, priority=%s where id=%s", ("gpu" if "gpu" in (mode, w[1]) else "cpu", max(prio, w[2]), wid))
            c.execute("insert into dispatches(work,mode,priority) values(%s,%s,%s)", (wid, "gpu" if "gpu" in (mode, w[1]) else "cpu", max(prio, w[2]))); how = "joined_and_raised"
    c.execute("insert into job_outputs(job,kind,work) values(%s,%s,%s)", (job, kind, wid)); c.execute("update jobs set state='queued' where id=%s", (job,))
    return how

def accept(c, work, node, mode, body):
    """a node delivers. The first result closes the work; a result nobody waits for any more is still kept, it is paid for"""
    audio, build = c.execute("select audio,build from works where id=%s", (work,)).fetchone(); _lock(c, audio)
    st = c.execute("select state from works where id=%s for update", (work,)).fetchone()[0]
    if st in ("done", "failed"): return "refused"
    if st == "cancelled" and c.execute("select 1 from recognitions where audio=%s and build=%s", (audio, build)).fetchone(): return "refused"
    r = c.execute("insert into recognitions(audio,work,build,mode,node,body) values(%s,%s,%s,%s,%s,%s) returning id", (audio, work, build, mode, node, body)).fetchone()[0]
    if st == "cancelled": return "kept"
    c.execute("update works set state='done' where id=%s", (work,)); c.execute("update dispatches set stopped=true where work=%s", (work,))
    for (j,) in c.execute("update job_outputs set state='done', recognition=%s where work=%s and state='waiting' returning job", (r, work)).fetchall():
        if not c.execute("select 1 from job_outputs where job=%s and state='waiting'", (j,)).fetchone(): _finish(c, j, "completed")
    return "accepted"

def fail(c, work, error):
    audio = c.execute("select audio from works where id=%s", (work,)).fetchone()[0]; _lock(c, audio)
    if not c.execute("update works set state='failed', error=%s where id=%s and state='open' returning id", (error, work)).fetchone(): return "ignored"
    for (j,) in c.execute("update job_outputs set state='failed' where work=%s and state='waiting' returning job", (work,)).fetchall(): _finish(c, j, "failed", error)
    return "failed"

def cancel(c, job):
    """the job stops waiting; the work stops only when nobody waits for it any more"""
    audio = c.execute("select audio from jobs where id=%s", (job,)).fetchone()[0]
    if audio: _lock(c, audio)
    _finish(c, job, "cancelled")
    for (w,) in c.execute("update job_outputs set state='cancelled' where job=%s and state='waiting' returning work", (job,)).fetchall():
        if not c.execute("select 1 from job_outputs where work=%s and state='waiting'", (w,)).fetchone():
            c.execute("update works set state='cancelled' where id=%s and state='open'", (w,)); c.execute("update dispatches set stopped=true where work=%s", (w,))
