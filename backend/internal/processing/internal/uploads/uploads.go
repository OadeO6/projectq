// Package uploads notices that the file of a job has arrived: when its caller says so, and by itself when nobody does
// (docs/api.md, "The usual flow").
package uploads

import (
	"context"
	"errors"
	"log/slog"
	"time"

	"github.com/google/uuid"
	"github.com/jackc/pgx/v5/pgxpool"

	"projectq/backend/internal/db"
	"projectq/backend/internal/processing/internal/jobs"
	"projectq/backend/internal/processing/internal/queries"
	"projectq/backend/internal/store"
)

const (
	// AddressLife is how long after a job was made its file may begin to come.
	AddressLife = time.Hour
	// patience is when the job expires: a large file that began to come at the last moment still has half an hour.
	patience = 90 * time.Minute
	// early: until then its caller will say so itself.
	early = 30 * time.Second
	every = 30 * time.Second
	batch = 100
)

// answer is how long storage may take to say whether a file is there. Its client has no limit of its own, and a loop that
// waited for ever would keep its lock and end nobody's waiting.
var answer = 10 * time.Second

var (
	// ErrMissing: there is no file yet.
	ErrMissing = errors.New("the file is not in storage")
	// ErrOther: there is one of another size or type. Storage should have refused it.
	ErrOther = errors.New("the file in storage is not the one that was announced")
)

// Uploads looks for files.
type Uploads struct {
	q     *queries.Queries
	jobs  *jobs.Jobs
	files *store.Store
	log   *slog.Logger
	away  bool      // storage did not answer in the last round
	after uuid.UUID // the last job that was looked at
}

// New prepares it; it does not look yet.
func New(pool *pgxpool.Pool, j *jobs.Jobs, files *store.Store, log *slog.Logger) *Uploads {
	return &Uploads{q: queries.New(pool), jobs: j, files: files, log: log}
}

// Arrived looks for the file of a job, and has it prepared when it is there.
func (u *Uploads) Arrived(ctx context.Context, job uuid.UUID, want jobs.Expected) error {
	limited, enough := context.WithTimeout(ctx, answer)
	defer enough()
	there, err := u.files.Look(limited, want.Key)
	switch {
	case err != nil:
		return err
	case there == nil:
		return ErrMissing
	case there.Bytes != want.Bytes || there.Type != want.Type:
		return ErrOther
	}
	return u.jobs.Uploaded(ctx, job, there.Tag)
}

// Loop looks for the files that nobody has told us about, and ends the jobs whose file never came.
func (u *Uploads) Loop() db.Loop { return db.Loop{Name: "processing.uploads", Round: u.round} }

func (u *Uploads) round(ctx context.Context) db.Next {
	err := u.look(ctx)
	if err != nil && !u.away && ctx.Err() == nil {
		u.log.WarnContext(ctx, "cannot look for uploads", "error", err)
	}
	u.away = err != nil
	return db.Next{In: every}
}

// look goes through all of them once. While storage does not answer nothing expires: the file may be there. An error ends
// the round, and the next goes on behind what brought it, so that one job cannot keep the others waiting.
func (u *Uploads) look(ctx context.Context) error {
	for {
		waiting, err := u.q.JobsWithoutFile(ctx, queries.JobsWithoutFileParams{OlderThan: early.Seconds(), After: u.after, Most: batch})
		if err != nil {
			return err
		}
		for _, w := range waiting {
			u.after = w.ID
			err := u.Arrived(ctx, w.ID, jobs.Expected{Key: w.Key, Bytes: w.Bytes, Type: w.Type})
			if errors.Is(err, ErrMissing) || errors.Is(err, ErrOther) {
				if err = nil; w.Age > patience.Seconds() {
					err = u.jobs.Expire(ctx, w.ID)
				}
			}
			if err != nil {
				return err
			}
		}
		if len(waiting) < batch {
			u.after = uuid.Nil
			return nil
		}
	}
}
