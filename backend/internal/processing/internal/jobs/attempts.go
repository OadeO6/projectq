package jobs

import (
	"cmp"
	"context"
	"encoding/json"
	"fmt"
	"maps"
	"slices"
	"strings"
	"time"

	"github.com/google/uuid"

	"projectq/backend/internal/contract"
	"projectq/backend/internal/processing/internal/queries"
)

// subject is what a Dispatch is for, locked: nobody else changes it until this transaction ends.
type subject struct {
	thing
	dispatch  queries.Dispatch
	open      bool // somebody waits for it
	done      bool // it has its result
	job       queries.Job
	audio     queries.Audio
	work      queries.Work
	rendering queries.Rendering
}

func lock(ctx context.Context, q *queries.Queries, dispatch uuid.UUID) (s subject, err error) {
	d, err := found(q.Dispatch(ctx, dispatch))
	if err != nil {
		return s, err
	}
	s.thing = thing{d.Job, d.Work, d.Rendering} // this never changes, so it may be read before the lock
	switch {
	case d.Job != nil:
		if s.job, err = q.LockJob(ctx, *d.Job); err != nil {
			return s, err
		}
		s.done = s.job.Audio != nil
	case d.Work != nil:
		if s.work, err = q.Work(ctx, *d.Work); err != nil {
			return s, err
		}
		if s.audio, err = q.LockAudio(ctx, s.work.Audio); err != nil {
			return s, err
		}
		if s.work, err = q.Work(ctx, *d.Work); err != nil { // as it is now that nobody else changes it
			return s, err
		}
		s.done = s.work.State == "done"
	default:
		if s.rendering, err = q.Rendering(ctx, *d.Rendering); err != nil {
			return s, err
		}
		rec, err := q.Recognition(ctx, s.rendering.Recognition)
		if err != nil {
			return s, err
		}
		if s.audio, err = q.LockAudio(ctx, rec.Audio); err != nil {
			return s, err
		}
		if s.rendering, err = q.Rendering(ctx, *d.Rendering); err != nil {
			return s, err
		}
		s.done = s.rendering.State == "done"
	}
	if s.open, err = q.Wanted(ctx, dispatch); err != nil {
		return s, err
	}
	s.dispatch, err = q.Dispatch(ctx, dispatch) // it may have been stopped while we waited
	return s, err
}

// Order is what a worker is to do. The keys become signed addresses on the way out.
type Order struct {
	Step        string // prepare, recognize, render; none: nothing
	Attempt     uuid.UUID
	Read        string    // the upload; the normalised sound; the Recognition
	Tag         string    // prepare: the upload's content must still be this one
	Write       string    // the normalised sound; the caption file
	Track       string    // prepare: a video's own sound
	Mode        string    // recognize
	Duration    int64     // recognize
	Recognition uuid.UUID // render
	Source      string    // render
}

var unwanted = Order{Step: "none"}

// Start is a worker beginning a Dispatch. The same key again gives the same Attempt.
func (j *Jobs) Start(ctx context.Context, m contract.Start) (Order, error) {
	dispatch, err := uuid.Parse(m.Dispatch)
	if err != nil {
		return Order{}, err
	}
	key, err := uuid.Parse(m.Key)
	if err != nil {
		return Order{}, err
	}
	return inTx(ctx, j, func(q *queries.Queries) (Order, error) {
		s, err := lock(ctx, q, dispatch)
		if err != nil {
			return Order{}, err
		}
		a, err := maybe(q.AttemptByKey(ctx, queries.AttemptByKeyParams{Dispatch: dispatch, Key: key}))
		if err != nil {
			return Order{}, err
		}
		if a == nil && s.dispatch.Stopped != nil || !s.open || a != nil && a.Ended != nil {
			return unwanted, nil
		}
		if a == nil {
			if a, err = s.begin(ctx, q, key, m); err != nil {
				return Order{}, err
			}
		}
		return s.order(ctx, q, *a)
	})
}

