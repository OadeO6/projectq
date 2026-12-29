-- +goose Up
-- What storage called the content of an upload when we were told that it is there. Its address may be written again within
-- the hour, and the file is read again months later: it must still be the same one (docs/storage.md, "Who may do what").
alter table processing.uploads add column tag text;

-- +goose Down
alter table processing.uploads drop column tag;
