// Package db connects to our own Postgres and knows which migrations this build needs.
// Migrations are applied by `server migrate`, a step of their own when deploying: the running program never changes the
// schema, and /readyz says so when the two do not fit.
package db

import (
	"context"
	"embed"
	"errors"
	"fmt"
	"io/fs"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgconn"
	"github.com/jackc/pgx/v5/pgxpool"
	"github.com/jackc/pgx/v5/stdlib"
	"github.com/pressly/goose/v3"
	"github.com/pressly/goose/v3/lock"
)

//go:embed migrations/*.sql
var files embed.FS

// Open prepares a pool. It does not connect yet: the backend also starts while its database is away.
// The password is asked for at every new connection, so that a replaced secret counts without a restart.
func Open(ctx context.Context, url string, password func() (string, error)) (*pgxpool.Pool, error) {
	c, err := pgxpool.ParseConfig(url)
	if err != nil {
		return nil, fmt.Errorf("database: %w", err)
	}
	c.ConnConfig.RuntimeParams["timezone"] = "UTC"
	c.BeforeConnect = func(_ context.Context, cc *pgx.ConnConfig) error {
		secret, err := password()
		cc.Password = secret
		return err
	}
	return pgxpool.NewWithConfig(ctx, c)
}

func provider(pool *pgxpool.Pool) (*goose.Provider, error) {
	sub, err := fs.Sub(files, "migrations")
	if err != nil {
		return nil, err
	}
	one, err := lock.NewPostgresSessionLocker() // two deployments at once: one waits for the other
	if err != nil {
		return nil, err
	}
	return goose.NewProvider(goose.DialectPostgres, stdlib.OpenDBFromPool(pool), sub, goose.WithSessionLocker(one))
}

// Migrate applies what is missing, in order, and returns the names of the files it applied.
func Migrate(ctx context.Context, pool *pgxpool.Pool) ([]string, error) {
	p, err := provider(pool)
	if err != nil {
		return nil, err
	}
	done, err := p.Up(ctx)
	if err != nil {
		return nil, fmt.Errorf("migrate: %w", err)
	}
	names := make([]string, len(done))
	for i, r := range done {
		names[i] = r.Source.Path
	}
	return names, nil
}

// Expected is the number of the newest migration in this build.
func Expected() (int64, error) {
	names, err := fs.Glob(files, "migrations/*.sql")
	if err != nil || len(names) == 0 {
		return 0, errors.Join(errors.New("no migrations in this build"), err)
	}
	return goose.NumericComponent(names[len(names)-1]) // Glob sorts, and the numbers have a fixed width
}

// Check asks the database a question and compares its migrations with this build's.
func Check(ctx context.Context, pool *pgxpool.Pool) error {
	want, err := Expected()
	if err != nil {
		return err
	}
	var have int64
	err = pool.QueryRow(ctx, `select coalesce(max(version_id), 0) from goose_db_version where is_applied`).Scan(&have)
	var pe *pgconn.PgError
	if errors.As(err, &pe) && pe.Code == "42P01" { // no such table: never migrated
		have, err = 0, nil
	}
	if err != nil {
		return err
	}
	if have != want {
		return fmt.Errorf("its migrations are at %d and this build expects %d: run `server migrate` of the build in use", have, want)
	}
	return nil
}