func (s subject) begin(ctx context.Context, q *queries.Queries, key uuid.UUID, m contract.Start) (*queries.Attempt, error) {
	a, err := q.InsertAttempt(ctx, queries.InsertAttemptParams{Dispatch: s.dispatch.ID, Key: key, Node: m.Node, Build: m.Build})
	if err != nil {
		return nil, err
	}
	if err := attemptEvent(ctx, q, a.ID, "started", nil, nil); err != nil {
		return nil, err
	}
	if s.thing.work != nil {
		if err := q.BuildSeen(ctx, m.Build); err != nil {
			return nil, err
		}
		if err := q.JobsStarted(ctx, s.thing.work); err != nil {
			return nil, err
		}
	}
	return &a, nil
}

func (s subject) order(ctx context.Context, q *queries.Queries, a queries.Attempt) (Order, error) {
	switch {
	case s.thing.job != nil:
		up, err := q.Upload(ctx, *s.job.Upload)
		return Order{Step: "prepare", Attempt: a.ID, Read: up.Key, Tag: text(up.Tag), Write: soundKey(a.ID), Track: trackKey(up.ID)}, err
	case s.thing.work != nil:
		return Order{Step: "recognize", Attempt: a.ID, Read: s.audio.SoundKey, Mode: *s.dispatch.Mode, Duration: s.audio.Duration}, nil
	}
	rec, err := q.Recognition(ctx, s.rendering.Recognition)
	return Order{Step: "render", Attempt: a.ID, Read: rec.Key, Write: captionsKey(rec.ID, s.rendering.Source, a.Build),
		Recognition: rec.ID, Source: s.rendering.Source}, err
}

// Progress notes that an Attempt is alive and where it is, and says whether it is still wanted. It takes no lock but the
// Attempt's own: it comes often, and decides nothing.
func (j *Jobs) Progress(ctx context.Context, attempt uuid.UUID, m contract.Progress) (wanted bool, err error) {
	at, err := moment(m.At)
	if err != nil {
		return false, err
	}
	return inTx(ctx, j, func(q *queries.Queries) (bool, error) {
		a, err := found(q.LockAttempt(ctx, attempt))
		if err != nil {
			return false, err
		}
		if a.Ended != nil {
			return false, nil
		}
		if m.N > a.N { // not sent twice, nor overtaken by a later one
			if err := q.AttemptHeard(ctx, queries.AttemptHeardParams{ID: attempt, N: m.N, Stage: &m.Stage, Part: m.Part}); err != nil {
				return false, err
			}
			if text(a.Stage) != m.Stage {
				if err := attemptEvent(ctx, q, attempt, m.Stage, at, nil); err != nil {
					return false, err
				}
			}
		}
		return q.Wanted(ctx, a.Dispatch)
	})
}

// Prepared takes the result of a prepare: the job's Audio is known now, and the job moves on.
func (j *Jobs) Prepared(ctx context.Context, attempt uuid.UUID, m contract.PrepareResult) (string, error) {
	at, err := moment(m.At)
	if err != nil {
		return "", err
	}
	return inTx(ctx, j, func(q *queries.Queries) (string, error) {
		a, d, err := attemptOf(ctx, q, attempt)
		if err != nil {
			return "", err
		}
		if d.Job == nil {
			return "", fmt.Errorf("%w: a prepare's result for another step", ErrMismatch)
		}
		if a.Ended != nil {
			return answered(a)
		}
		from, err := q.JobUpload(ctx, *d.Job)
		if err != nil {
			return "", err
		}
		audio, err := q.PreparedAudio(ctx, queries.PreparedAudioParams{SoundHash: m.SoundHash, Duration: m.Duration, Decoder: m.Decoder,
			Upload: *from, SoundKey: soundKey(attempt)})
		if err != nil {
			return "", err
		}
		s, err := lock(ctx, q, d.ID)
		if err != nil {
			return "", err
		}
		if a, err = q.LockAttempt(ctx, attempt); err != nil {
			return "", err
		}
		if a.Ended != nil { // the same message twice at once
			return answered(a)
		}
		up, err := q.Upload(ctx, *from)
		if err != nil {
			return "", err
		}
		out := receive(s.open, up.Audio != nil)
		if err := end(ctx, q, a, out, at); err != nil {
			return "", err
		}
		if out == late {
			return out, nil
		}
		if up.Audio == nil { // one that is prepared again keeps what the first time found
			known := queries.UploadPreparedParams{ID: up.ID, Audio: &audio.ID, Warnings: m.Warnings}
			if m.Track != nil {
				key := trackKey(up.ID)
				known.TrackKey, known.TrackType, known.TrackBytes = &key, &m.Track.Type, &m.Track.Bytes
			}
			if err := q.UploadPrepared(ctx, known); err != nil {
				return "", err
			}
		}
		if out == kept {
			return out, nil
		}
		if err := stop(ctx, q, s.thing, &d.ID); err != nil {
			return "", err
		}
		return out, j.admit(ctx, q, s.job, audio)
	})
}

