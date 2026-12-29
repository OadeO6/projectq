-- name: InsertDispatch :exec
insert into processing.dispatches (job, work, rendering, mode, priority, traceparent) values ($1, $2, $3, $4, $5, $6);

-- name: Dispatch :one
select * from processing.dispatches where id = $1;

-- name: CopiesUnderWay :many
-- The Dispatches of one thing that are not stopped, and whether a node is at work on each: heard of within so many seconds.
select d.id, d.mode, d.priority, exists (
  select from processing.attempts a where a.dispatch = d.id and a.ended is null and a.heard > statement_timestamp() - make_interval(secs => @silence::float8)) as at_work
from processing.dispatches d
where d.stopped is null and (d.job = sqlc.narg(job) or d.work = sqlc.narg(work) or d.rendering = sqlc.narg(rendering));

-- name: StopDispatches :one
-- What they were for has ended. A run that was started is to be cancelled in Hatchet, except the one that brought the end.
-- Is there one to cancel?
with stopped as (
  update processing.dispatches set stopped = statement_timestamp(), cancel = (run is not null and id is distinct from sqlc.narg(by))
  where stopped is null and (job = sqlc.narg(job) or work = sqlc.narg(work) or rendering = sqlc.narg(rendering))
  returning cancel)
select coalesce(bool_or(cancel), false)::boolean from stopped;

-- name: StopThese :exec
update processing.dispatches set stopped = statement_timestamp(), cancel = (run is not null)
where stopped is null and id = any(@ids::uuid[]);

-- name: StopQuietly :exec
-- Its run is over, or was never there: nothing is to be cancelled.
update processing.dispatches set stopped = statement_timestamp() where id = $1 and stopped is null;

-- name: InsertAttempt :one
insert into processing.attempts (dispatch, key, node, build) values ($1, $2, $3, $4) returning *;

-- name: AttemptByKey :one
select * from processing.attempts where dispatch = $1 and key = $2;

-- name: Attempt :one
select * from processing.attempts where id = $1;

-- name: LockAttempt :one
select * from processing.attempts where id = $1 for no key update;

-- name: AttemptHeard :exec
update processing.attempts set heard = statement_timestamp(), n = $2, stage = $3, part = $4 where id = $1;

-- name: AttemptEnded :exec
update processing.attempts set heard = statement_timestamp(), ended = statement_timestamp(), outcome = $2, error = $3, retryable = $4
where id = $1;

-- name: Wanted :one
-- Does somebody still wait for what this Dispatch is for?
select coalesce(j.state = 'checking', w.state = 'open', r.state = 'open')::boolean
from processing.dispatches d
left join processing.jobs j on j.id = d.job
left join processing.works w on w.id = d.work
left join processing.renderings r on r.id = d.rendering
where d.id = $1;

-- name: AttemptAbout :one
-- Whose it is and what it is for.
select a.node, (a.ended is not null)::boolean as over, d.job, d.work, d.rendering
from processing.attempts a join processing.dispatches d on d.id = a.dispatch where a.id = $1;
