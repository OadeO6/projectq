package jobs

import (
	"context"
	"errors"
	"reflect"
	"time"

	"github.com/google/uuid"

	"projectq/backend/internal/db"
	"projectq/backend/internal/processing/internal/queries"
)

// Request is what a caller asks for. Exactly one of File and Audio is given.
type Request struct {
	Product        string // who asks: idempotency keys are its own
	IdempotencyKey string
	Reference      string // the caller's name for it
	OnBehalfOf     string // the user behind it
	Mode           string
	AllowOtherMode bool
	Priority       Priority
	Force          bool       // process it even if it is known
	File           *File      // will be uploaded
	Audio          *uuid.UUID // one we have already
	Sources        []string   // of the captions; at least one
}

// File is what will be uploaded.
type File struct {
	Bytes int64
	Type  string
	Name  string
}

// Created is a new job, or the one this idempotency key made before.
type Created struct {
	Job    uuid.UUID
	Upload *uuid.UUID
	New    bool
}

// Find is the job that this very request made before. ErrUnknown: none.
func (j *Jobs) Find(ctx context.Context, r Request) (Created, error) {
	return find(ctx, queries.New(j.pool), r)
}

func find(ctx context.Context, q *queries.Queries, r Request) (Created, error) {
	old, err := found(q.JobByKey(ctx, queries.JobByKeyParams{Product: r.Product, IdempotencyKey: r.IdempotencyKey}))
	if err != nil {
		return Created{}, err
	}
	if !reflect.DeepEqual(asked(old), r) {
		return Created{}, ErrConflict
	}
	again := Created{Job: old.Job.ID}
	if r.File != nil { // otherwise the upload it may have by now is another job's
		again.Upload = old.Job.Upload
	}
	return again, nil
}

// Create stores a job. The same key with the same request gives the same job; with another one, ErrConflict.
func (j *Jobs) Create(ctx context.Context, r Request) (Created, error) {
	return inTx(ctx, j, func(q *queries.Queries) (Created, error) {
		if old, err := find(ctx, q, r); !errors.Is(err, ErrUnknown) {
			return old, err
		}
		if runsOn(r.Mode, r.AllowOtherMode, j.gpu) == "gpu" && !j.gpu {
			return Created{}, ErrMode
		}
		var audio queries.Audio
		var upload *uuid.UUID
		var err error
		state := "waiting_for_upload"
		if r.File != nil {
			id, err := q.NewID(ctx)
			if err != nil {
				return Created{}, err
			}
			upload = &id
			err = q.InsertUpload(ctx, queries.InsertUploadParams{ID: id, Key: uploadKey(id), Bytes: r.File.Bytes, Type: r.File.Type, Name: optional(r.File.Name)})
			if err != nil {
				return Created{}, err
			}
		} else {
			state = "checking"
			if audio, err = found(q.LockAudio(ctx, *r.Audio)); err != nil {
				return Created{}, err
			}
		}
		job, err := q.InsertJob(ctx, queries.InsertJobParams{Product: r.Product, IdempotencyKey: r.IdempotencyKey,
			Reference: optional(r.Reference), OnBehalfOf: optional(r.OnBehalfOf), Mode: r.Mode, AllowOtherMode: r.AllowOtherMode,
			Priority: int16(r.Priority), Force: r.Force, AskedAudio: r.Audio, Upload: upload, State: state})
		if db.Taken(err) { // the same request twice at once: start over, and find the other one's job
			return Created{}, db.ErrAgain
		}
		if err != nil {
			return Created{}, err
		}
		if err := q.InsertOutput(ctx, queries.InsertOutputParams{Job: job.ID, Sources: r.Sources}); err != nil {
			return Created{}, err
		}
		if err := jobEvent(ctx, q, job.ID, "created", nil); err != nil {
			return Created{}, err
		}
		if r.Audio != nil {
			err = j.admit(ctx, q, job, audio)
		}
		return Created{Job: job.ID, Upload: upload, New: true}, err
	})
}

