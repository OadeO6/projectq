package dispatch

import (
	"context"
	"errors"
	"fmt"
	"log/slog"
	"slices"
	"sync"
	"time"

	"github.com/google/uuid"
	"github.com/jackc/pgx/v5/pgxpool"

	"projectq/backend/internal/contract"
	"projectq/backend/internal/db"
	"projectq/backend/internal/logging"
	"projectq/backend/internal/processing/internal/jobs"
	"projectq/backend/internal/processing/internal/queries"
	"projectq/backend/internal/tracing"
)

// orchestrator is what the loops need of Hatchet. *Client is the real one.
type orchestrator interface {
	CheckEngine(context.Context) error
	Start(ctx context.Context, task string, input any, priority int16) (run string, err error)
	alive(ctx context.Context, dispatches []uuid.UUID, since time.Time) (map[uuid.UUID]bool, error)
	state(ctx context.Context, run string) (state, error)
	cancel(ctx context.Context, runs []uuid.UUID) error
}

const (
	sendEvery = 10 * time.Second // the net under the signal, and the longest wait while Hatchet is away
	// callLimit is for every question to Hatchet, also for whether it is there: one that is away refuses at once, and one
	// that is slow must not count as away, or nothing would be sent for as long as it is slow (2 s were too few, 2026-12-28).
	callLimit = 10 * time.Second
	batch     = 100
	together  = 8 // starts at once: 47 a second instead of 12 on our busy server, and never more calls left behind
)

// Sender gives Hatchet the Dispatches that are to be sent, and cancels the runs that nobody wants any more.
type Sender struct {
	q       *queries.Queries
	jobs    *jobs.Jobs
	hatchet orchestrator
	log     *slog.Logger
	wait    time.Duration // after a round that failed
}

// NewSender prepares the loop.
func NewSender(pool *pgxpool.Pool, j *jobs.Jobs, h *Client, log *slog.Logger) *Sender {
	return &Sender{q: queries.New(pool), jobs: j, hatchet: h, log: log}
}

// Loop runs it: at once when a transaction that stores or stops a Dispatch commits, and every 10 s all the same.
func (s *Sender) Loop() db.Loop {
	return db.Loop{Name: "processing.sender", Listen: jobs.Signal, Round: s.round}
}

// round sends everything, or stops when a start fails. Then the next comes after 1, 2, 4, 8 and every 10 s, and while
// nobody answers a signal does not bring it forward. The wait is the sender's and not each Dispatch's: all go out in the
// first round that succeeds.
func (s *Sender) round(ctx context.Context) db.Next {
	err := limited(ctx, callLimit, s.hatchet.CheckEngine)
	there := err == nil
	if there {
		err = s.send(ctx)
		if there = !away(err); there { // a Dispatch that is refused keeps nobody else waiting
			err = errors.Join(err, s.cancel(ctx))
		}
	}
	if err == nil {
		if s.wait > 0 {
			s.log.InfoContext(ctx, "sending again")
		}
		s.wait = 0
		return db.Next{In: sendEvery}
	}
	if s.wait == 0 && ctx.Err() == nil {
		s.log.WarnContext(ctx, "sending stopped", "error", err)
	}
	s.wait = min(max(2*s.wait, time.Second), sendEvery)
	return db.Next{In: s.wait, Deaf: !there}
}

func (s *Sender) send(ctx context.Context) error {
	for {
		due, err := s.q.ToSend(ctx, batch)
		if err != nil {
			return err
		}
		for group := range slices.Chunk(due, together) {
			var starts sync.WaitGroup
			errs := make([]error, len(group))
			for i, d := range group {
				starts.Go(func() { errs[i] = s.start(ctx, d) })
			}
			starts.Wait()
			if err := errors.Join(errs...); err != nil {
				return err
			}
		}
		if len(due) < batch {
			return nil
		}
	}
}

func (s *Sender) start(ctx context.Context, d queries.ToSendRow) error {
	task, input, about := order(d)
	ctx = logging.With(ctx, about)
	if d.Traceparent != nil {
		ctx = tracing.Continue(ctx, *d.Traceparent)
	}
	var run string
	err := limited(ctx, callLimit, func(ctx context.Context) (err error) {
		run, err = s.hatchet.Start(ctx, task, input, d.Priority)
		return err
	})
	if err == nil {
		return s.jobs.Sent(ctx, d.ID, run)
	}
	if ctx.Err() != nil { // the program is stopping
		return err
	}
	own, noted := s.jobs.StartFailed(ctx, d.ID, !away(err))
	if noted != nil {
		return noted
	}
	s.log.WarnContext(ctx, "a start failed", "dispatch", d.ID, "task", task, "its_own_fault", own, "error", err)
	if own { // Hatchet takes the others
		return nil
	}
	return err
}

// order is the task of a Dispatch and its input: ids only (docs/system-design.md, "Tasks and reports").
func order(d queries.ToSendRow) (task string, input any, about logging.About) {
	id := d.ID.String()
	switch {
	case d.Job != nil:
		return "prepare", contract.PrepareInput{Dispatch: id, Job: d.Job.String(), Upload: d.Upload.String()}, logging.About{Job: d.Job.String()}
	case d.Work != nil:
		return "recognize-" + *d.Mode, contract.RecognizeInput{Dispatch: id, Work: d.Work.String(), Audio: d.Audio.String()}, logging.About{Work: d.Work.String()}
	}
	return "render", contract.RenderInput{Dispatch: id, Rendering: d.Rendering.String(), Recognition: d.Recognition.String(), Source: *d.Source}, logging.About{}
}

// cancel stops the runs that are not wanted any more. When Hatchet's API is away it is tried again in the next round, and
// does not hold up the sending: a worker hears "unwanted" from us in any case, only later.
func (s *Sender) cancel(ctx context.Context) error {
	rows, err := s.q.ToCancel(ctx, batch)
	if err != nil || len(rows) == 0 {
		return err
	}
	ids, runs := make([]uuid.UUID, len(rows)), make([]uuid.UUID, 0, len(rows))
	for i, r := range rows {
		ids[i] = r.ID
		if run, err := uuid.Parse(r.Run); err == nil {
			runs = append(runs, run)
		}
	}
	if err := limited(ctx, callLimit, func(ctx context.Context) error { return s.hatchet.cancel(ctx, runs) }); err != nil {
		s.log.WarnContext(ctx, "runs not cancelled yet", "runs", len(runs), "error", err)
		return nil
	}
	return s.q.CancelAsked(ctx, ids)
}

func limited(ctx context.Context, limit time.Duration, f func(context.Context) error) error {
	ctx, cancel := context.WithTimeout(ctx, limit)
	defer cancel()
	if err := f(ctx); err != nil {
		return fmt.Errorf("hatchet: %w", err)
	}
	return nil
}