// slack is how far the length in a Recognition may be from the Audio's: engines round. More is another sound's.
const slack = 100

// Recognized takes the result of a recognize. Its file is in storage already, under the id that NewID gave. The first
// result closes the Work and moves every job on that waits for it. When its own Work was cancelled or has failed
// meanwhile, and new Work was begun for the same sound, that is the one it closes: unless its build was replaced meanwhile.
func (j *Jobs) Recognized(ctx context.Context, attempt, id uuid.UUID, said string, r contract.Recognition) (string, error) {
	return j.about(ctx, attempt, said, func(q *queries.Queries, s subject, a queries.Attempt, at *time.Time) (string, error) {
		if s.thing.work == nil {
			return "", fmt.Errorf("%w: a Recognition for another step", ErrMismatch)
		}
		if a.Ended != nil {
			return answered(a)
		}
		switch off := r.Duration - s.audio.Duration; {
		case r.MadeBy.Build != a.Build:
			return "", fmt.Errorf("%w: made by build %s, and %s was started", ErrMismatch, r.MadeBy.Build, a.Build)
		case r.MadeBy.Mode != *s.dispatch.Mode:
			return "", fmt.Errorf("%w: made on %s, and %s was ordered", ErrMismatch, r.MadeBy.Mode, *s.dispatch.Mode)
		case off < -slack || off > slack:
			return "", fmt.Errorf("%w: %d ms long, and the sound has %d", ErrMismatch, r.Duration, s.audio.Duration)
		}
		closes, have := s.thing.work, s.done // the Work it closes
		if !s.open && !s.done {
			var err error
			if closes, err = maybe(q.OpenWorkFor(ctx, queries.OpenWorkForParams{Audio: s.audio.ID, Build: a.Build})); err != nil {
				return "", err
			}
			if have, err = q.HasRecognition(ctx, queries.HasRecognitionParams{Audio: s.audio.ID, Build: &a.Build}); err != nil {
				return "", err
			}
		}
		out := receive(!s.done && closes != nil, have)
		if err := end(ctx, q, a, out, at); err != nil || out == late {
			return out, err
		}
		if err := q.BuildKnown(ctx, queries.BuildKnownParams{Build: a.Build, Engine: &r.MadeBy.Engine, Models: &r.MadeBy.Models}); err != nil {
			return "", err
		}
		if err := q.InsertRecognition(ctx, queries.InsertRecognitionParams{ID: id, Audio: s.audio.ID, Work: cmp.Or(closes, s.thing.work),
			Build: &a.Build, Mode: s.dispatch.Mode, Node: &a.Node, Key: RecognitionKey(id),
			Captions: int32(len(r.Captions))}); err != nil { //nolint:gosec // a message of 16 MB holds far fewer than 2 billion
			return "", err
		}
		if out == kept {
			return out, nil
		}
		if err := q.EndWork(ctx, queries.EndWorkParams{ID: *closes, State: "done"}); err != nil {
			return "", err
		}
		if err := stop(ctx, q, thing{work: closes}, &s.dispatch.ID); err != nil {
			return "", err
		}
		waiting, err := q.OutputsRecognized(ctx, queries.OutputsRecognizedParams{Work: closes, Recognition: &id})
		if err != nil {
			return "", err
		}
		wanted, jobs := wants{}, make([]uuid.UUID, len(waiting))
		for i, o := range waiting {
			wanted.add(o.Sources, Priority(o.Priority))
			jobs[i] = o.Job
		}
		if err := q.JobsFinishing(ctx, jobs); err != nil {
			return "", err
		}
		return out, render(ctx, q, id, wanted)
	})
}