// asked is the request that made a job, read back from what was stored.
func asked(s queries.JobByKeyRow) Request {
	r := Request{Product: s.Job.Product, IdempotencyKey: s.Job.IdempotencyKey, Reference: text(s.Job.Reference), OnBehalfOf: text(s.Job.OnBehalfOf),
		Mode: s.Job.Mode, AllowOtherMode: s.Job.AllowOtherMode, Priority: Priority(s.Job.Priority), Force: s.Job.Force,
		Audio: s.Job.AskedAudio, Sources: s.Sources}
	if r.Audio == nil {
		r.File = &File{Bytes: *s.Bytes, Type: *s.Type, Name: text(s.Name)}
	}
	return r
}

// Uploaded says that a job's file is in storage; whoever calls has looked. It is prepared next. Said twice, or for a job
// that has ended meanwhile, it changes nothing. tag is what storage calls the file's content: only that is read from now on.
func (j *Jobs) Uploaded(ctx context.Context, id uuid.UUID, tag string) error {
	_, err := inTx(ctx, j, func(q *queries.Queries) (struct{}, error) {
		job, err := found(q.LockJob(ctx, id))
		if err != nil || job.State != "waiting_for_upload" {
			return struct{}{}, err
		}
		if err := q.UploadArrived(ctx, queries.UploadArrivedParams{ID: *job.Upload, Tag: tag}); err != nil {
			return struct{}{}, err
		}
		if err := q.JobUploaded(ctx, id); err != nil {
			return struct{}{}, err
		}
		if err := jobEvent(ctx, q, id, "uploaded", nil); err != nil {
			return struct{}{}, err
		}
		return struct{}{}, send(ctx, q, thing{job: &id}, "", Priority(job.Priority))
	})
	return err
}

// Cancel ends a job. Its Work stops only when nobody else waits for it. A Rendering goes on: it takes a moment, and the
// next who asks for that Source has its file. A job that has ended stays as it is.
func (j *Jobs) Cancel(ctx context.Context, id uuid.UUID) error {
	_, err := inTx(ctx, j, func(q *queries.Queries) (struct{}, error) {
		audio, err := found(q.JobAudio(ctx, id))
		if err != nil {
			return struct{}{}, err
		}
		if audio != nil {
			if _, err := q.LockAudio(ctx, *audio); err != nil {
				return struct{}{}, err
			}
		}
		job, err := q.LockJob(ctx, id)
		if err != nil || job.Ended != nil {
			return struct{}{}, err
		}
		if audio == nil && job.Audio != nil { // it became known while we waited, and its lock comes before the job's
			return struct{}{}, db.ErrAgain
		}
		work, err := q.OutputEnds(ctx, queries.OutputEndsParams{Job: id, State: "cancelled"})
		if err != nil {
			return struct{}{}, err
		}
		if err := q.JobStopped(ctx, queries.JobStoppedParams{ID: id, State: "cancelled"}); err != nil {
			return struct{}{}, err
		}
		if err := stop(ctx, q, thing{job: &id}, nil); err != nil {
			return struct{}{}, err
		}
		if work == nil {
			return struct{}{}, nil
		}
		if waits, err := q.SomebodyWaits(ctx, work); err != nil || waits {
			return struct{}{}, err
		}
		if err := q.EndWork(ctx, queries.EndWorkParams{ID: *work, State: "cancelled"}); err != nil {
			return struct{}{}, err
		}
		return struct{}{}, stop(ctx, q, thing{work: work}, nil)
	})
	return err
}

// Expire ends a job whose file never came. One that has moved on stays as it is.
func (j *Jobs) Expire(ctx context.Context, id uuid.UUID) error {
	_, err := inTx(ctx, j, func(q *queries.Queries) (struct{}, error) {
		job, err := found(q.LockJob(ctx, id))
		if err != nil || job.State != "waiting_for_upload" {
			return struct{}{}, err
		}
		if _, err := q.OutputEnds(ctx, queries.OutputEndsParams{Job: id, State: "cancelled"}); err != nil {
			return struct{}{}, err
		}
		return struct{}{}, q.JobStopped(ctx, queries.JobStoppedParams{ID: id, State: "expired"})
	})
	return err
}

