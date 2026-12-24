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
// commits when f succeeds and rolls back when it fails or panics. bind turns the transaction into the module's queries;
// for sqlc's that is `func(tx db.DBTX) *queries.Queries { return queries.New(tx) }`.
//
// On a deadlock or a serialization failure everything f did is undone and f runs again, so f must do nothing that a
// rollback cannot undo: whatever leaves the database is a row, delivered after the commit.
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
	tx, err := pool.Begin(ctx)
	if err != nil {
		return out, fmt.Errorf("begin: %w", err)
	}
	// After a commit this does nothing. It runs even when ctx has ended, so that no lock outlives its request.
	defer func() { _ = tx.Rollback(context.WithoutCancel(ctx)) }()
	if out, err = f(bind(tx)); err != nil {
		return out, err
	}
	if err = tx.Commit(ctx); err != nil {
		return out, fmt.Errorf("commit: %w", err)
	}
	return out, nil
}

// conflict: Postgres ended this transaction only because of another one, so the same again can succeed.
func conflict(err error) bool {
	var pe *pgconn.PgError
	return errors.As(err, &pe) && (pe.Code == "40P01" || pe.Code == "40001") // deadlock_detected, serialization_failure
}
