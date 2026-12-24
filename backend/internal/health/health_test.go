package health

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"net/http/httptest"
	"strings"
	"sync"
	"sync/atomic"
	"testing"
	"testing/synctest"
	"time"

	"github.com/prometheus/client_golang/prometheus/testutil"

	"projectq/backend/internal/logging"
)

func get(t *testing.T, r *Ready) (int, Report) {
	t.Helper()
	w := httptest.NewRecorder()
	r.ServeHTTP(w, httptest.NewRequest("GET", "/readyz", nil))
	var rep Report
	if err := json.Unmarshal(w.Body.Bytes(), &rep); err != nil {
		t.Fatal(err)
	}
	return w.Code, rep
}

func TestReadyzNamesWhatIsMissingAndRecovers(t *testing.T) {
	synctest.Test(t, func(t *testing.T) {
		var log bytes.Buffer
		var down atomic.Bool
		r := New(logging.New(&log, "test"),
			Check{"database", func(context.Context) error {
				if down.Load() {
					return errors.New("connection refused")
				}
				return nil
			}},
			Check{"hatchet", func(context.Context) error { return nil }})

		if code, rep := get(t, r); code != 200 || rep.Status != "ready" || len(rep.Checks) != 2 {
			t.Errorf("%d %+v", code, rep)
		}
		down.Store(true)
		time.Sleep(fresh)
		code, rep := get(t, r)
		if code != 503 || rep.Status != "not_ready" || rep.Checks[0] != (Result{Name: "database", Error: "connection refused"}) || !rep.Checks[1].OK {
			t.Errorf("%d %+v", code, rep)
		}
		time.Sleep(fresh)
		get(t, r)
		down.Store(false)
		time.Sleep(fresh)
		if code, _ := get(t, r); code != 200 {
			t.Error("did not recover")
		}
		if n := strings.Count(log.String(), "readiness changed"); n != 3 { // ready, not ready, ready
			t.Errorf("%d lines for 3 changes in 4 probes:\n%s", n, log.String())
		}
	})
}

func TestReadinessLogSaysWhichDependencyChanged(t *testing.T) {
	synctest.Test(t, func(t *testing.T) {
		var log bytes.Buffer
		var database, hatchet error
		r := New(logging.New(&log, "test"), Check{"database", func(context.Context) error { return database }},
			Check{"hatchet", func(context.Context) error { return hatchet }})
		r.Report()
		database = errors.New("gone")
		time.Sleep(fresh)
		r.Report()
		hatchet = errors.New("gone as well") // not ready before, not ready now, and still news
		time.Sleep(fresh)
		r.Report()
		if n := strings.Count(log.String(), "readiness changed"); n != 3 {
			t.Errorf("%d lines for 3 changes:\n%s", n, log.String())
		}
	})
}

func TestACheckThatPanicsIsAFailedCheck(t *testing.T) {
	code, rep := get(t, New(logging.Discard(), Check{"a", func(context.Context) error { panic("a library's bug") }}))
	if code != 503 || !strings.Contains(rep.Checks[0].Error, "a library's bug") {
		t.Errorf("%d %+v", code, rep)
	}
}

func TestReadyzAsksAtTheSameTimeAndNotForLong(t *testing.T) {
	synctest.Test(t, func(t *testing.T) {
		slow := func(d time.Duration) func(context.Context) error {
			return func(ctx context.Context) error {
				select {
				case <-time.After(d):
					return nil
				case <-ctx.Done():
					return fmt.Errorf("the slow part: %w", ctx.Err())
				}
			}
		}
		deaf := func(context.Context) error { time.Sleep(time.Minute); return nil } // does not listen to its context
		r := New(logging.Discard(), Check{"a", slow(1500 * time.Millisecond)}, Check{"b", slow(time.Hour)}, Check{"c", deaf})
		start := time.Now()
		code, rep := get(t, r)
		if took := time.Since(start); took < limit || took > limit+200*time.Millisecond {
			t.Errorf("took %v, want about the limit of %v", took, limit)
		}
		if code != 503 || !rep.Checks[0].OK || rep.Checks[0].Took != 1500 {
			t.Errorf("%d %+v", code, rep)
		}
		for _, c := range rep.Checks[1:] {
			if c.OK || !strings.HasPrefix(c.Error, "no answer within 2s: ") {
				t.Errorf("%+v", c)
			}
		}
		if !strings.Contains(rep.Checks[1].Error, "the slow part") {
			t.Errorf("does not say what was waited for: %+v", rep.Checks[1])
		}
		time.Sleep(time.Minute) // let the deaf one end
	})
}

func TestReadyzAsksOnceForManyProbes(t *testing.T) {
	var asked atomic.Int32
	answer := make(chan struct{})
	r := New(logging.Discard(), Check{"a", func(context.Context) error { asked.Add(1); <-answer; return nil }})
	var wg sync.WaitGroup
	for range 20 {
		wg.Go(func() {
			if rep := r.Report(); rep.Status != "ready" {
				t.Errorf("%+v", rep)
			}
		})
	}
	close(answer)
	wg.Wait()
	if n := asked.Load(); n != 1 {
		t.Errorf("20 probes at once asked %d times", n)
	}
}

func TestReadyzAsksAgainOnlyAfterAWhile(t *testing.T) {
	synctest.Test(t, func(t *testing.T) {
		asked := 0
		r := New(logging.Discard(), Check{"a", func(context.Context) error { asked++; return nil }})
		for _, c := range []struct {
			wait time.Duration
			want int
		}{{0, 1}, {fresh - time.Millisecond, 1}, {time.Millisecond, 2}} {
			time.Sleep(c.wait)
			if r.Report(); asked != c.want {
				t.Errorf("after another %v: asked %d times, want %d", c.wait, asked, c.want)
			}
		}
	})
}

func TestMetrics(t *testing.T) {
	r := New(logging.Discard(), Check{"database", func(context.Context) error { return nil }},
		Check{"storage", func(context.Context) error { return errors.New("gone") }})
	want := `
# HELP dependency_up 1 when the dependency passed its last readiness check.
# TYPE dependency_up gauge
dependency_up{dependency="database"} 1
dependency_up{dependency="storage"} 0
`
	if err := testutil.CollectAndCompare(r, strings.NewReader(want), "dependency_up"); err != nil {
		t.Error(err)
	}
	synctest.Test(t, func(t *testing.T) {
		slow := New(logging.Discard(), Check{"a", func(context.Context) error { time.Sleep(1500 * time.Millisecond); return nil }})
		want := `
# HELP dependency_check_seconds How long the last readiness check took.
# TYPE dependency_check_seconds gauge
dependency_check_seconds{dependency="a"} 1.5
`
		slow.Report()
		if err := testutil.CollectAndCompare(slow, strings.NewReader(want), "dependency_check_seconds"); err != nil {
			t.Error(err)
		}
	})
}

func TestAlive(t *testing.T) {
	w := httptest.NewRecorder()
	Alive(w, nil)
	if w.Code != 200 || strings.TrimSpace(w.Body.String()) != `{"status":"ok"}` {
		t.Errorf("%d %s", w.Code, w.Body)
	}
}
