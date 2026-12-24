-- +goose Up
-- Every id is a uuidv7 made by the database (docs/data-model.md). A server older than Postgres 18 cannot make them:
-- fail here, before anything is stored.
select uuidv7();
-- Each module of the backend keeps its tables in a schema of its own (decision 0015).
create schema processing;

-- +goose Down
drop schema processing;
