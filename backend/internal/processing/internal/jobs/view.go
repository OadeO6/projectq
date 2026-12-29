package jobs

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"slices"
	"strconv"
	"strings"
	"time"

	"github.com/google/uuid"

	"projectq/backend/internal/contract"
	"projectq/backend/internal/processing/internal/queries"
)

// View is a job as its caller sees it (docs/api.md). Files are keys: the addresses are made on the way out.
type View struct {
	ID        uuid.UUID
	Reference string
	State     string
	Since     time.Time
	Mode      string
	Priority  Priority
	Audio     *uuid.UUID
	File      *Expected // while it waits for it
	Error     string    // when it failed
	Retryable bool
	Captions  Output

	Created                          time.Time
	Uploaded, Queued, Started, Ended *time.Time
}

// Expected is the file a job waits for.
type Expected struct {
	Key   string
	Bytes int64
	Type  string
}

// Output is what became of the captions. Everything after Sources is there once it is completed.
type Output struct {
	State             string // pending, completed, failed, cancelled
	Sources           []string
	Recognition       uuid.UUID
	Files             map[string]string // by Source
	RecitationPercent float64
	Surahs            []contract.Surah
	Review            contract.Review
	Warnings          []string
	Engine, Build     string
	Mode              string // which one made it: not always the one that was asked for
	Reused            bool
}

// noRecitation is the warning on a job in whose recording nothing was recited: an ordinary answer, not a fault.
const noRecitation = "no_recitation_found"

// outOfStep is the warning that captions may not fit their file: a person should look before they are published.
const outOfStep = "sound_out_of_step"

// View reads a job of a product.
func (j *Jobs) View(ctx context.Context, product string, id uuid.UUID) (View, error) {
	q := queries.New(j.pool)
	r, err := found(q.JobView(ctx, queries.JobViewParams{ID: id, Product: product}))
	if err != nil {
		return View{}, err
	}
	v := View{ID: id, Reference: text(r.Job.Reference), State: r.Job.State, Since: r.Job.Since, Mode: r.Job.Mode, Priority: Priority(r.Job.Priority),
		Audio: r.Job.Audio, Error: text(r.Job.Error), Retryable: r.Job.Retryable != nil && *r.Job.Retryable,
		Created: r.Job.Created, Uploaded: r.Job.Uploaded, Queued: r.Job.Queued, Started: r.Job.Started, Ended: r.Job.Ended,
		Captions: Output{State: r.Output, Sources: r.Sources}}
	if v.State == "waiting_for_upload" {
		v.File = &Expected{Key: *r.UploadKey, Bytes: *r.UploadBytes, Type: *r.UploadType}
	}
	switch r.Output {
	case "pending", "waiting", "rendering":
		v.Captions.State = "pending"
	case "completed":
		return v, v.Captions.completed(ctx, q, r)
	}
	return v, nil
}

func (o *Output) completed(ctx context.Context, q *queries.Queries, r queries.JobViewRow) error {
	files, err := q.Files(ctx, queries.FilesParams{Recognition: *r.Recognition, Sources: r.Sources})
	if err != nil {
		return err
	}
	if len(files) != len(r.Sources) {
		return fmt.Errorf("job %s is completed, and has %d files for %d Sources", r.Job.ID, len(files), len(r.Sources))
	}
	o.Files = make(map[string]string, len(files))
	for _, f := range files {
		o.Files[f.Source] = *f.Key
	}
	// The same in every Source: they come from the Recognition.
	o.RecitationPercent = *files[0].RecitationPercent
	if err := errors.Join(json.Unmarshal(files[0].Surahs, &o.Surahs), json.Unmarshal(files[0].Review, &o.Review)); err != nil {
		return err
	}
	o.Recognition, o.Engine, o.Build, o.Mode = *r.Recognition, text(r.Engine), text(r.Build), text(r.MadeOn)
	o.Reused = r.Work == nil // it never waited for any
	if o.Warnings = r.Warnings; r.Captions != nil && *r.Captions == 0 && !slices.Contains(o.Warnings, noRecitation) {
		o.Warnings = append(o.Warnings, noRecitation)
	}
	if slices.Contains(o.Warnings, outOfStep) { // of this file: the caption file belongs to everybody who has the sound
		o.Review = contract.Review{Needed: true, Reasons: append(o.Review.Reasons, outOfStep)}
	}
	return nil
}

// Changed says whether a job is no longer in the state it was seen in.
func (j *Jobs) Changed(ctx context.Context, seen View) (bool, error) {
	now, err := found(queries.New(j.pool).JobState(ctx, seen.ID))
	if err != nil {
		return false, err
	}
	return now.State != seen.State || !now.Since.Equal(seen.Since), nil
}

// End is how a job ended, and when: what a caller is told about it.
type End struct {
	ID        uuid.UUID
	Job       uuid.UUID
	Reference string
	State     string
	At        time.Time
}

// ErrPlace: not a place in the list of events that we gave.
var ErrPlace = errors.New("not a place in the events")

// Ends are the ends of a product's jobs after a place in the list, and the place behind them. "" is the beginning.
func (j *Jobs) Ends(ctx context.Context, product, after string, most int32) (ends []End, next string, err error) {
	tx, id, err := position(after)
	if err != nil {
		return nil, "", err
	}
	rows, err := queries.New(j.pool).EventsAfter(ctx, queries.EventsAfterParams{Product: product, Tx: tx, ID: id, Most: most})
	if err != nil {
		return nil, "", err
	}
	ends = make([]End, len(rows))
	for i, r := range rows {
		ends[i] = End{ID: r.ID, Job: *r.Job, Reference: text(r.Reference), State: r.Stage, At: r.At}
		tx, id = r.Tx, r.ID
	}
	return ends, tx + "." + id.String(), nil
}

func position(s string) (tx string, id uuid.UUID, err error) {
	if s == "" {
		return "0", uuid.Nil, nil
	}
	tx, rest, _ := strings.Cut(s, ".")
	if _, err := strconv.ParseUint(tx, 10, 64); err != nil {
		return "", uuid.Nil, ErrPlace
	}
	if id, err = uuid.Parse(rest); err != nil {
		return "", uuid.Nil, ErrPlace
	}
	return tx, id, nil
}
