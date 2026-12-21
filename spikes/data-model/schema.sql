-- The core of the data model, as tested by test.py. Explained in ../../docs/data-model.md. Postgres 18 (uuidv7).
create table engine_builds(build text primary key, version text not null, status text not null default 'accepted' check (status in ('accepted','replaced')));
create table audios(id uuid primary key default uuidv7(), sound_hash text not null unique, seconds real, created timestamptz not null default now());

create table works(                      -- one piece of processing that any number of jobs wait on
  id uuid primary key default uuidv7(), audio uuid not null references audios, kind text not null, build text not null references engine_builds,
  mode text not null, priority int not null, state text not null default 'open' check (state in ('open','done','failed','cancelled')), error text, created timestamptz not null default now());
create unique index one_open_work on works(audio, kind) where state = 'open';

create table dispatches(                 -- one sending of a work to the orchestrator; a work can have several
  id uuid primary key default uuidv7(), work uuid not null references works, mode text not null, priority int not null, run_id text, stopped boolean not null default false);

create table recognitions(
  id uuid primary key default uuidv7(), audio uuid not null references audios, work uuid unique references works, build text references engine_builds,
  made_by text not null default 'engine' check (made_by in ('engine','person')), mode text, node text, body jsonb, created timestamptz not null default now());

create table jobs(id uuid primary key default uuidv7(), product text not null, idempotency_key text not null, mode text not null, priority int not null,
  force boolean not null default false, audio uuid references audios, state text not null default 'checking', error text, unique(product, idempotency_key));
create table job_outputs(job uuid references jobs, kind text, work uuid references works, recognition uuid references recognitions, state text not null default 'waiting', primary key(job, kind));
create index on job_outputs(work);
create table events(n bigserial primary key, job uuid, work uuid, stage text not null, at timestamptz not null default now(), info jsonb);
