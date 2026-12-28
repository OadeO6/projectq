-- Times: statement_timestamp(), not now(). now() is when the transaction began, and it may have waited for a lock since.

-- name: NewID :one
select uuidv7()::uuid;

-- name: InsertUpload :exec
insert into processing.uploads (id, key, bytes, type, name) values ($1, $2, $3, $4, $5);

-- name: InsertJob :one
insert into processing.jobs (product, idempotency_key, reference, on_behalf_of, mode, allow_other_mode, priority, force, asked_audio, upload, state)
values ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11)
returning *;

-- name: InsertOutput :exec
insert into processing.job_outputs (job, kind, sources) values ($1, 'captions', $2);

-- name: JobByKey :one
select sqlc.embed(j), o.sources, u.bytes, u.type, u.name
from processing.jobs j
join processing.job_outputs o on o.job = j.id and o.kind = 'captions'
left join processing.uploads u on u.id = j.upload
where j.product = $1 and j.idempotency_key = $2;

-- name: JobAudio :one
select audio from processing.jobs where id = $1;

-- name: JobUpload :one
select upload from processing.jobs where id = $1;

-- name: LockJob :one
select * from processing.jobs where id = $1 for no key update;

-- name: UploadArrived :exec
update processing.uploads set tag = @tag::text where id = @id;

-- name: JobUploaded :exec
update processing.jobs set state = 'checking', since = statement_timestamp(), uploaded = statement_timestamp() where id = $1;

-- name: CheckAgain :exec
-- It named an Audio whose sound is gone: the upload that came from is prepared once more.
update processing.jobs set upload = $2 where id = $1;

-- name: JobKnows :exec
update processing.jobs set audio = $2 where id = $1;

-- name: JobQueued :exec
update processing.jobs set queued = statement_timestamp(), since = statement_timestamp(),
  state = case when @at_work::boolean then 'recognising' else 'queued' end,
  started = case when @at_work::boolean then statement_timestamp() end
where id = @id;

-- name: JobsStarted :exec
update processing.jobs j set state = 'recognising', since = statement_timestamp(), started = statement_timestamp()
from processing.job_outputs o
where o.work = $1 and o.state = 'waiting' and j.id = o.job and j.state = 'queued';

-- name: JobsFinishing :exec
update processing.jobs set state = 'finishing', since = statement_timestamp() where id = any(@jobs::uuid[]) and ended is null;

-- name: JobsCompleted :exec
-- Those of the given jobs that have everything they asked for. The event is the notice to the caller.
with done as (
  update processing.jobs j set state = 'completed', since = statement_timestamp(), ended = statement_timestamp()
  where j.id = any(@jobs::uuid[]) and j.ended is null
    and not exists (select from processing.job_outputs o where o.job = j.id and o.state <> 'completed')
  returning j.id
)
insert into processing.events (job, stage) select d.id, 'completed' from done d;

-- name: JobsFailed :exec
with ended as (
  update processing.jobs j set state = 'failed', since = statement_timestamp(), ended = statement_timestamp(), error = @error::text, retryable = @retryable::boolean
  where j.id = any(@jobs::uuid[]) and j.ended is null
  returning j.id
)
insert into processing.events (job, stage, info) select e.id, 'failed', @info from ended e;

-- name: JobStopped :exec
-- Cancelled or expired.
with ended as (
  update processing.jobs j set state = @state::text, since = statement_timestamp(), ended = statement_timestamp()
  where j.id = @id and j.ended is null
  returning j.id
)
insert into processing.events (job, stage) select e.id, @state::text from ended e;

-- name: OutputWaits :exec
update processing.job_outputs set state = 'waiting', work = $2 where job = $1 and state = 'pending';

-- name: OutputRecognized :one
update processing.job_outputs set state = 'rendering', recognition = $2 where job = $1 and state = 'pending' returning sources;

-- name: OutputsRecognized :many
update processing.job_outputs o set state = 'rendering', recognition = $2
from processing.jobs j
where o.work = $1 and o.state = 'waiting' and j.id = o.job
returning o.job, o.sources, j.priority;

-- name: OutputsRendered :many
-- A captions output is complete when each of its Sources has a file.
update processing.job_outputs o set state = 'completed'
where o.recognition = $1 and o.state = 'rendering' and not exists (
  select from unnest(o.sources) as s(source) where not exists (
    select from processing.renderings r where r.recognition = o.recognition and r.source = s.source and r.state = 'done'))
returning o.job;

-- name: OutputsWithoutWork :many
update processing.job_outputs set state = 'failed' where work = $1 and state = 'waiting' returning job;

-- name: OutputsWithoutRendering :many
update processing.job_outputs set state = 'failed'
where recognition = $1 and state = 'rendering' and @source::text = any(sources)
returning job;

-- name: OutputEnds :one
update processing.job_outputs set state = $2 where job = $1 and state in ('pending', 'waiting', 'rendering') returning work;

-- name: SomebodyWaits :one
select exists (select from processing.job_outputs where work = $1 and state = 'waiting');

-- name: InsertEvent :exec
insert into processing.events (job, attempt, stage, at, info)
values (sqlc.narg(job), sqlc.narg(attempt), @stage, coalesce(sqlc.narg(at)::timestamptz, statement_timestamp()), sqlc.narg(info));

-- name: JobView :one
-- A job as its caller sees it.
select sqlc.embed(j), o.state as output, o.sources, o.work, o.recognition,
  u.key as upload_key, u.bytes as upload_bytes, u.type as upload_type, coalesce(case when j.asked_audio is null then u.warnings end, '{}')::text[] as warnings, -- else the file was another's
  r.build, r.mode as made_on, r.captions, b.engine
from processing.jobs j
join processing.job_outputs o on o.job = j.id and o.kind = 'captions'
left join processing.uploads u on u.id = j.upload
left join processing.recognitions r on r.id = o.recognition
left join processing.engine_builds b on b.build = r.build
where j.id = $1 and j.product = $2;

-- name: JobState :one
select state, since from processing.jobs where id = $1;

-- name: JobsWithoutFile :many
-- Those that wait for their file. The oldest first: they are the next to expire.
select j.id, u.key, u.bytes, u.type, extract(epoch from statement_timestamp() - j.created)::float8 as age
from processing.jobs j join processing.uploads u on u.id = j.upload
where j.ended is null and j.state = 'waiting_for_upload' and j.created < statement_timestamp() - make_interval(secs => @older_than::float8)
  and j.id > @after
order by j.id
limit @most;

-- name: EventsAfter :many
-- How a caller's jobs ended, in the order of the transactions that ended them. One that is still open may store an event
-- with a lower number than those we see: nothing is shown until all before it are over, or a reader would pass it by.
select e.id, e.stage, e.at, e.job, j.reference, e.tx::text as tx
from processing.events e join processing.jobs j on j.id = e.job
where e.stage in ('completed', 'failed', 'cancelled', 'expired') and j.product = @product
  and (e.tx, e.id) > (@tx::text::xid8, @id::uuid) and e.tx < pg_snapshot_xmin(pg_current_snapshot())
order by e.tx, e.id
limit @most;
