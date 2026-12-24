// Package health answers two questions apart from each other: is the program alive (/healthz), and can it do its work
// (/readyz)? docs/operations.md, "Health endpoints".
package health

import (
	"context"
	"encoding/json"
	"fmt"
	"log/slog"
	"net/http"
	"slices"
	"sync"
	"time"

	"projectq/backend/internal/logging"
)

const (
	limit = 2 * time.Second // for each check
	fresh = 5 * time.Second // an answer this old is given again, so that frequent probes do not reach the dependencies
)

// Check is one thing the backend cannot work without. Its error is shown on /readyz: it must not hold a secret.
type Check struct {
	Name string
	Run  func(context.Context) error
}

// Result is what /readyz says about one dependency.
type Result struct {
	Name  string `json:"name"`
	OK    bool   `json:"ok"`
	Took  int64  `json:"took"` // milliseconds
	Error string `json:"error,omitempty"`
}

// Report is the answer of /readyz.
type Report struct {
	Status string   `json:"status"` // "ready" or "not_ready"
	At     string   `json:"at"`     // when the dependencies were asked
	Checks []Result `json:"checks"`
}

// Ready runs the checks and remembers their answer for a few seconds.
type Ready struct {
	log    *slog.Logger
	checks []Check

	mu   sync.Mutex
	at   time.Time
	last Report
}

// New makes the /readyz handler.
func New(log *slog.Logger, checks ...Check) *Ready {
	return &Ready{log: log, checks: checks}
}

// Report asks every dependency at the same time, unless the last answer is fresh.
func (r *Ready) Report() Report {
	r.mu.Lock() // probes that arrive meanwhile wait for this answer instead of asking again
	defer r.mu.Unlock()
	if !r.at.IsZero() && time.Since(r.at) < fresh {
		return r.last
	}
	out := Report{Status: "ready", At: time.Now().UTC().Format(logging.TimeFormat), Checks: make([]Result, len(r.checks))}
	var wg sync.WaitGroup
	for i, c := range r.checks {
		wg.Go(func() { out.Checks[i] = run(c) })
	}
	wg.Wait()
	for _, c := range out.Checks {
		if !c.OK {
			out.Status = "not_ready"
		}
	}
	same := slices.EqualFunc(out.Checks, r.last.Checks, func(a, b Result) bool { return a.OK == b.OK })
	if !same { // one line when a dependency goes or comes back, not one per probe
		level := slog.LevelInfo
		if out.Status != "ready" {
			level = slog.LevelWarn
		}
		r.log.Log(context.Background(), level, "readiness changed", "status", out.Status, "checks", out.Checks)
	}
	r.at, r.last = time.Now(), out
	return out
}

// run ends soon after the limit even if the check does not listen to its context. That context is not the probe's: the
// answer is for everyone who asks in the next seconds, also when the first one hangs up.
func run(c Check) Result {
	ctx, cancel := context.WithTimeout(context.Background(), limit)
	defer cancel()
	start := time.Now()
	done := make(chan error, 1)
	go func() {
		defer func() {
			if v := recover(); v != nil { // a library's mistake while asking must not end the program
				done <- fmt.Errorf("the check itself failed: %v", v)
			}
		}()
		done <- c.Run(ctx)
	}()
	var err error
	select {
	case err = <-done:
	case <-time.After(limit + 100*time.Millisecond): // a moment more for a check to say what it was waiting for
		err = context.DeadlineExceeded
	}
	res := Result{Name: c.Name, OK: err == nil, Took: logging.Since(start)}
	switch {
	case err == nil:
	case ctx.Err() == nil:
		res.Error = err.Error()
	default:
		res.Error = "no answer within " + limit.String() + ": " + err.Error()
	}
	return res
}

func (r *Ready) ServeHTTP(w http.ResponseWriter, _ *http.Request) {
	rep := r.Report()
	code := http.StatusOK
	if rep.Status != "ready" {
		code = http.StatusServiceUnavailable
	}
	answer(w, code, rep)
}

// Alive is /healthz: it looks at nothing outside the program. Restarts look only at this.
func Alive(w http.ResponseWriter, _ *http.Request) {
	answer(w, http.StatusOK, map[string]string{"status": "ok"})
}

func answer(w http.ResponseWriter, code int, v any) {
	w.Header().Set("Content-Type", "application/json")
	w.Header().Set("Cache-Control", "no-store")
	w.WriteHeader(code)
	_ = json.NewEncoder(w).Encode(v)
}
