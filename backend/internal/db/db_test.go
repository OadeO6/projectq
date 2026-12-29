package db_test

import (
	"context"
	"errors"
	"runtime"
	"strings"
	"sync"
	"testing"
	"testing/synctest"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgconn"
	"github.com/jackc/pgx/v5/pgxpool"
	"github.com/pressly/goose/v3/lock"
	"github.com/prometheus/client_golang/prometheus"

	"projectq/backend/internal/db"
	"projectq/backend/internal/dbtest"
)

func TestMigrateAndCheck(t *testing.T) {
	pool, ctx := dbtest.Empty(t), context.Background()
	if err := db.Check(ctx, pool); err == nil || !strings.Contains(err.Error(), "00001_processing.sql") {
		t.Errorf("before any migration: %v", err)
	}
	other, err := pool.Acquire(ctx) // another deployment is migrating: it holds goose's lock
	if err != nil {
		t.Fatal(err)
	}
	if _, err := other.Exec(ctx, `select pg_advisory_lock($1)`, lock.DefaultLockID); err != nil {
		t.Fatal(err)
	}
	migrated := make(chan error, 1)
	go func() { _, err := db.Migrate(ctx, pool); migrated <- err }()
	time.Sleep(500 * time.Millisecond)
	if len(migrated) != 0 {
		t.Error("did not wait for the other deployment")
	}
	if _, err := other.Exec(ctx, `select pg_advisory_unlock_all()`); err != nil {
		t.Fatal(err)
	}
	other.Release()
	if err := <-migrated; err != nil {
		t.Fatal(err)
	}
	if err := db.Check(ctx, pool); err != nil {
		t.Error(err)
	}
	if done, err := db.Migrate(ctx, pool); err != nil || len(done) != 0 {
		t.Errorf("a second time applied %v, %v", done, err)
	}
	if _, err := pool.Exec(ctx, `insert into goose_db_version(version_id, is_applied) values (99999, true)`); err != nil {
		t.Fatal(err)
	}
	if err := db.Check(ctx, pool); err != nil {
		t.Errorf("a newer build has migrated, and this one went back: %v", err)
	}
	if _, err := pool.Exec(ctx, `delete from goose_db_version where version_id = 1`); err != nil {
		t.Fatal(err)
	}
	if err := db.Check(ctx, pool); err == nil {
		t.Error("one of ours is missing behind a newer one")
	}
}

// /readyz asks every few seconds for as long as the program lives.
func TestCheckLeavesNothingBehind(t *testing.T) {
	pool := dbtest.New(t)
	before := runtime.NumGoroutine()
	for range 50 {
		if err := db.Check(t.Context(), pool); err != nil {
			t.Fatal(err)
		}
	}
	if after := runtime.NumGoroutine(); after > before+5 {
		t.Errorf("%d goroutines before, %d after 50 checks", before, after)
	}
}

func TestOpenNeedsNoDatabaseAndAsksForThePasswordEachTime(t *testing.T) {
	asked := 0
	pool, err := db.Open(context.Background(), "postgres://u@127.0.0.1:1/x", func() (string, error) { asked++; return "", errors.New("no secret yet") }, db.Limits{Connections: 7})
	if err != nil {
		t.Fatal(err)
	}
	defer pool.Close()
	if n := pool.Config().MaxConns; n != 7 {
		t.Errorf("opens up to %d connections", n)
	}
	if d := pool.Config().ConnConfig.ConnectTimeout; d != 5*time.Second {
		t.Errorf("waits %v for a database that hangs: it would miss that it is back", d)
	}
	for want := 1; want <= 2; want++ {
		if err := db.Check(context.Background(), pool); err == nil || !strings.Contains(err.Error(), "no secret yet") || asked < want {
			t.Errorf("asked %d times: %v", asked, err)
		}
	}
}

func same(tx db.DBTX) db.DBTX { return tx }