// SoundDays is how long storage keeps a normalised copy: it can be made again from the upload (docs/storage.md). Work that
// waits longer than this for a node finds its sound gone, and its job fails.
const SoundDays = 7

// soundLife is how long after it was made a copy is relied on. For the day that is left at least, new Work may wait.
const soundLife = (SoundDays - 1) * 24 * time.Hour

// admit moves a job on whose Audio is known and locked: by the rules of docs/data-model.md, "A job arrives".
func (j *Jobs) admit(ctx context.Context, q *queries.Queries, job queries.Job, audio queries.Audio) error {
	mode := runsOn(job.Mode, job.AllowOtherMode, j.gpu)
	var k known
	var err error
	if k.recognition, err = maybe(q.ReusableRecognition(ctx, audio.ID)); err != nil {
		return err
	}
	if k.crashed, err = q.CrashedBefore(ctx, audio.ID); err != nil {
		return err
	}
	if k.work, err = maybe(q.OpenWork(ctx, audio.ID)); err != nil {
		return err
	}
	to := decide(job.Force, k)
	if to == begin && time.Since(audio.SoundMade) > soundLife { // it named an Audio, and nothing was uploaded for it
		if err := q.CheckAgain(ctx, queries.CheckAgainParams{ID: job.ID, Upload: &audio.Upload}); err != nil {
			return err
		}
		return send(ctx, q, thing{job: &job.ID}, "", Priority(job.Priority))
	}
	if err := q.JobKnows(ctx, queries.JobKnowsParams{ID: job.ID, Audio: &audio.ID}); err != nil {
		return err
	}
	switch to {
	case reuse:
		sources, err := q.OutputRecognized(ctx, queries.OutputRecognizedParams{Job: job.ID, Recognition: k.recognition})
		if err != nil {
			return err
		}
		if err := q.JobsFinishing(ctx, []uuid.UUID{job.ID}); err != nil {
			return err
		}
		if err := jobEvent(ctx, q, job.ID, "reused", info{"recognition": k.recognition}); err != nil {
			return err
		}
		wanted := wants{}
		wanted.add(sources, Priority(job.Priority))
		return render(ctx, q, *k.recognition, wanted)
	case refused:
		if _, err := q.OutputEnds(ctx, queries.OutputEndsParams{Job: job.ID, State: "failed"}); err != nil {
			return err
		}
		code, again := shown(engineCrashed, false)
		return q.JobsFailed(ctx, queries.JobsFailedParams{Jobs: []uuid.UUID{job.ID}, Error: code, Retryable: again, Info: info{"code": engineCrashed, "before": true}.bytes()})
	}

	how, atWork := "started", false
	if to == begin {
		id, err := q.InsertWork(ctx, audio.ID)
		if err != nil {
			return err
		}
		k.work = &id
		if err := send(ctx, q, thing{work: k.work}, mode, Priority(job.Priority)); err != nil {
			return err
		}
	} else {
		var sent bool
		if sent, atWork, err = better(ctx, q, thing{work: k.work}, mode, Priority(job.Priority)); err != nil {
			return err
		}
		if how = "joined"; sent {
			how = "joined_and_sent_again"
		}
	}
	if err := q.OutputWaits(ctx, queries.OutputWaitsParams{Job: job.ID, Work: k.work}); err != nil {
		return err
	}
	if err := q.JobQueued(ctx, queries.JobQueuedParams{ID: job.ID, AtWork: atWork}); err != nil {
		return err
	}
	return jobEvent(ctx, q, job.ID, "queued", info{"work": k.work, "how": how})
}

// wants are the Sources that are waited for, each with the priority of the most urgent who does.
type wants map[string]Priority

func (w wants) add(sources []string, p Priority) {
	for _, s := range sources {
		w[s] = max(w[s], p)
	}
}
