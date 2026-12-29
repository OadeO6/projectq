package db_test

import (
	"context"
	"sync"
	"sync/atomic"
	"testing"
	"time"

	"github.com/jackc/pgx/v5/pgxpool"

	"projectq/backend/internal/db"
	"projectq/backend/internal/dbtest"
	"projectq/backend/internal/logging"
)

// copies runs a loop in several copies of the backend, and returns a function that stops one and waits for its end.
func copies(t *testing.T, pool *pgxpool.Pool, n int, loop func(copy int) db.Loop) (stop func(int)) {
	stops := make([]func(), n)
	for i := range n {
		ctx, cancel := context.WithCancel(t.Context())
		var ended sync.WaitGroup
		ended.Go(func() { loop(i).Run(ctx, pool, logging.Discard()) })
		stops[i] = func() { cancel(); ended.Wait() }
		t.Cleanup(stops[i])
	}
	return func(i int) { stops[i]() }
}

// soon waits until it is so. How long that took is said and not judged: it says more about the machine than about us. What
// does not happen in twenty times the time does not happen.
func soon(t *testing.T, within time.Duration, what string, is func() bool) time.Duration {
	t.Helper()
	start := time.Now()
	for !is() {
		if time.Since(start) > 20*within {
			t.Fatalf("not within %v: %s", 20*within, what)
		}
		time.Sleep(5 * time.Millisecond)
	}
	if took := time.Since(start); took > within {
		t.Logf("SLOW: %s after %v, usually within %v", what, took.Round(time.Millisecond), within)
	}
	return time.Since(start)
}

func TestOneCopyLeadsAndAnotherTakesOver(t *testing.T) {
	t.Parallel()
	pool := dbtest.New(t)
	var rounds [2]atomic.Int64
	var now, most atomic.Int64
	stop := copies(t, pool, 2, func(i int) db.Loop {
		return db.Loop{Name: "test", Round: func(context.Context) db.Next {
			most.Store(max(most.Load(), now.Add(1)))
			time.Sleep(time.Millisecond)
			now.Add(-1)
			rounds[i].Add(1)
			return db.Next{In: 10 * time.Millisecond}
		}}
	})
	soon(t, 5*time.Second, "one leads", func() bool { return rounds[0].Load()+rounds[1].Load() > 5 })
	leader := 0
	if rounds[1].Load() > 0 {
		leader = 1
	}
	other := 1 - leader
	if n := rounds[other].Load(); n != 0 {
		t.Fatalf("both lead: the other made %d rounds", n)
	}
	// Its connection is cut. Either copy may lead next; what counts is that somebody does, soon, and one at a time.
	before := rounds[0].Load() + rounds[1].Load()
	if n := one(t, pool, `select count(pg_terminate_backend(pid)) from pg_locks where locktype = 'advisory' and granted and database = (select oid from pg_database where datname = current_database())`); n != 1 {
		t.Fatalf("%d connections held the lock", n)
	}
	soon(t, 10*time.Second, "somebody leads again", func() bool { return rounds[0].Load()+rounds[1].Load() > before+5 })
	at := rounds[other].Load()
	stop(leader)
	soon(t, 10*time.Second, "the other leads after the first has stopped", func() bool { return rounds[other].Load() > at+5 })
	if most.Load() != 1 {
		t.Errorf("%d rounds at once", most.Load())
	}
}

func TestASignalBringsTheNextRoundForward(t *testing.T) {
	t.Parallel()
	pool := dbtest.New(t)
	var rounds atomic.Int64
	var deaf atomic.Bool
	copies(t, pool, 1, func(int) db.Loop {
		return db.Loop{Name: "test", Listen: "a channel", Round: func(context.Context) db.Next {
			rounds.Add(1)
			return db.Next{In: time.Hour, Deaf: deaf.Load()}
		}}
	})
	soon(t, 5*time.Second, "the first round", func() bool { return rounds.Load() == 1 })
	notify := func(end string) {
		t.Helper()
		tx, err := pool.Begin(t.Context())
		if err != nil {
			t.Fatal(err)
		}
		for range 20 {
			if _, err := tx.Exec(t.Context(), `select pg_notify('a channel', gen_random_uuid()::text)`); err != nil {
				t.Fatal(err)
			}
		}
		if end == "commit" {
			err = tx.Commit(t.Context())
		} else {
			err = tx.Rollback(t.Context())
		}
		if err != nil {
			t.Fatal(err)
		}
	}
	notify("rollback")
	time.Sleep(200 * time.Millisecond)
	if n := rounds.Load(); n != 1 {
		t.Errorf("a transaction that was rolled back made %d rounds", n-1)
	}
	notify("commit")
	soon(t, 5*time.Second, "a round after the signal", func() bool { return rounds.Load() > 1 })
	time.Sleep(300 * time.Millisecond)
	if n := rounds.Load(); n > 4 { // one, or a few when the machine is busy: never one for each
		t.Errorf("20 signals of one transaction made %d rounds", n-1)
	}
	deaf.Store(true) // from the next round on
	before := rounds.Load()
	notify("commit")
	soon(t, 5*time.Second, "the next round", func() bool { return rounds.Load() > before })
	time.Sleep(200 * time.Millisecond)
	before = rounds.Load()
	notify("commit")
	time.Sleep(200 * time.Millisecond)
	if n := rounds.Load(); n != before {
		t.Error("a signal brought a round forward that was not to be hurried")
	}
}

func TestPostgresLooksAfterTheLeadersConnection(t *testing.T) {
	t.Parallel()
	conn, err := db.Own(t.Context(), dbtest.New(t))
	if err != nil {
		t.Fatal(err)
	}
	defer func() { _ = conn.Close(context.Background()) }()
	var is string
	if err := conn.QueryRow(t.Context(), `select concat_ws(' ', current_setting('tcp_keepalives_idle'), current_setting('tcp_keepalives_interval'), current_setting('tcp_keepalives_count'), current_setting('tcp_user_timeout'))`).Scan(&is); err != nil || is != "10 5 3 25000" {
		t.Errorf("%s, %v", is, err)
	}
}
