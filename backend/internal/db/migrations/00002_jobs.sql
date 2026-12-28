-- +goose Up
-- The tables of docs/data-model.md, which says what each is for and which rules hold between them.
-- Durations are whole milliseconds. A state is a text with a check, so that adding one is a small change.
-- Times are clock_timestamp(), not now(): that is when a transaction began, and it may have waited for a lock since. Rows
-- made one after the other under a lock must also say so.

create table processing.engine_builds (
  build   text primary key,
  engine  text,                       -- both known from its first result
  models  text,
  status  text not null default 'accepted' check (status in ('accepted', 'replaced')),
  created timestamptz not null default clock_timestamp()
);

create table processing.audios (
  id         uuid primary key default uuidv7(),
  sound_hash text not null unique,
  duration   bigint not null check (duration >= 0),
  decoder    text not null,           -- what decoded it: another one may give another sound of the same file
  upload     uuid not null,           -- the last one it was prepared from, for when its copy is gone
  sound_key  text not null,           -- the normalised copy, a working file: storage removes it after some days (docs/storage.md)
  sound_made timestamptz not null,
  created    timestamptz not null default clock_timestamp()
);

create table processing.uploads (
  id          uuid primary key default uuidv7(),
  key         text not null unique,
  bytes       bigint not null check (bytes > 0),
  type        text not null,
  name        text,                   -- as the user knows it
  audio       uuid references processing.audios, -- the first it gave
  warnings    text[] not null default '{}',
  track_key   text unique,            -- a video's own sound (R29)
  track_type  text,
  track_bytes bigint,
  created     timestamptz not null default clock_timestamp(),
  check (num_nonnulls(track_key, track_type, track_bytes) in (0, 3))
);
alter table processing.audios add foreign key (upload) references processing.uploads;

create table processing.jobs (
  id               uuid primary key default uuidv7(),
  product          text not null,
  idempotency_key  text not null,
  reference        text,              -- the caller's own name for it
  on_behalf_of     text,              -- the user behind it: any stable text
  mode             text not null check (mode in ('cpu', 'gpu')),
  allow_other_mode boolean not null,
  priority         smallint not null check (priority between 1 and 3), -- background, normal, waiting
  force            boolean not null,
  asked_audio      uuid references processing.audios, -- what it named instead of sending a file
  upload           uuid references processing.uploads,
  audio            uuid references processing.audios, -- known once the file was checked
  state            text not null check (state in ('waiting_for_upload', 'checking', 'queued', 'recognising', 'finishing',
                                                  'completed', 'failed', 'cancelled', 'expired')),
  since            timestamptz not null default clock_timestamp(),
  error            text,              -- the code a caller sees
  retryable        boolean,
  created          timestamptz not null default clock_timestamp(),
  uploaded         timestamptz,
  queued           timestamptz,
  started          timestamptz,
  ended            timestamptz,
  unique (product, idempotency_key),
  check ((ended is not null) = (state in ('completed', 'failed', 'cancelled', 'expired'))),
  check ((state = 'failed') = (error is not null and retryable is not null))
);

-- One piece of processing, on which any number of jobs may wait.
create table processing.works (
  id      uuid primary key default uuidv7(),
  audio   uuid not null references processing.audios,
  kind    text not null check (kind in ('recognition')),
  state   text not null default 'open' check (state in ('open', 'done', 'failed', 'cancelled')),
  error   text,
  build   text references processing.engine_builds, -- the one it failed on
  created timestamptz not null default clock_timestamp(),
  ended   timestamptz,
  check ((state = 'open') = (ended is null)),
  check ((state = 'failed') = (error is not null))
);
create unique index one_open_work on processing.works (audio, kind) where state = 'open';
create index on processing.works (audio) where state = 'failed';

create table processing.recognitions (
  id      uuid primary key,           -- made before the row: the file is stored first, under this id
  audio   uuid not null references processing.audios,
  made_by text not null default 'engine' check (made_by in ('engine', 'person')),
  work    uuid references processing.works,
  build   text references processing.engine_builds,
  mode    text check (mode in ('cpu', 'gpu')),
  node    text,
  key     text not null unique,
  created timestamptz not null default clock_timestamp(),
  check (made_by = 'person' or num_nulls(work, build, mode, node) = 0)
);
create index on processing.recognitions (audio);

