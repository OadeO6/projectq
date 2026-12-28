-- +goose Up
-- How many captions a Recognition has. None is an ordinary answer, and the job says so (docs/api.md, "States").
alter table processing.recognitions add column captions int not null;

-- Events are read in the order of their transactions (docs/data-model.md, "Reading events in order"): one that commits
-- later may have a lower id.
alter table processing.events add column tx xid8 not null default pg_current_xact_id();
create index events_for_callers on processing.events (tx, id)
  where job is not null and stage in ('completed', 'failed', 'cancelled', 'expired');

-- +goose Down
drop index processing.events_for_callers;
alter table processing.events drop column tx;
alter table processing.recognitions drop column captions;
