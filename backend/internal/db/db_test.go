package db_test

import (
	"context"
	"errors"
	"strings"
	"sync"
	"testing"

	"github.com/jackc/pgx/v5/pgconn"

	"projectq/backend/internal/db"
	"projectq/backend/internal/dbtest"
)

func TestMigrateAndCheck(t *testing.T) {
	pool, ctx := dbtest.Empty(t), context.Background()
	if err := db.Check(ctx, pool); err == nil || !strings.Contains(err.Error(), "migrations are at 0") {
		t.Errorf("before any migration: %v", err)
	}
	var wg sync.WaitGroup // two deployments at once
	for range 2 {
		wg.Go(func() {
			if _, err := db.Migrate(ctx, pool); err != nil {
				t.Error(err)
			}
		})
	}
	wg.Wait()
	if err := db.Check(ctx, pool); err != nil {
		t.Error(err)
	}
	if done, err := db.Migrate(ctx, pool); err != nil || len(done) != 0 {
		t.Errorf("a second time applied %v, %v", done, err)
	}
	if _, err := pool.Exec(ctx, `insert into goose_db_version(version_id, is_applied) values (99999, true)`); err != nil {
		t.Fatal(err)
	}
	if err := db.Check(ctx, pool); err == nil || !strings.Contains(err.Error(), "at 99999") {
		t.Errorf("a database newer than the build: %v", err)
	}
}

func TestOpenNeedsNoDatabaseAndAsksForThePasswordEachTime(t *testing.T) {
	asked := 0
	pool, err := db.Open(context.Background(), "postgres://u@127.0.0.1:1/x", func() (string, error) { asked++; return "", errors.New("no secret yet") })
	if err != nil {
		t.Fatal(err)
	}
	defer pool.Close()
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
	for _, c := range []struct {
		code         string
		fails, calls int
		ok           bool
	}{
		{"40P01", 1, 2, true}, {"40001", 2, 3, true}, {"40001", 3, 3, false}, {"23505", 1, 1, false},
	} {
		calls := 0
		_, err := db.InTx(ctx, pool, same, func(db.DBTX) (int, error) {
			if calls++; calls <= c.fails {
				return 0, &pgconn.PgError{Code: c.code}
			}
			return 0, nil
		})
		if calls != c.calls || (err == nil) != c.ok {
			t.Errorf("%s failing %d times: ran %d times, %v", c.code, c.fails, calls, err)
		}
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
	if a != 2 || b != 2 || runs != 3 {
		t.Errorf("counted %d and %d, want 2 and 2, in %d runs, want 3", a, b, runs)
	}
}
