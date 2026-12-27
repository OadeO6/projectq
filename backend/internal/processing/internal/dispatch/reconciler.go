package dispatch

import (
	"context"
	"fmt"
	"log/slog"
	"time"

	"github.com/google/uuid"
	"github.com/jackc/pgx/v5/pgxpool"
	"github.com/prometheus/client_golang/prometheus"

	"projectq/backend/internal/db"
	"projectq/backend/internal/processing/internal/jobs"
	"projectq/backend/internal/processing/internal/queries"
)

const (
	lookEvery = 15 * time.Second
	silence   = 2 * time.Minute // after which nobody works on an Attempt any more: the queries say it too
	gap       = time.Minute     // without a round of ours: the database was away, or another copy led, or none
)

// Reconciler looks after the runs that were started. A run id means sent, not done: Hatchet can take a run and lose it,
// and when one fails for good nobody tells us (both tested, docs/research/orchestrator.md).
type Reconciler struct {
	q       *queries.Queries
	jobs    *jobs.Jobs
	hatchet orchestrator
	log     *slog.Logger
	again   prometheus.Counter
	failing bool

	after       uuid.UUID // the last one looked at in this pass
	since, last time.Time // of our rounds without a gap: the first, and the end of the last
}

// NewReconciler prepares the loop, and registers how often it had to send again.
func NewReconciler(pool *pgxpool.Pool, j *jobs.Jobs, h *Client, log *slog.Logger, registry prometheus.Registerer) *Reconciler {
	r := &Reconciler{q: queries.New(pool), jobs: j, hatchet: h, log: log, again: prometheus.NewCounter(prometheus.CounterOpts{
		Name: "dispatches_sent_again_total", Help: "Dispatches made because Hatchet had lost a run, or ended it without a result."})}
	registry.MustRegister(r.again)
	return r
}

// Loop runs it every 15 s.
func (r *Reconciler) Loop() db.Loop { return db.Loop{Name: "processing.reconciler", Round: r.round} }

func (r *Reconciler) round(ctx context.Context) db.Next {
	// When we were away, nobody could report to us: then every node looks silent, and is not.
	begin := time.Now()
	if begin.Sub(r.last) > gap {
		r.since = begin
	}
	err := r.look(ctx, begin.Sub(r.since) < silence)
	r.last = time.Now()
	if err != nil && !r.failing && ctx.Err() == nil {
		r.log.WarnContext(ctx, "cannot look after the runs", "error", err)
	}
	r.failing = err != nil
	return db.Next{In: lookEvery}
}

// look asks about every Dispatch that is under way. Hatchet's list says at once which of them are alive. It lags, so each
// of the others is asked for by itself before anything is concluded. An error ends the round, and the next one goes on
// behind what brought it: so one that can never be asked about keeps nobody else from it.
func (r *Reconciler) look(ctx context.Context, deaf bool) error {
	if err := limited(ctx, checkLimit, r.hatchet.CheckEngine); err != nil {
		return err
	}
	for {
		rows, err := r.q.UnderWay(ctx, queries.UnderWayParams{ID: r.after, Limit: batch})
		if err != nil {
			return err
		}
		if len(rows) == 0 {
			r.after = uuid.Nil
			return nil
		}
		ids, oldest := make([]uuid.UUID, len(rows)), *rows[0].Sent
		for i, d := range rows {
			ids[i] = d.ID
			if d.Sent.Before(oldest) {
				oldest = *d.Sent
			}
		}
		var alive map[uuid.UUID]bool
		if err := limited(ctx, callLimit, func(ctx context.Context) (err error) {
			alive, err = r.hatchet.alive(ctx, ids, oldest)
			return err
		}); err != nil {
			r.after = ids[len(ids)-1]
			return err
		}
		for _, d := range rows {
			r.after = d.ID
			if alive[d.ID] {
				continue
			}
			if err := r.settle(ctx, d, deaf); err != nil {
				return fmt.Errorf("run %s of Dispatch %s: %w", d.Run, d.ID, err)
			}
		}
		if len(rows) < batch {
			r.after = uuid.Nil
			return nil
		}
	}
}

// settle returns an error only when Hatchet does not say what became of the run.
func (r *Reconciler) settle(ctx context.Context, d queries.UnderWayRow, deaf bool) error {
	var is state
	if err := limited(ctx, callLimit, func(ctx context.Context) (err error) {
		is, err = r.hatchet.state(ctx, d.Run)
		return err
	}); err != nil {
		return err
	}
	log := r.log.With("dispatch", d.ID, "run", d.Run)
	var done bool
	var err error
	switch is {
	case underWay:
		return nil
	case failed:
		if done, err = r.jobs.RunFailed(ctx, d.ID, deaf); done {
			log.WarnContext(ctx, "a run failed for good")
		}
	default:
		if done, err = r.jobs.SendAgain(ctx, d.ID, deaf); done {
			r.again.Inc()
			log.WarnContext(ctx, "sent again: its run was lost, or ended without a result", "lost", is == unknown)
		}
	}
	if err != nil {
		log.ErrorContext(ctx, "a run could not be settled", "error", err)
	}
	return nil
}
