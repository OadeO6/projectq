// Package dbtest gives a test a database of its own on the local Postgres, removed afterwards.
package dbtest

import (
	"context"
	"crypto/rand"
	"errors"
	"io"
	"net/url"
	"os"
	"strings"
	"testing"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgconn"
	"github.com/jackc/pgx/v5/pgxpool"

	"projectq/backend/internal/db"
)

// patient: on a starved machine opening a connection took longer than the program's 5 s, and transactions longer than its
// 10 s, with nothing broken. Then callers and workers say the same again; most tests say it once, and are about what comes
// after it. What the program's own limits do is in internal/db's tests, and cmd/server's run the program with them.
const patient = 2 * time.Minute

// Empty is a new database without any migration.
func Empty(t *testing.T) *pgxpool.Pool {
	t.Helper()
	pool, _ := empty(t)
	return pool
}

// empty also opens the new database once more, with limits of the caller's choice.
func empty(t *testing.T) (pool *pgxpool.Pool, open func(db.Limits) *pgxpool.Pool) {
	t.Helper()
	base := os.Getenv("TEST_DATABASE_URL")
	if base == "" {
		t.Fatal("this test needs the local Postgres: run `make up`, then `make check` or `make go`")
	}
	ctx := context.Background()
	admin, err := pgx.Connect(ctx, base)
	if err != nil {
		t.Fatalf("the local Postgres does not answer (make up): %v", err)
	}
	name := "test_" + strings.ToLower(rand.Text())
	if _, err := admin.Exec(ctx, "create database "+pgx.Identifier{name}.Sanitize()); err != nil {
		t.Fatal(err)
	}
	// It is thrown away: no commit has to reach the disk. Locks and what a transaction sees are not touched by this.
	if _, err := admin.Exec(ctx, "alter database "+pgx.Identifier{name}.Sanitize()+" set synchronous_commit = off"); err != nil {
		t.Fatal(err)
	}
	u, err := url.Parse(base)
	if err != nil {
		t.Fatal(err)
	}
	u.Path = name
	secret, _ := u.User.Password()
	open = func(l db.Limits) *pgxpool.Pool {
		t.Helper()
		pool, err := db.Open(ctx, u.String(), func() (string, error) { return secret, nil }, l)
		if err != nil {
			t.Fatal(err)
		}
		return pool
	}
	pool = open(db.Limits{Connections: 20, Transaction: patient, Connect: patient})
	t.Cleanup(func() {
		pool.Close()
		if _, err := admin.Exec(ctx, "drop database "+pgx.Identifier{name}.Sanitize()+" with (force)"); err != nil {
			t.Errorf("a test database stays behind: %v", err)
		}
		_ = admin.Close(ctx)
	})
	return pool, open
}

// Password is the one of the local Postgres, for a test that starts the program itself.
func Password(t *testing.T) string {
	t.Helper()
	u, err := url.Parse(os.Getenv("TEST_DATABASE_URL"))
	if err != nil {
		t.Fatal(err)
	}
	p, _ := u.User.Password()
	return p
}

// New is a new database with every migration applied.
func New(t *testing.T) *pgxpool.Pool {
	t.Helper()
	pool, open := empty(t)
	migrating := open(db.Limits{Connect: patient}) // as `server migrate` does: on a busy machine a migration may take longer than serving may
	defer migrating.Close()
	if _, err := db.Migrate(context.Background(), migrating); err != nil {
		t.Fatal(err)
	}
	return pool
}

// Cut: there was no answer, so nobody knows whether it was done. On a machine that is short of processor time that happens
// with nothing broken, and whoever has something to say says it again.
func Cut(err error) bool {
	var said *pgconn.PgError
	if errors.As(err, &said) {
		return said.Code == "25P04" || strings.HasPrefix(said.Code, "57P") // transaction_timeout; the server ends or begins
	}
	var never *pgconn.ConnectError
	return errors.As(err, &never) || errors.Is(err, io.ErrUnexpectedEOF) || pgconn.Timeout(err)
}
