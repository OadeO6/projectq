package db

import (
	"context"
	"errors"
	"fmt"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgconn"
)

// DBTX runs statements and cannot commit. It is the interface sqlc generates for its query functions: they receive the
// transaction as one of these, so that only InTx ends it.
type DBTX interface {
	Exec(context.Context, string, ...any) (pgconn.CommandTag, error)
	Query(context.Context, string, ...any) (pgx.Rows, error)
	QueryRow(context.Context, string, ...any) pgx.Row
}

// Beginner is what InTx needs of a pool.
type Beginner interface {
	Begin(context.Context) (pgx.Tx, error)
}

// tries is one, and two more when Postgres stopped the transaction for another's sake.
const tries = 3

// InTx is the unit of work (docs/code-structure.md, "Database work, by pattern name"). It begins a transaction, runs f,
// commits when f succeeds and rolls back when it fails, panics, or when ctx ends before the commit. bind turns the transaction into the module's queries;
// for sqlc's that is `func(tx db.DBTX) *queries.Queries { return queries.New(tx) }`.
//
// On a deadlock or a serialization failure, or when f returns ErrAgain, everything f did is undone and f runs again, so f
// must do nothing that a rollback cannot undo: whatever leaves the database is a row, delivered after the commit.
func InTx[Q, T any](ctx context.Context, pool Beginner, bind func(DBTX) Q, f func(Q) (T, error)) (T, error) {
	var (
		out T
		err error
	)
	for try := 1; ; try++ {
		out, err = once(ctx, pool, bind, f)
		if err == nil {
			return out, nil
		}
		if !conflict(err) || try == tries {
			break
		}
		// The other transaction needs a moment to finish; the wait is short and grows.
		select {
		case <-time.After(time.Duration(try) * 10 * time.Millisecond):
		case <-ctx.Done():
			return *new(T), errors.Join(ctx.Err(), err)
		}
	}
	return *new(T), err
}

func once[Q, T any](ctx context.Context, pool Beginner, bind func(DBTX) Q, f func(Q) (T, error)) (out T, err error) {
	defer func() { count(ctx, err) }()
	tx, err := pool.Begin(ctx)
	if err != nil {
		return out, fmt.Errorf("begin: %w", err)
	}
	// The end of a transaction does not depend on ctx: no lock may outlive its request, and a caller that leaves during the
	// commit must not make us report a failure for what was stored. But it does not wait for a dead network either.
	ending := func(end func(context.Context) error) error {
		ctx, cancel := context.WithTimeout(context.WithoutCancel(ctx), endLimit)
		defer cancel()
		return end(ctx)
	}
	defer func() { _ = ending(tx.Rollback) }() // after a commit this does nothing
	if out, err = f(bind(tx)); err != nil {
		return out, err
	}
	if err = ctx.Err(); err != nil {
		return out, err
	}
	if err = ending(tx.Commit); err != nil {
		return out, fmt.Errorf("commit: %w", err)
	}
	return out, nil
}

const endLimit = 5 * time.Second

// count notes a transaction that one of our own time limits ended, or that never got a connection. On a machine that is
// short of processor time that happens with nothing broken (docs/operations.md, "Our time limits"). It is always safe:
// nothing was done, or it was done and saying it again finds it. But it must be seen.
func count(ctx context.Context, err error) {
	var never *pgconn.ConnectError
	switch {
	case err == nil || ctx.Err() != nil: // whoever asked has left: that is no limit of ours
	case code(err) == "25P04":
		failed.WithLabelValues("too_long").Inc()
	case errors.As(err, &never):
		failed.WithLabelValues("no_connection").Inc()
	}
}

// ErrAgain is what f returns when another transaction was faster in a way that f only understands by starting over.
var ErrAgain = errors.New("another transaction was faster")

// conflict: this transaction ended only because of another one, so the same again can succeed.
func conflict(err error) bool {
	return errors.Is(err, ErrAgain) || code(err) == "40P01" || code(err) == "40001" // deadlock_detected, serialization_failure
}

// Taken reports whether a row was refused because another one has the same unique value.
func Taken(err error) bool { return code(err) == "23505" }

func code(err error) string {
	var pe *pgconn.PgError
	if errors.As(err, &pe) {
		return pe.Code
	}
	return ""
}
