-- name: Wake :exec
-- Said in the transaction that stores a Dispatch, or stops one that has a run. Postgres passes it on when that commits.
select pg_notify('processing_dispatches', '');

-- name: ToSend :many
-- One whose start failed goes behind the others: it must not hold them up.
select d.id, d.mode, d.priority, d.traceparent, d.job, j.upload, d.work, w.audio, d.rendering, r.recognition, r.source
from processing.dispatches d
left join processing.jobs j on j.id = d.job
left join processing.works w on w.id = d.work
left join processing.renderings r on r.id = d.rendering
where d.run is null and d.stopped is null and d.due <= statement_timestamp()
order by d.last_failed nulls first, d.priority desc, d.due, d.id
limit $1;

-- name: Sent :execrows
-- One that was stopped while its start was under way has a run after all, and that run is not wanted.
update processing.dispatches set run = $2, sent = statement_timestamp(), cancel = (stopped is not null) where id = $1 and run is null;

-- name: OthersWentOut :one
-- Since this one last failed to start.
select coalesce((select max(sent) from processing.dispatches) > d.last_failed, false)::boolean from processing.dispatches d where d.id = $1;

-- name: StartFailed :one
update processing.dispatches set last_failed = statement_timestamp(),
  failed_starts = failed_starts + case when @its_own_fault::boolean
    and (@answered::boolean or created < statement_timestamp() - interval '1 hour') then 1 else 0 end,
  due = case when @its_own_fault::boolean then statement_timestamp() + interval '1 minute' else due end
where id = @id
returning failed_starts;

-- name: ToCancel :many
select id, run::text from processing.dispatches where cancel order by id limit $1;

-- name: CancelAsked :exec
update processing.dispatches set cancel = false where id = any(@ids::uuid[]);

-- name: UnderWay :many
-- Those that Hatchet has had for 30 s: right after a start it does not report the run yet.
select id, run::text, sent from processing.dispatches
where run is not null and stopped is null and sent < statement_timestamp() - interval '30 seconds' and id > $1
order by id
limit $2;

-- name: AtWork :one
-- Is a node working on what this Dispatch is for? On this one, or on one that was replaced because its node was silent, and
-- the node is back. silence: seconds. deaf: no report could reach us, so silence says nothing.
select exists (
  select from processing.attempts a join processing.dispatches d on d.id = a.dispatch
  where a.ended is null and (@deaf::boolean or a.heard > statement_timestamp() - make_interval(secs => @silence::float8))
    and (d.id = @id or d.stopped is not null
      and (d.job = sqlc.narg(job) or d.work = sqlc.narg(work) or d.rendering = sqlc.narg(rendering))));

-- name: LastFailure :one
-- The last at the same thing, on whichever Dispatch. One that was told to stop is none.
select a.* from processing.attempts a join processing.dispatches d on d.id = a.dispatch
where a.error <> 'cancelled' and (d.job = sqlc.narg(job) or d.work = sqlc.narg(work) or d.rendering = sqlc.narg(rendering))
order by a.ended desc, a.id desc limit 1;

-- name: SendAgain :exec
insert into processing.dispatches (job, work, rendering, mode, priority, traceparent, before, due)
select d.job, d.work, d.rendering, d.mode, d.priority, d.traceparent, d.before + 1, statement_timestamp() + make_interval(secs => @seconds::float8)
from processing.dispatches d where d.id = @id;

-- name: OldestToSend :one
-- For how many seconds the oldest Dispatch that is to be sent has waited for it, 0 when there is none. One whose start has
-- failed counts from when it was made, also between two tries: each failure moves due on, and it would never look late.
select coalesce(extract(epoch from statement_timestamp() - min(case when last_failed is null then due else least(due, created) end)), 0)::float8
from processing.dispatches
where run is null and stopped is null and (due <= statement_timestamp() or last_failed is not null);

-- name: OpenJobs :many
select state, count(*) from processing.jobs where ended is null group by state;