-- A caption file: one Recognition in one Source. The row is there from the moment the file is wanted.
create table processing.renderings (
  id                 uuid primary key default uuidv7(),
  recognition        uuid not null references processing.recognitions,
  source             text not null,
  state              text not null default 'open' check (state in ('open', 'done', 'failed')),
  error              text,
  renderer           text,            -- this and what follows: once it is done
  key                text unique,
  bytes              bigint,
  sha256             text,
  recitation_percent double precision,
  surahs             jsonb,
  review             jsonb,
  created            timestamptz not null default clock_timestamp(),
  ended              timestamptz,
  check ((state = 'open') = (ended is null)),
  check ((state = 'failed') = (error is not null)),
  check (num_nonnulls(renderer, key, bytes, sha256, recitation_percent, surahs, review) = case state when 'done' then 7 else 0 end)
);
create unique index one_open_rendering on processing.renderings (recognition, source) where state = 'open';
create index on processing.renderings (recognition, source);

-- What a job asked for. A job completes when all of them have.
create table processing.job_outputs (
  job         uuid not null references processing.jobs,
  kind        text not null check (kind in ('captions')),
  sources     text[] not null check (cardinality(sources) > 0),
  -- pending: its Audio is not known yet; waiting: on Work; rendering: on Renderings.
  state       text not null default 'pending' check (state in ('pending', 'waiting', 'rendering', 'completed', 'failed', 'cancelled')),
  work        uuid references processing.works,
  recognition uuid references processing.recognitions,
  primary key (job, kind),
  check (state <> 'waiting' or work is not null),
  check (state not in ('rendering', 'completed') or recognition is not null)
);
create index on processing.job_outputs (work) where state = 'waiting';
create index on processing.job_outputs (recognition) where state = 'rendering';

-- One sending of a step to Hatchet, and its outbox row. For exactly one of: a job's upload, a Work, a Rendering.
create table processing.dispatches (
  id            uuid primary key default uuidv7(),
  job           uuid references processing.jobs,
  work          uuid references processing.works,
  rendering     uuid references processing.renderings,
  mode          text check (mode in ('cpu', 'gpu')),
  priority      smallint not null check (priority between 1 and 3),
  before        int not null default 0, -- how many were sent for the same thing before it, because they were lost
  due           timestamptz not null default clock_timestamp(),
  failed_starts int not null default 0,
  last_failed   timestamptz,
  run           text,                 -- Hatchet's id: it was sent
  sent          timestamptz,
  stopped       timestamptz,          -- nothing more is to be done with it
  cancel        boolean not null default false, -- its run is still to be cancelled in Hatchet
  traceparent   text,
  created       timestamptz not null default clock_timestamp(),
  check (num_nonnulls(job, work, rendering) = 1),
  check ((work is null) = (mode is null)),
  check ((run is null) = (sent is null)),
  check (not cancel or (stopped is not null and run is not null))
);
create index on processing.dispatches (job) where job is not null;
create index on processing.dispatches (work) where work is not null;
create index on processing.dispatches (rendering) where rendering is not null;

-- One try at a Dispatch on a node.
create table processing.attempts (
  id       uuid primary key default uuidv7(),
  dispatch uuid not null references processing.dispatches,
  key      uuid not null,             -- the worker's own: the same again is the same Attempt
  node     text not null,
  build    text not null,
  started  timestamptz not null default clock_timestamp(),
  heard    timestamptz not null default clock_timestamp(),
  n        bigint not null default 0, -- its last report
  stage    text,
  part     double precision,
  ended    timestamptz,
  outcome  text check (outcome in ('accepted', 'late', 'kept')), -- what it was told, and is told again
  error    text,                      -- it ended with a failure
  retryable boolean,                  -- which another try could mend, or not
  unique (dispatch, key),
  check ((ended is null) = (outcome is null)),
  check (error is null or ended is not null),
  check ((error is null) = (retryable is null))
);

-- What happened, and when. Only appended. A job's end is the notice to its caller, written with the change itself.
create table processing.events (
  id      uuid primary key default uuidv7(),
  job     uuid references processing.jobs,
  attempt uuid references processing.attempts,
  stage   text not null,
  at      timestamptz not null default clock_timestamp(), -- when it happened, by the clock of whoever says so
  heard   timestamptz not null default clock_timestamp(),
  info    jsonb,
  check (num_nonnulls(job, attempt) = 1)
);
create index on processing.events (job) where job is not null;
create index on processing.events (attempt) where attempt is not null;

-- +goose Down
drop table processing.events, processing.attempts, processing.dispatches, processing.job_outputs, processing.renderings,
  processing.recognitions, processing.works, processing.jobs, processing.uploads, processing.audios, processing.engine_builds;
