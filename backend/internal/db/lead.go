package db

import (
	"context"
	"errors"
	"log/slog"
	"maps"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"
)

// Loop is work that one copy of the backend does at a time, across however many are running (decision 0015). The copy that
// holds the loop's lock in Postgres does it; when that copy stops, or its connection breaks, another takes over.
//
// For a moment two may lead: one whose connection was cut does not know it before its round is over. So a round must be
// safe beside another one.
type Loop struct {
	Name   string // its lock's too: never change it while an older version runs
	Listen string // a NOTIFY channel that brings the next round forward; "" for none
	Round  func(context.Context) Next
}

// Next says when the round after this one is.
type Next struct {
	In   time.Duration
	Deaf bool // a signal does not bring it forward
}

const (
	takeover = 5 * time.Second // how often a copy that does not lead asks for the lock
	answer   = 5 * time.Second // how long the loop's own connection may take to answer
)

// Run leads whenever it can, until ctx ends.
func (l Loop) Run(ctx context.Context, pool *pgxpool.Pool, log *slog.Logger) {
	log = log.With("loop", l.Name)
	said := false // while the database is away, one line is enough
	for {
		led, err := l.lead(ctx, pool, log)
		if ctx.Err() != nil {
			return
		}
		if led || !said {
			log.Warn("not leading: the database connection failed", "error", err)
			said = true
		}
		if led {
			said = false
		}
		select {
		case <-time.After(time.Second):
		case <-ctx.Done():
			return
		}
	}
}

// lead waits for the lock and then makes rounds, until the connection breaks or ctx ends.
//
// The connection is the loop's own, beside the pool: it carries the lock, which goes when it goes, and the signals. First
// the lock, then LISTEN, then a round: so nothing stored in between is missed.
func (l Loop) lead(ctx context.Context, pool *pgxpool.Pool, log *slog.Logger) (led bool, err error) {
	conn, err := own(ctx, pool)
	if err != nil {
		return false, err
	}
	defer func() {
		end, cancel := context.WithTimeout(context.WithoutCancel(ctx), time.Second)
		defer cancel()
		_ = conn.Close(end)
	}()
	for {
		var mine bool
		// Not pg_advisory_lock: waiting inside it would run into the time limit of transactions.
		if err := ask(ctx, conn, `select pg_try_advisory_lock(hashtextextended($1, 0))`, &mine, l.Name); err != nil {
			return false, err
		}
		if mine {
			break
		}
		select {
		case <-time.After(takeover):
		case <-ctx.Done():
			return false, ctx.Err()
		}
	}
	if l.Listen != "" {
		if _, err := conn.Exec(ctx, "listen "+pgx.Identifier{l.Listen}.Sanitize()); err != nil {
			return false, err
		}
	}
	log.Info("leading")
	for {
		next := l.Round(ctx)
		if err := pause(ctx, conn, next); err != nil {
			return true, err
		}
		var one int
		if err := ask(ctx, conn, `select 1`, &one); err != nil { // are we still leading?
			return true, err
		}
	}
}

// own is a connection beside the pool. When the network between us goes silent, Postgres ends its session after 25 s. Left
// to itself it would keep it, and with it the lock, for two hours, or for a quarter of one when it was sending us a signal:
// then it is not the keepalives that notice, but tcp_user_timeout.
func own(ctx context.Context, pool *pgxpool.Pool) (*pgx.Conn, error) {
	c := pool.Config()
	if err := c.BeforeConnect(ctx, c.ConnConfig); err != nil {
		return nil, err
	}
	maps.Copy(c.ConnConfig.RuntimeParams, map[string]string{"tcp_keepalives_idle": "10", "tcp_keepalives_interval": "5", "tcp_keepalives_count": "3",
		"tcp_user_timeout": "25000"})
	return pgx.ConnectConfig(ctx, c.ConnConfig)
}

func ask(ctx context.Context, conn *pgx.Conn, sql string, to any, args ...any) error {
	ctx, cancel := context.WithTimeout(ctx, answer)
	defer cancel()
	return conn.QueryRow(ctx, sql, args...).Scan(to)
}

// pause waits for the next round's time, or for a signal. It takes every signal that has arrived: one round looks at
// everything.
func pause(ctx context.Context, conn *pgx.Conn, next Next) error {
	end := time.Now().Add(next.In)
	for {
		signal, err := signalled(ctx, conn, end)
		if err != nil || !signal {
			return err
		}
		if !next.Deaf {
			end = time.Now() // no more waiting, only what is here already
		}
	}
}

func signalled(ctx context.Context, conn *pgx.Conn, end time.Time) (bool, error) {
	until, cancel := context.WithDeadline(ctx, end)
	defer cancel()
	_, err := conn.WaitForNotification(until)
	if err != nil && ctx.Err() == nil && errors.Is(err, context.DeadlineExceeded) {
		return false, nil // the time is over, and the connection is as it was
	}
	return err == nil, err
}