// render has every Source made that is wanted and not there, and completes the jobs that have all of theirs. The Audio is
// locked.
func render(ctx context.Context, q *queries.Queries, recognition uuid.UUID, wanted wants) error {
	for _, source := range slices.Sorted(maps.Keys(wanted)) {
		have, err := maybe(q.UsableRendering(ctx, queries.UsableRenderingParams{Recognition: recognition, Source: source}))
		switch {
		case err != nil:
			return err
		case have == nil:
			id, err := q.InsertRendering(ctx, queries.InsertRenderingParams{Recognition: recognition, Source: source})
			if err != nil {
				return err
			}
			if err := send(ctx, q, thing{rendering: &id}, "", wanted[source]); err != nil {
				return err
			}
		case have.State == "open":
			if _, _, err := better(ctx, q, thing{rendering: &have.ID}, "", wanted[source]); err != nil {
				return err
			}
		}
	}
	return complete(ctx, q, recognition)
}

// Captions is the key of a Recognition's caption file in a Source. "": it is being made, from now on if nobody had asked
// for it yet (R14). One that could not be made is tried again a minute later, not at every question.
func (j *Jobs) Captions(ctx context.Context, recognition uuid.UUID, source string) (key string, err error) {
	q := queries.New(j.pool)
	which := queries.UsableRenderingParams{Recognition: recognition, Source: source}
	if have, err := maybe(q.UsableRendering(ctx, which)); err != nil || have != nil && have.Key != nil {
		return text(orNil(have)), err // nearly always: nothing to lock
	}
	return inTx(ctx, j, func(q *queries.Queries) (string, error) {
		rec, err := found(q.Recognition(ctx, recognition))
		if err != nil {
			return "", err
		}
		if _, err := q.LockAudio(ctx, rec.Audio); err != nil {
			return "", err
		}
		have, err := maybe(q.UsableRendering(ctx, which))
		if err != nil || have != nil && have.Key != nil {
			return text(orNil(have)), err
		}
		if have == nil {
			if failed, err := q.RenderingJustFailed(ctx, queries.RenderingJustFailedParams(which)); err != nil || failed {
				return "", cmp.Or(err, ErrRender)
			}
		}
		return "", render(ctx, q, recognition, wants{source: Waiting})
	})
}

func orNil(r *queries.UsableRenderingRow) *string {
	if r == nil {
		return nil
	}
	return r.Key
}

func complete(ctx context.Context, q *queries.Queries, recognition uuid.UUID) error {
	jobs, err := q.OutputsRendered(ctx, &recognition)
	if err != nil || len(jobs) == 0 {
		return err
	}
	return q.JobsCompleted(ctx, jobs)
}

