-- +goose Up
-- What the sender and the reconciler look for (docs/data-model.md, "Sending"): a few rows among all that were ever sent.
create index dispatches_to_send on processing.dispatches (due) where run is null and stopped is null;
create index dispatches_under_way on processing.dispatches (id) where run is not null and stopped is null;
create index dispatches_to_cancel on processing.dispatches (id) where cancel;
create index on processing.dispatches (sent);
create index jobs_open on processing.jobs (state) where ended is null; -- for /metrics

-- +goose Down
drop index processing.dispatches_to_send, processing.dispatches_under_way, processing.dispatches_to_cancel, processing.dispatches_sent_idx,
  processing.jobs_open;
