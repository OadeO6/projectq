-- name: LockAudio :one
-- Always first: every change to an Audio's Work, Recognitions and Renderings is made under this lock (record 0010).
select * from processing.audios where id = $1 for no key update;

-- name: PreparedAudio :one
-- The Audio with this sound, new or known, locked like LockAudio. Its normalised copy is now the one just made.
insert into processing.audios (sound_hash, duration, decoder, upload, sound_key, sound_made) values ($1, $2, $3, $4, $5, statement_timestamp())
on conflict (sound_hash) do update set upload = excluded.upload, sound_key = excluded.sound_key, sound_made = excluded.sound_made
returning *;

-- name: Upload :one
select * from processing.uploads where id = $1;

-- name: UploadPrepared :exec
update processing.uploads set audio = $2, warnings = $3, track_key = $4, track_type = $5, track_bytes = $6 where id = $1;

-- name: ReusableRecognition :one
-- A person's correction, else the newest of an accepted build.
select r.id from processing.recognitions r
left join processing.engine_builds b on b.build = r.build
where r.audio = $1 and (r.made_by = 'person' or b.status = 'accepted')
order by (r.made_by = 'person') desc, r.created desc, r.id desc
limit 1;

-- name: CrashedBefore :one
-- Did the newest accepted build crash on this sound?
select exists (
  select from processing.works w
  where w.audio = $1 and w.kind = 'recognition' and w.state = 'failed' and w.error = 'engine_crashed'
    and w.build = (select b.build from processing.engine_builds b where b.status = 'accepted' order by b.created desc, b.build limit 1));

-- name: OpenWork :one
select id from processing.works where audio = $1 and kind = 'recognition' and state = 'open';

-- name: OpenWorkFor :one
-- The open Work for a sound that a result of this build may close: a replaced build's results are not reused.
select id from processing.works where audio = $1 and kind = 'recognition' and state = 'open'
  and exists (select from processing.engine_builds b where b.build = $2 and b.status = 'accepted');

-- name: InsertWork :one
insert into processing.works (audio, kind) values ($1, 'recognition') returning id;

-- name: Work :one
select * from processing.works where id = $1;

-- name: EndWork :exec
update processing.works set state = $2, error = sqlc.narg(error), build = sqlc.narg(build), ended = statement_timestamp() where id = $1 and state = 'open';

-- name: BuildSeen :exec
insert into processing.engine_builds (build) values ($1) on conflict do nothing;

-- name: BuildKnown :exec
update processing.engine_builds set engine = $2, models = $3 where build = $1 and engine is null;

-- name: HasRecognition :one
select exists (select from processing.recognitions where audio = $1 and build = $2);

-- name: InsertRecognition :exec
insert into processing.recognitions (id, audio, work, build, mode, node, key, captions) values ($1, $2, $3, $4, $5, $6, $7, $8);

-- name: Recognition :one
select * from processing.recognitions where id = $1;

-- name: Rendering :one
select * from processing.renderings where id = $1;

-- name: UsableRendering :one
-- The file there is, or the one on its way.
select id, state, key from processing.renderings where recognition = $1 and source = $2 and state in ('done', 'open')
order by (state = 'done') desc, created desc
limit 1;

-- name: InsertRendering :one
insert into processing.renderings (recognition, source) values ($1, $2) returning id;

-- name: RenderingDone :exec
update processing.renderings set state = 'done', ended = statement_timestamp(),
  renderer = $2, key = $3, bytes = $4, sha256 = $5, recitation_percent = $6, surahs = $7, review = $8
where id = $1 and state = 'open';

-- name: RenderingFailed :exec
update processing.renderings set state = 'failed', ended = statement_timestamp(), error = $2 where id = $1 and state = 'open';

-- name: RenderingJustFailed :one
select exists (select from processing.renderings
  where recognition = $1 and source = $2 and state = 'failed' and ended > statement_timestamp() - interval '1 minute');

-- name: Files :many
-- The newest file of each Source, with what a job shows of it.
select distinct on (source) source, key, recitation_percent, surahs, review from processing.renderings
where recognition = $1 and source = any(@sources::text[]) and state = 'done'
order by source, created desc;