func count(t *testing.T, q db.DBTX) (n int) {
	t.Helper()
	if err := q.QueryRow(context.Background(), `select count(*) from t`).Scan(&n); err != nil {
		t.Fatal(err)
	}
	return n
}

func TestInTx(t *testing.T) {
	pool, ctx := dbtest.New(t), context.Background()
	if _, err := pool.Exec(ctx, `create table t(id int primary key, n int not null default 0)`); err != nil {
		t.Fatal(err)
	}
	add := func(id int, after func() error) func(db.DBTX) (int, error) {
		return func(q db.DBTX) (int, error) {
			if _, err := q.Exec(ctx, `insert into t(id) values ($1)`, id); err != nil {
				return 0, err
			}
			return id, after()
		}
	}
	fine := func() error { return nil }

	if got, err := db.InTx(ctx, pool, same, add(1, fine)); got != 1 || err != nil || count(t, pool) != 1 {
		t.Errorf("success: %d, %v, %d rows", got, err, count(t, pool))
	}
	broken := errors.New("a rule said no")
	if got, err := db.InTx(ctx, pool, same, add(2, func() error { return broken })); got != 0 || !errors.Is(err, broken) || count(t, pool) != 1 {
		t.Errorf("failure: %d, %v, %d rows", got, err, count(t, pool))
	}
	func() {
		defer func() { _ = recover() }()
		_, _ = db.InTx(ctx, pool, same, add(3, func() error { panic("a bug") }))
	}()
	gone, cancel := context.WithCancel(ctx)
	_, _ = db.InTx(gone, pool, same, add(4, func() error { cancel(); return nil }))
	if n := count(t, pool); n != 1 {
		t.Errorf("a panic or a caller that left kept its row: %d rows", n)
	}
	if n := pool.Stat().AcquiredConns(); n != 0 {
		t.Errorf("%d transactions still open", n)
	}
}

func TestInTxTriesAgainOnlyAfterAConflict(t *testing.T) {
	pool, ctx := dbtest.New(t), context.Background()
	pg := func(code string) error { return &pgconn.PgError{Code: code} }
	for _, c := range []struct {
		err          error
		fails, calls int
		ok           bool
	}{
		{pg("40P01"), 1, 2, true}, {pg("40001"), 2, 3, true}, {pg("40001"), 3, 3, false}, {pg("23505"), 1, 1, false}, {db.ErrAgain, 1, 2, true},
	} {
		calls := 0
		_, err := db.InTx(ctx, pool, same, func(db.DBTX) (int, error) {
			if calls++; calls <= c.fails {
				return 0, c.err
			}
			return 0, nil
		})
		if calls != c.calls || (err == nil) != c.ok {
			t.Errorf("%v failing %d times: ran %d times, %v", c.err, c.fails, calls, err)
		}
	}
}

// broken stands for a connection that fails while the transaction ends.
type broken struct {
	pgx.Tx
	commit   func(context.Context) error
	rollback func(context.Context)
}

func (b broken) Commit(ctx context.Context) error { return b.commit(ctx) }
func (b broken) Rollback(ctx context.Context) error {
	b.rollback(ctx)
	return nil
}

type beginner func() pgx.Tx

func (b beginner) Begin(context.Context) (pgx.Tx, error) { return b(), nil }