// Rendered takes the result of a render. The caption file is in storage already.
func (j *Jobs) Rendered(ctx context.Context, attempt uuid.UUID, m contract.RenderResult) (string, error) {
	surahs, err := json.Marshal(m.Surahs)
	if err != nil {
		return "", err
	}
	review, err := json.Marshal(m.Review)
	if err != nil {
		return "", err
	}
	return j.about(ctx, attempt, m.At, func(q *queries.Queries, s subject, a queries.Attempt, at *time.Time) (string, error) {
		if s.thing.rendering == nil {
			return "", fmt.Errorf("%w: a caption file for another step", ErrMismatch)
		}
		if a.Ended != nil {
			return answered(a)
		}
		out := receive(s.open, true) // a file that nobody waits for is made again in a moment: never kept
		if err := end(ctx, q, a, out, at); err != nil || out == late {
			return out, err
		}
		key := captionsKey(s.rendering.Recognition, s.rendering.Source, a.Build)
		if err := q.RenderingDone(ctx, queries.RenderingDoneParams{ID: s.rendering.ID, Renderer: &a.Build, Key: &key, Bytes: &m.Bytes,
			Sha256: &m.SHA256, RecitationPercent: &m.RecitationPercent, Surahs: surahs, Review: review}); err != nil {
			return "", err
		}
		if err := stop(ctx, q, s.thing, &s.dispatch.ID); err != nil {
			return "", err
		}
		return out, complete(ctx, q, s.rendering.Recognition)
	})
}

// Failed ends an Attempt without a result. One that no other try can mend also ends its Dispatch, and what that was for.
// After any other, Hatchet tries again, and package dispatch looks when it has given up.
func (j *Jobs) Failed(ctx context.Context, attempt uuid.UUID, m contract.Failure) (string, error) {
	return j.about(ctx, attempt, m.At, func(q *queries.Queries, s subject, a queries.Attempt, at *time.Time) (string, error) {
		if a.Ended != nil {
			return *a.Outcome, nil
		}
		out := accepted
		if s.done {
			out = late
		}
		if err := q.AttemptEnded(ctx, queries.AttemptEndedParams{ID: a.ID, Outcome: &out, Error: &m.Code, Retryable: &m.Retryable}); err != nil {
			return "", err
		}
		// Postgres takes no NUL, and the worker would say it again for ever.
		if err := attemptEvent(ctx, q, a.ID, "failure", at, info{"code": m.Code, "retryable": m.Retryable, "in": m.Stage, "detail": strings.ReplaceAll(m.Detail, "\x00", "")}); err != nil {
			return "", err
		}
		if !s.open || m.Retryable || m.Code == stopped {
			return out, nil
		}
		return out, s.giveUp(ctx, q, m.Code, false, &a.Build)
	})
}

// giveUp ends a Dispatch that will bring nothing. What it is for goes on as long as another copy of it is under way: the
// provider's budget is used up, and a node of ours is at work on the same. Without one, that ends too, and with it every
// job that waits for it. again: would sending the same once more make sense?
//
// While another node is at work on this Dispatch, or one that was silent is back, nothing ends, not even the Dispatch: the
// reconciler comes to it again, and so hears when that node ends without a result.
//
// What is wrong with a file is wrong for every node: that ends its job at once.
func (s subject) giveUp(ctx context.Context, q *queries.Queries, code string, again bool, build *string) error {
	final := s.thing.job != nil && slices.Contains(contract.FileCodes(), code)
	if !final {
		if working, err := s.atWork(ctx, q, false); err != nil || working {
			return err
		}
	}
	if err := q.StopQuietly(ctx, s.dispatch.ID); err != nil {
		return err
	}
	if !final {
		others, err := q.CopiesUnderWay(ctx, queries.CopiesUnderWayParams{Job: s.thing.job, Work: s.thing.work, Rendering: s.thing.rendering, Silence: Silence.Seconds()})
		if err != nil || len(others) > 0 {
			return err
		}
	}
	var jobs []uuid.UUID
	var err error
	switch {
	case s.thing.job != nil:
		jobs = []uuid.UUID{*s.thing.job}
		_, err = q.OutputEnds(ctx, queries.OutputEndsParams{Job: *s.thing.job, State: "failed"})
	case s.thing.work != nil:
		if err = q.EndWork(ctx, queries.EndWorkParams{ID: *s.thing.work, State: "failed", Error: &code, Build: build}); err != nil {
			return err
		}
		jobs, err = q.OutputsWithoutWork(ctx, s.thing.work)
	default:
		if err = q.RenderingFailed(ctx, queries.RenderingFailedParams{ID: *s.thing.rendering, Error: &code}); err != nil {
			return err
		}
		jobs, err = q.OutputsWithoutRendering(ctx, queries.OutputsWithoutRenderingParams{Recognition: &s.rendering.Recognition, Source: s.rendering.Source})
	}
	if err != nil {
		return err
	}
	if err := stop(ctx, q, s.thing, nil); err != nil {
		return err
	}
	public, retryable := shown(code, again)
	return q.JobsFailed(ctx, queries.JobsFailedParams{Jobs: jobs, Error: public, Retryable: retryable, Info: info{"code": code}.bytes()})
}

