package jobs

import (
	"context"
	"time"

	"github.com/google/uuid"

	"projectq/backend/internal/processing/internal/queries"
)

// The moves of the sender and the reconciler: docs/data-model.md, "Sending, and what gets lost on the way".

// Signal is the NOTIFY channel that says there is something to send or to cancel.
const Signal = "processing_dispatches"

// Sent notes that a Dispatch has a run in Hatchet.
func (j *Jobs) Sent(ctx context.Context, dispatch uuid.UUID, run string) error {
	_, err := queries.New(j.pool).Sent(ctx, queries.SentParams{ID: dispatch, Run: &run})
	return err
}

// mostStarts: after so many failed starts that were a Dispatch's own fault, what it is for fails.
const mostStarts = 5

// StartFailed notes that Hatchet did not take a Dispatch. It goes behind the others. When others went out since it last
// failed, the fault is its own and not Hatchet's: it waits a minute, and after the fifth time what it is for fails.
func (j *Jobs) StartFailed(ctx context.Context, dispatch uuid.UUID) (own bool, err error) {
	return inTx(ctx, j, func(q *queries.Queries) (bool, error) {
		s, err := lock(ctx, q, dispatch)
		if err != nil || s.dispatch.Stopped != nil || s.dispatch.Run != nil {
			return false, err
		}
		own := false
		if s.dispatch.LastFailed != nil {
			if own, err = q.OthersWentOut(ctx, dispatch); err != nil {
				return false, err
			}
		}
		n, err := q.StartFailed(ctx, queries.StartFailedParams{ID: dispatch, ItsOwnFault: own})
		if err != nil || n < mostStarts {
			return own, err
		}
		return own, s.giveUp(ctx, q, "internal", nil)
	})
}

// mostTimes: a thing is sent again so often, over about an hour, before it fails.
const mostTimes = 10

// pauseBefore says how long a Dispatch waits when so many for the same thing were lost before it.
func pauseBefore(lost int32) time.Duration {
	if lost <= 1 {
		return 0
	}
	return min(time.Minute<<(lost-2), 10*time.Minute)
}

// SendAgain replaces a Dispatch whose run Hatchet has lost, or ended without a result. It does nothing when that is not
// wanted any more, or while a node is still at work on it: that node will deliver.
func (j *Jobs) SendAgain(ctx context.Context, dispatch uuid.UUID) (again bool, err error) {
	return inTx(ctx, j, func(q *queries.Queries) (bool, error) {
		s, idle, err := lost(ctx, q, dispatch)
		if err != nil || !idle {
			return false, err
		}
		if s.dispatch.Before >= mostTimes {
			return false, s.giveUp(ctx, q, "internal", nil)
		}
		if err := q.StopLost(ctx, dispatch); err != nil {
			return false, err
		}
		if err := q.SendAgain(ctx, queries.SendAgainParams{ID: dispatch, Seconds: pauseBefore(s.dispatch.Before + 1).Seconds()}); err != nil {
			return false, err
		}
		return true, q.Wake(ctx)
	})
}

// RunFailed notes that a run has failed for good: Hatchet has tried as often as the task allows. The last Attempt says why.
func (j *Jobs) RunFailed(ctx context.Context, dispatch uuid.UUID) (failed bool, err error) {
	return inTx(ctx, j, func(q *queries.Queries) (bool, error) {
		s, idle, err := lost(ctx, q, dispatch)
		if err != nil || !idle {
			return false, err
		}
		code, build := "internal", (*string)(nil)
		last, err := maybe(q.LastAttempt(ctx, dispatch))
		if err != nil {
			return false, err
		}
		if last != nil && last.Error != nil && *last.Error != stopped {
			code, build = *last.Error, &last.Build
		}
		return true, s.giveUp(ctx, q, code, build)
	})
}

// lost locks what a Dispatch is for. idle: it is still to be done, and no node is at work on it.
func lost(ctx context.Context, q *queries.Queries, dispatch uuid.UUID) (s subject, idle bool, err error) {
	if s, err = lock(ctx, q, dispatch); err != nil || !s.open || s.dispatch.Stopped != nil {
		return s, false, err
	}
	atWork, err := q.AtWork(ctx, dispatch)
	return s, !atWork, err
}

// giveUp ends a Dispatch that will bring nothing, and with it what it is for, unless another copy of it is under way.
func (s subject) giveUp(ctx context.Context, q *queries.Queries, code string, build *string) error {
	if err := q.StopLost(ctx, s.dispatch.ID); err != nil {
		return err
	}
	if s.thing.job == nil {
		others, err := q.CopiesUnderWay(ctx, queries.CopiesUnderWayParams{Work: s.thing.work, Rendering: s.thing.rendering})
		if err != nil || len(others) > 0 {
			return err
		}
	}
	return s.fail(ctx, q, code, true, build, nil)
}