func TestInTxAtItsEnd(t *testing.T) {
	ctx, nothing := context.Background(), func(context.Context) {}
	one := func(db.DBTX) (int, error) { return 1, nil }

	commits := 0
	got, err := db.InTx(ctx, beginner(func() pgx.Tx {
		return broken{rollback: nothing, commit: func(context.Context) error {
			if commits++; commits == 1 {
				return &pgconn.PgError{Code: "40001"}
			}
			return nil
		}}
	}), same, one)
	if got != 1 || err != nil || commits != 2 {
		t.Errorf("a conflict found at the commit: %d, %v, %d commits", got, err, commits)
	}

	// The network is gone. The caller has left, and the transaction's end must neither be skipped nor wait for ever.
	synctest.Test(t, func(t *testing.T) {
		gone, cancel := context.WithCancel(t.Context())
		hangs := broken{rollback: func(ctx context.Context) {
			if ctx.Err() != nil {
				t.Error("the rollback was given a context that had ended")
			}
			<-ctx.Done()
		}}
		start := time.Now()
		_, err := db.InTx(gone, beginner(func() pgx.Tx { return hangs }), same, func(db.DBTX) (int, error) { cancel(); return 1, nil })
		if !errors.Is(err, context.Canceled) || time.Since(start) != 5*time.Second {
			t.Errorf("%v after %v", err, time.Since(start))
		}
	})

	// The caller leaves while the transaction is being committed: that must not undo or hide what is stored, and a network
	// that is gone must not hold us.
	synctest.Test(t, func(t *testing.T) {
		gone, cancel := context.WithCancel(t.Context())
		hangs := broken{rollback: nothing, commit: func(ctx context.Context) error {
			cancel()
			time.Sleep(time.Second)
			if ctx.Err() != nil {
				t.Error("the commit was given up because its caller left")
			}
			<-ctx.Done()
			return ctx.Err()
		}}
		start := time.Now()
		_, err := db.InTx(gone, beginner(func() pgx.Tx { return hangs }), same, one)
		if err == nil || time.Since(start) != 5*time.Second {
			t.Errorf("%v after %v", err, time.Since(start))
		}
	})

	// A caller that leaves between two tries is not kept waiting, nor its work done after all.
	gone, cancel := context.WithCancel(ctx)
	calls := 0
	_, err = db.InTx(gone, beginner(func() pgx.Tx { return broken{rollback: nothing} }), same, func(db.DBTX) (int, error) {
		calls++
		cancel()
		return 0, &pgconn.PgError{Code: "40P01"}
	})
	if !errors.Is(err, context.Canceled) || calls != 1 {
		t.Errorf("%v after %d calls", err, calls)
	}
}

// The real thing: two transactions that lock two rows in opposite order. Postgres stops one, and both must succeed.
func TestInTxSurvivesADeadlock(t *testing.T) {
	pool, ctx := dbtest.New(t), context.Background()
	if _, err := pool.Exec(ctx, `create table t(id int primary key, n int not null default 0); insert into t(id) values (1), (2)`); err != nil {
		t.Fatal(err)
	}
	var wg, bothHoldOne sync.WaitGroup
	bothHoldOne.Add(2)
	var mu sync.Mutex
	runs := 0
	for _, order := range [][2]int{{1, 2}, {2, 1}} {
		wg.Go(func() {
			first := true
			_, err := db.InTx(ctx, pool, same, func(q db.DBTX) (int, error) {
				mu.Lock()
				runs++
				mu.Unlock()
				for i, id := range order {
					if _, err := q.Exec(ctx, `update t set n = n + 1 where id = $1`, id); err != nil {
						return 0, err
					}
					if i == 0 && first {
						first = false
						bothHoldOne.Done()
						bothHoldOne.Wait()
					}
				}
				return 0, nil
			})
			if err != nil {
				t.Error(err)
			}
		})
	}
	wg.Wait()
	var a, b int
	if err := pool.QueryRow(ctx, `select max(n) filter (where id = 1), max(n) filter (where id = 2) from t`).Scan(&a, &b); err != nil {
		t.Fatal(err)
	}
	// Two that met, and one of them again. More when the one that was ended is back before the other has woken up: then they
	// meet once more.
	if a != 2 || b != 2 || runs < 3 {
		t.Errorf("counted %d and %d, want 2 and 2, in %d runs, want 3 or more", a, b, runs)
	}
}

