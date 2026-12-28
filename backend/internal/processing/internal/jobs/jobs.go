// Package jobs holds every change to Jobs, Work, Recognitions, Renderings and Dispatches: the rules of docs/data-model.md.
//
// Each exported method is one transaction and one move. What decides something is a plain function in rules.go. The locks
// are always taken in one order: the Audio's row, then the job's, then the Attempt's. Without the Audio's lock a job can
// join Work in the instant it finishes, and wait for ever (record 0010).
//
// Nothing here talks to Hatchet, to storage or to a provider: what must leave the database is a Dispatch or an event, a
// row written with the change, and package dispatch sends it after the commit.
package jobs

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"maps"
	"time"

	"github.com/google/uuid"
	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"

	"projectq/backend/internal/db"
	"projectq/backend/internal/processing/internal/queries"
	"projectq/backend/internal/tracing"
)

// Jobs makes the moves.
type Jobs struct {
	pool *pgxpool.Pool
	gpu  bool // is there an adapter that takes GPU work?
}

// New keeps the pool; it does not use it yet.
func New(pool *pgxpool.Pool, gpu bool) *Jobs { return &Jobs{pool, gpu} }

var (
	// ErrUnknown: no such job, Audio, Dispatch or Attempt.
	ErrUnknown = errors.New("unknown")
	// ErrConflict: this idempotency key was used for a different request.
	ErrConflict = errors.New("the idempotency key belongs to another request")
	// ErrMismatch: a result that does not belong to what the Attempt was given.
	ErrMismatch = errors.New("not what was ordered")
	// ErrEnded: the Attempt ended with a failure, and now brings a result.
	ErrEnded = errors.New("this attempt has ended with a failure")
	// ErrMode: nothing serves the mode that was asked for, and the request does not allow the other one.
	ErrMode = errors.New("nothing serves this mode now")
	// ErrRender: this caption file could not be made a moment ago.
	ErrRender = errors.New("the caption file could not be made")
)

// NewID makes an id for something that is stored before its row: the file of a Recognition.
func (j *Jobs) NewID(ctx context.Context) (uuid.UUID, error) { return queries.New(j.pool).NewID(ctx) }

func inTx[T any](ctx context.Context, j *Jobs, f func(*queries.Queries) (T, error)) (T, error) {
	return db.InTx(ctx, j.pool, func(tx db.DBTX) *queries.Queries { return queries.New(tx) }, f)
}

// found makes ErrUnknown of a row that is not there.
func found[T any](row T, err error) (T, error) {
	if errors.Is(err, pgx.ErrNoRows) {
		err = ErrUnknown
	}
	return row, err
}

// maybe makes nil of a row that is not there.
func maybe[T any](row T, err error) (*T, error) {
	if errors.Is(err, pgx.ErrNoRows) {
		return nil, nil
	}
	if err != nil {
		return nil, err
	}
	return &row, nil
}

// thing is what a Dispatch is for: exactly one of a job, whose upload is prepared, a Work and a Rendering.
type thing struct{ job, work, rendering *uuid.UUID }

// send stores a Dispatch. It goes out after the commit, in the trace of ctx.
func send(ctx context.Context, q *queries.Queries, t thing, mode string, p Priority) error {
	if err := q.InsertDispatch(ctx, queries.InsertDispatchParams{Job: t.job, Work: t.work, Rendering: t.rendering,
		Mode: optional(mode), Priority: int16(p), Traceparent: optional(tracing.Carry(ctx))}); err != nil {
		return err
	}
	return q.Wake(ctx)
}

// stop ends every Dispatch of a thing that has ended. by is the one whose Attempt brought the end: its run ends by itself.
// The runs of the others are cancelled in Hatchet after the commit.
func stop(ctx context.Context, q *queries.Queries, t thing, by *uuid.UUID) error {
	cancel, err := q.StopDispatches(ctx, queries.StopDispatchesParams{Job: t.job, Work: t.work, Rendering: t.rendering, By: by})
	if err != nil || !cancel {
		return err
	}
	return q.Wake(ctx)
}

// better sends a thing again when that places it better for one more who waits. atWork: a node has begun on it.
func better(ctx context.Context, q *queries.Queries, t thing, mode string, p Priority) (sent, atWork bool, err error) {
	rows, err := q.CopiesUnderWay(ctx, queries.CopiesUnderWayParams{Work: t.work, Rendering: t.rendering, Silence: Silence.Seconds()})
	if err != nil {
		return false, false, err
	}
	under := make([]sending, len(rows))
	for i, r := range rows {
		under[i] = sending{id: r.ID, mode: text(r.Mode), priority: Priority(r.Priority), atWork: r.AtWork}
		atWork = atWork || r.AtWork
	}
	to := place(under, mode, p)
	if to == nil {
		return false, atWork, nil
	}
	if err := q.StopThese(ctx, to.instead); err != nil {
		return false, false, err
	}
	return true, atWork, send(ctx, q, t, to.mode, to.priority)
}

// info is what an event says besides its stage. What is empty is left out.
type info map[string]any

func (i info) bytes() []byte {
	maps.DeleteFunc(i, func(_ string, v any) bool { return v == "" })
	if len(i) == 0 {
		return nil
	}
	b, err := json.Marshal(i)
	if err != nil { // only ids, codes and texts are put into one
		panic(err)
	}
	return b
}

func jobEvent(ctx context.Context, q *queries.Queries, job uuid.UUID, stage string, i info) error {
	return q.InsertEvent(ctx, queries.InsertEventParams{Job: &job, Stage: stage, Info: i.bytes()})
}

func attemptEvent(ctx context.Context, q *queries.Queries, attempt uuid.UUID, stage string, at *time.Time, i info) error {
	return q.InsertEvent(ctx, queries.InsertEventParams{Attempt: &attempt, Stage: stage, At: at, Info: i.bytes()})
}

// Where each file lives: docs/storage.md. The database keeps the keys, so that these may change. Storage has rules for
// whatever begins with one of these three (processing.StorageRules).
const (
	Uploads = "uploads/"
	Tracks  = "sound/" // the sound of a video, as it was in it
	Sounds  = "work/"  // the normalised copies
)

func uploadKey(upload uuid.UUID) string { return Uploads + upload.String() }
func trackKey(upload uuid.UUID) string  { return Tracks + upload.String() }
func soundKey(attempt uuid.UUID) string { return Sounds + attempt.String() + ".flac" }

// RecognitionKey is where the file of a Recognition is. It is stored before its row.
func RecognitionKey(recognition uuid.UUID) string {
	return "recognitions/" + recognition.String() + ".json.gz"
}
func captionsKey(recognition uuid.UUID, source, renderer string) string {
	return fmt.Sprintf("captions/%s/%s-%s.json", recognition, source, renderer)
}

func optional(s string) *string {
	if s == "" {
		return nil
	}
	return &s
}

func text(s *string) string {
	if s == nil {
		return ""
	}
	return *s
}
