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
// failed, the fault is its own and not Hatchet's: it waits a minute, and after the fifth time what it is for fails. A start
// that nobody answered is not counted in the first hour: a slow Hatchet lets some through and not others, and that says
// nothing about this one. After that it is, or what Hatchet's SDK tries again and again by itself would never come to an
// end: some refusals it takes for a trouble that passes, and all we see of them is that our time is over.
func (j *Jobs) StartFailed(ctx context.Context, dispatch uuid.UUID, answered bool) (own bool, err error) {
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
		n, err := q.StartFailed(ctx, queries.StartFailedParams{ID: dispatch, ItsOwnFault: own, Answered: answered})
		if err != nil || n < mostStarts {
			return own, err
		}
		return own, s.giveUp(ctx, q, "internal", true, nil)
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
// wanted any more, or while a node is still at work on it: that node will deliver. deaf: nodes could not report lately, so
// their silence says nothing.
func (j *Jobs) SendAgain(ctx context.Context, dispatch uuid.UUID, deaf bool) (again bool, err error) {
	return inTx(ctx, j, func(q *queries.Queries) (bool, error) {
		s, idle, err := lost(ctx, q, dispatch, deaf)
		if err != nil || !idle {
			return false, err
		}
		if s.dispatch.Before >= mostTimes {
			return false, s.giveUp(ctx, q, "internal", true, nil)
		}
		if err := q.StopQuietly(ctx, dispatch); err != nil {
			return false, err
		}
		pause := pauseBefore(s.dispatch.Before + 1)
		if err := q.SendAgain(ctx, queries.SendAgainParams{ID: dispatch, Seconds: pause.Seconds()}); err != nil || pause > 0 {
			return err == nil, err
		}
		return true, q.Wake(ctx)
	})
}

// RunFailed notes that a run has failed for good: Hatchet has tried as often as the task allows. The last failure says why.
// deaf: as for SendAgain.
func (j *Jobs) RunFailed(ctx context.Context, dispatch uuid.UUID, deaf bool) (failed bool, err error) {
	return inTx(ctx, j, func(q *queries.Queries) (bool, error) {
		s, idle, err := lost(ctx, q, dispatch, deaf)
		if err != nil || !idle {
			return false, err
		}
		code, build := "internal", (*string)(nil)
		last, err := maybe(q.LastFailure(ctx, queries.LastFailureParams{Job: s.thing.job, Work: s.thing.work, Rendering: s.thing.rendering}))
		if err != nil {
			return false, err
		}
		again := true
		if last != nil {
			code, build, again = *last.Error, &last.Build, *last.Retryable
		}
		return true, s.giveUp(ctx, q, code, again, build)
	})
}

// lost locks what a Dispatch is for. idle: it is still to be done, and no node is at work on it.
func lost(ctx context.Context, q *queries.Queries, dispatch uuid.UUID, deaf bool) (s subject, idle bool, err error) {
	if s, err = lock(ctx, q, dispatch); err != nil || !s.open || s.dispatch.Stopped != nil {
		return s, false, err
	}
	atWork, err := s.atWork(ctx, q, deaf)
	return s, !atWork, err
}