// A transaction left open by a bug would keep its Audio locked for ever. Postgres ends it, and the program goes on.
func TestATransactionLeftOpenIsEnded(t *testing.T) {
	ctx := t.Context()
	shared := dbtest.New(t)
	if _, err := shared.Exec(ctx, `create table t(id int primary key, n int not null default 0); insert into t(id) values (1)`); err != nil {
		t.Fatal(err)
	}
	short, err := db.Open(ctx, shared.Config().ConnString(), func() (string, error) { return dbtest.Password(t), nil }, db.Limits{Connections: 1, Transaction: 2 * time.Second, Connect: time.Minute})
	if err != nil {
		t.Fatal(err)
	}
	defer short.Close()

	before := failures(t, shared)
	hung, reached, wake := make(chan error, 1), make(chan struct{}), make(chan struct{})
	go func() {
		_, err := db.InTx(ctx, short, same, func(q db.DBTX) (int, error) {
			if _, err := q.Exec(ctx, `update t set n = 1`); err != nil {
				return 0, err
			}
			close(reached)
			<-wake // waiting for something outside the database: what nobody may do
			return 0, nil
		})
		hung <- err
	}()
	select {
	case <-reached:
	case err := <-hung:
		t.Fatalf("this machine did not begin a transaction within its 2 s: %v", err)
	}
	if _, err := shared.Exec(ctx, `update t set n = n + 10`); err != nil { // waits for the lock, and gets it while the other still waits
		t.Error(err)
	}
	close(wake)
	if err := <-hung; err == nil {
		t.Error("a transaction that was ended says it was stored")
	}
	if n := one(t, short, `select n from t`); n != 10 { // on a new connection, in the same pool
		t.Errorf("n is %d", n)
	}
	if _, err := short.Exec(ctx, `select pg_sleep(5)`); err == nil {
		t.Error("a statement ran for longer than the limit")
	}
	serving, err := db.Open(ctx, shared.Config().ConnString(), func() (string, error) { return dbtest.Password(t), nil }, db.Limits{Transaction: db.Serving, Connect: time.Minute})
	if err != nil {
		t.Fatal(err)
	}
	defer serving.Close()
	if ms := one(t, serving, `select setting::int from pg_settings where name = 'transaction_timeout'`); ms != 10000 {
		t.Errorf("the backend serves with a limit of %d ms, and the documents say 10 s", ms)
	}
	// Nobody sees a limit that fires unless it is counted: on a starved machine it fires with nothing broken.
	nobody, err := db.Open(ctx, "postgres://x@127.0.0.1:1/x", func() (string, error) { return "", nil }, db.Limits{})
	if err != nil {
		t.Fatal(err)
	}
	defer nobody.Close()
	if _, err := db.InTx(ctx, nobody, same, func(db.DBTX) (int, error) { return 0, nil }); err == nil {
		t.Error("a transaction without a database")
	}
	gone, leave := context.WithCancel(ctx)
	leave()
	_, _ = db.InTx(gone, nobody, same, func(db.DBTX) (int, error) { return 0, nil }) // whoever asked has left: no limit of ours
	after := failures(t, shared)
	// The transaction left open, and the pg_sleep that was asked of the pool itself, as most questions are.
	if long, none := after["too_long"]-before["too_long"], after["no_connection"]-before["no_connection"]; long != 2 || none < 1 {
		t.Errorf("%v too long and %v without a connection were counted, want 2 and at least 1", long, none)
	}
}

// failures are the transactions counted as failed, by why.
func failures(t *testing.T, pool *pgxpool.Pool) map[string]float64 {
	t.Helper()
	registry := prometheus.NewRegistry()
	registry.MustRegister(db.Metrics(pool))
	families, err := registry.Gather()
	if err != nil {
		t.Fatal(err)
	}
	out := map[string]float64{}
	for _, f := range families {
		if f.GetName() == "db_cut_off_total" {
			for _, m := range f.GetMetric() {
				out[m.GetLabel()[0].GetValue()] = m.GetCounter().GetValue()
			}
		}
	}
	return out
}

func one(t *testing.T, q db.DBTX, sql string) (n int) {
	t.Helper()
	if err := q.QueryRow(t.Context(), sql).Scan(&n); err != nil {
		t.Fatal(err)
	}
	return n
}