// Silence is after how long nobody works on an Attempt any more. A worker reports at least every 30 s.
const Silence = 2 * time.Minute

// atWork: is a node working on it? deaf: no report could reach us, so any node that has not ended counts.
func (s subject) atWork(ctx context.Context, q *queries.Queries, deaf bool) (bool, error) {
	return q.AtWork(ctx, queries.AtWorkParams{ID: s.dispatch.ID, Job: s.thing.job, Work: s.thing.work, Rendering: s.thing.rendering, Deaf: deaf,
		Silence: Silence.Seconds()})
}

// Doing is what an Attempt does.
type Doing struct {
	Step string // prepare, recognize, render
	Over bool   // it has ended, with an answer
}

// Whose says what an Attempt does, and that it is this node's. Another node's is unknown to it.
func (j *Jobs) Whose(ctx context.Context, attempt uuid.UUID, node string) (Doing, error) {
	a, err := found(queries.New(j.pool).AttemptAbout(ctx, attempt))
	if err != nil {
		return Doing{}, err
	}
	d := Doing{Step: "render", Over: a.Over}
	switch {
	case a.Node != node:
		return Doing{}, ErrUnknown
	case a.Job != nil:
		d.Step = "prepare"
	case a.Work != nil:
		d.Step = "recognize"
	}
	return d, nil
}

func attemptOf(ctx context.Context, q *queries.Queries, attempt uuid.UUID) (a queries.Attempt, d queries.Dispatch, err error) {
	if a, err = found(q.Attempt(ctx, attempt)); err != nil {
		return a, d, err
	}
	d, err = q.Dispatch(ctx, a.Dispatch)
	return a, d, err
}

// lockFor locks what an Attempt works on, and the Attempt.
func lockFor(ctx context.Context, q *queries.Queries, attempt uuid.UUID) (s subject, a queries.Attempt, err error) {
	if a, _, err = attemptOf(ctx, q, attempt); err != nil {
		return s, a, err
	}
	if s, err = lock(ctx, q, a.Dispatch); err != nil {
		return s, a, err
	}
	a, err = q.LockAttempt(ctx, attempt)
	return s, a, err
}

// about takes what a worker says of an Attempt, at the time that it names, under the lock of what the Attempt is for.
func (j *Jobs) about(ctx context.Context, attempt uuid.UUID, said string,
	take func(q *queries.Queries, s subject, a queries.Attempt, at *time.Time) (string, error)) (string, error) {
	at, err := moment(said)
	if err != nil {
		return "", err
	}
	return inTx(ctx, j, func(q *queries.Queries) (string, error) {
		s, a, err := lockFor(ctx, q, attempt)
		if err != nil {
			return "", err
		}
		return take(q, s, a, at)
	})
}

// answered repeats the answer to a result that was sent before: it was lost on the way.
func answered(a queries.Attempt) (string, error) {
	if a.Error != nil {
		return "", ErrEnded
	}
	return *a.Outcome, nil
}

func end(ctx context.Context, q *queries.Queries, a queries.Attempt, out string, at *time.Time) error {
	if err := q.AttemptEnded(ctx, queries.AttemptEndedParams{ID: a.ID, Outcome: &out}); err != nil {
		return err
	}
	return attemptEvent(ctx, q, a.ID, "result", at, info{"outcome": out})
}

// moment reads a time of the contract.
func moment(s string) (*time.Time, error) {
	t, err := time.Parse(time.RFC3339, s)
	return &t, err
}
