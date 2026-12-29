// Package db connects to our own Postgres and knows which migrations this build needs.
// Migrations are applied by `server migrate`, a step of their own when deploying: the running program never changes the
// schema, and /readyz says so when the two do not fit.
package db

import (
	"cmp"
	"context"
	"embed"
	"errors"
	"fmt"
	"io/fs"
	"path"
	"slices"
	"strconv"
	"strings"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgconn"
	"github.com/jackc/pgx/v5/pgxpool"
	"github.com/jackc/pgx/v5/stdlib"
	"github.com/pressly/goose/v3"
	"github.com/pressly/goose/v3/lock"
)

//go:embed migrations/*.sql
var files embed.FS

// Limits are what the serving program keeps to. Migrations run without: one of them may take longer.
type Limits struct {
	Connections int32         // the most the pool opens; pgx's own default depends on the machine, and is 4 on a small one
	Transaction time.Duration // Postgres ends the connection of a transaction that lasts longer
	Connect     time.Duration // how long opening a connection may take; 5 s unless said otherwise
}

// Serving is how long a transaction may last: long for one that only touches the database, and short enough that one left
// open by a bug does not keep its Audio locked (docs/data-model.md, "Sending").
const Serving = 10 * time.Second

// Open prepares a pool. It does not connect yet: the backend also starts while its database is away.
// The password is asked for at every new connection, so that a replaced secret counts without a restart.
func Open(ctx context.Context, url string, password func() (string, error), limits Limits) (*pgxpool.Pool, error) {
	c, err := pgxpool.ParseConfig(url)
	if err != nil {
		return nil, fmt.Errorf("database: %w", err)
	}
	c.ConnConfig.RuntimeParams["timezone"] = "UTC"
	c.ConnConfig.Tracer = watch{}
	if limits.Transaction > 0 {
		c.ConnConfig.RuntimeParams["transaction_timeout"] = strconv.FormatInt(limits.Transaction.Milliseconds(), 10)
	}
	if limits.Connections > 0 {
		c.MaxConns = limits.Connections
	}
	// pgx would wait 2 minutes for a database that hangs, with every place in the pool, and so miss that it is back.
	c.ConnConfig.ConnectTimeout = cmp.Or(limits.Connect, 5*time.Second)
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
	// Two deployments at once: one waits for the other, looking again every second, for 5 minutes.
	one, err := lock.NewPostgresSessionLocker(lock.WithLockTimeout(1, 300))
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
	defer func() { _ = p.Close() }() // its own handle on the pool, not the pool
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

// Check asks the database a question: are all the migrations there that this build needs? Newer ones are fine. An older
// build may run on a newer schema, during a deployment and after going back (docs/deployment.md).
func Check(ctx context.Context, pool *pgxpool.Pool) error {
	names, err := fs.Glob(files, "migrations/*.sql")
	if err != nil {
		return err
	}
	rows, _ := pool.Query(ctx, `select version_id from goose_db_version where is_applied`)
	applied, err := pgx.CollectRows(rows, pgx.RowTo[int64])
	var pe *pgconn.PgError
	if errors.As(err, &pe) && pe.Code == "42P01" { // no such table: never migrated
		err = nil
	}
	if err != nil {
		return err
	}
	var missing []string
	for _, name := range names {
		version, err := goose.NumericComponent(name)
		if err != nil {
			return err
		}
		if !slices.Contains(applied, version) {
			missing = append(missing, path.Base(name))
		}
	}
	if missing != nil {
		return fmt.Errorf("migrations missing: %s: run `server migrate`", strings.Join(missing, ", "))
	}
	return nil
}
