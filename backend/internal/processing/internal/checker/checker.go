// Package checker looks for trouble every minute and says so in the log (docs/operations.md, "What counts as trouble"). It
// is the stand-in for a monitoring stack (R21); alerts to a person come with M4 (R34). Today it knows one check.
package checker

import (
	"context"
	"log/slog"
	"time"

	"github.com/jackc/pgx/v5/pgxpool"
	"github.com/prometheus/client_golang/prometheus"

	"projectq/backend/internal/db"
	"projectq/backend/internal/processing/internal/queries"
)

const (
	every = time.Minute
	stuck = time.Minute // a Dispatch goes out within a second when all is well
)

// Checker runs the checks.
type Checker struct {
	q       *queries.Queries
	log     *slog.Logger
	trouble bool
}

// New prepares the checks.
func New(pool *pgxpool.Pool, log *slog.Logger) *Checker {
	return &Checker{q: queries.New(pool), log: log}
}

// Loop runs them every minute.
func (c *Checker) Loop() db.Loop { return db.Loop{Name: "processing.checker", Round: c.round} }

func (c *Checker) round(ctx context.Context) db.Next {
	seconds, err := c.q.OldestToSend(ctx)
	if err != nil {
		c.log.WarnContext(ctx, "the checks could not run", "error", err)
		return db.Next{In: every}
	}
	due := time.Duration(seconds * float64(time.Second))
	switch is := due > stuck; {
	case is: // again every minute: it is not over
		c.log.ErrorContext(ctx, "trouble: sending is stuck", "check", "sending", "due_for", due.Milliseconds())
		c.trouble = true
	case c.trouble:
		c.log.InfoContext(ctx, "trouble is over", "check", "sending")
		c.trouble = false
	}
	return db.Next{In: every}
}

// Metrics shows what the checks look at, read from the database when somebody asks: every copy of the backend shows the
// same, whichever leads.
func Metrics(pool *pgxpool.Pool) prometheus.Collector {
	return facts{queries.New(pool)}
}

type facts struct{ q *queries.Queries }

var (
	oldest = prometheus.NewDesc("dispatch_oldest_due_seconds", "For how long the oldest Dispatch that is to be sent has waited for it.", nil, nil)
	open   = prometheus.NewDesc("jobs_open", "Jobs that have not ended, by state.", []string{"state"}, nil)
	states = []string{"waiting_for_upload", "checking", "queued", "recognising", "finishing"}
)

func (f facts) Describe(to chan<- *prometheus.Desc) { to <- oldest; to <- open }

func (f facts) Collect(to chan<- prometheus.Metric) {
	ctx, cancel := context.WithTimeout(context.Background(), 2*time.Second)
	defer cancel()
	due, err := f.q.OldestToSend(ctx)
	if err != nil { // the database is away: dependency_up says so, and these are left out
		return
	}
	to <- prometheus.MustNewConstMetric(oldest, prometheus.GaugeValue, due)
	rows, err := f.q.OpenJobs(ctx)
	if err != nil {
		return
	}
	in := map[string]int64{}
	for _, r := range rows {
		in[r.State] = r.Count
	}
	for _, s := range states { // zeros too: a line that comes and goes cannot be watched
		to <- prometheus.MustNewConstMetric(open, prometheus.GaugeValue, float64(in[s]), s)
	}
}
