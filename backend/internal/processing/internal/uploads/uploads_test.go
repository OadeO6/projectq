package uploads

import (
	"context"
	"errors"
	"testing"
	"time"

	"github.com/google/uuid"
	"github.com/jackc/pgx/v5/pgxpool"

	"projectq/backend/internal/dbtest"
	"projectq/backend/internal/logging"
	"projectq/backend/internal/processing/internal/jobs"
	"projectq/backend/internal/store"
	"projectq/backend/internal/store/storetest"
)

type world struct {
	*testing.T
	u      *Uploads
	pool   *pgxpool.Pool
	bucket *storetest.Bucket
}

func newWorld(t *testing.T) world {
	pool, bucket := dbtest.New(t), storetest.New(t)
	return world{t, New(pool, jobs.New(pool, false), store.New(bucket.Settings), logging.Discard()), pool, bucket}
}

// job waits for ten bytes of audio, and was made so long ago.
func (w world) job(age string) (id uuid.UUID, want jobs.Expected) {
	w.Helper()
	c, err := w.u.jobs.Create(w.Context(), jobs.Request{Product: "app", IdempotencyKey: uuid.NewString(), Mode: "cpu", Priority: jobs.Normal,
		File: &jobs.File{Bytes: 10, Type: "audio/mp4"}, Sources: []string{"pickthall"}})
	if err == nil {
		_, err = w.pool.Exec(w.Context(), `update processing.jobs set created = created - $2::text::interval where id = $1`, c.Job, age)
	}
	if err != nil {
		w.Fatal(err)
	}
	return c.Job, jobs.Expected{Key: "uploads/" + c.Upload.String(), Bytes: 10, Type: "audio/mp4"}
}

func (w world) is(id uuid.UUID, want string) {
	w.Helper()
	var state string
	var dispatches int
	if err := w.pool.QueryRow(w.Context(), `select state, (select count(*) from processing.dispatches where job = j.id) from processing.jobs j where id = $1`, id).
		Scan(&state, &dispatches); err != nil || state != want || (dispatches == 1) != (want == "checking") {
		w.Errorf("%s with %d Dispatches, want %s (%v)", state, dispatches, want, err)
	}
}

func TestArrived(t *testing.T) {
	w := newWorld(t)
	job, want := w.job("0")
	if err := w.u.Arrived(t.Context(), job, want); !errors.Is(err, ErrMissing) {
		t.Errorf("before it is there: %v", err)
	}
	for _, other := range [][2]string{{"audio/mp4", "123456789"}, {"audio/mpeg", "0123456789"}} {
		w.bucket.Put(want.Key, other[0], other[1])
		if err := w.u.Arrived(t.Context(), job, want); !errors.Is(err, ErrOther) {
			t.Errorf("%v: %v", other, err)
		}
	}
	w.bucket.Put(want.Key, "audio/mp4", "0123456789")
	w.bucket.Away(true)
	if err := w.u.Arrived(t.Context(), job, want); err == nil || errors.Is(err, ErrMissing) {
		t.Errorf("while storage is away: %v", err)
	}
	w.is(job, "waiting_for_upload")
	w.bucket.Away(false)
	for range 2 { // said twice
		if err := w.u.Arrived(t.Context(), job, want); err != nil {
			t.Error(err)
		}
	}
	w.is(job, "checking")
}

// Storage takes the question and never answers. The loop must not wait for ever: it holds the lock, so no other copy of the
// backend would look either.
func TestStorageThatHangs(t *testing.T) {
	was := answer
	answer = 200 * time.Millisecond
	defer func() { answer = was }()
	w := newWorld(t)
	never, _ := w.job("91 minutes")
	untold, want := w.job("1 minute")
	w.bucket.Put(want.Key, want.Type, "0123456789")
	stop := w.bucket.Hang()
	defer stop()
	begin := time.Now()
	if w.u.round(context.Background()); !w.u.away || time.Since(begin) > 20*time.Second {
		t.Errorf("away: %v, after %v", w.u.away, time.Since(begin))
	}
	w.is(never, "waiting_for_upload")
	stop()
	w.u.round(context.Background()) // behind the one that brought the error
	w.is(untold, "checking")
	w.is(never, "waiting_for_upload")
	w.u.round(context.Background()) // and then from the beginning
	w.is(never, "expired")
}

func TestRound(t *testing.T) {
	w := newWorld(t)
	just, a := w.job("0")
	untold, b := w.job("1 minute")
	never, _ := w.job("91 minutes")
	late, c := w.job("91 minutes")
	slow, _ := w.job("89 minutes") // its address is over, and a large file may still be on its way
	other, d := w.job("91 minutes")
	for _, want := range []jobs.Expected{a, b, c} {
		w.bucket.Put(want.Key, want.Type, "0123456789")
	}
	w.bucket.Put(d.Key, d.Type, "another size")

	w.bucket.Away(true)
	if next := w.u.round(context.Background()); next.In != every || !w.u.away {
		t.Errorf("while storage is away: %+v", next)
	}
	w.is(never, "waiting_for_upload") // the file may be there: nobody could look
	w.is(untold, "waiting_for_upload")
	w.bucket.Away(false)
	w.u.round(context.Background()) // behind the one that brought the error
	w.u.round(context.Background())
	if w.u.away {
		t.Error("storage is back")
	}
	for id, want := range map[uuid.UUID]string{just: "waiting_for_upload", untold: "checking", never: "expired", late: "checking", slow: "waiting_for_upload", other: "expired"} {
		w.is(id, want)
	}
}

func TestMoreThanOneBatch(t *testing.T) {
	w := newWorld(t)
	for range batch + 1 {
		w.job("2 hours")
	}
	w.u.round(context.Background())
	var left int
	if err := w.pool.QueryRow(t.Context(), `select count(*) from processing.jobs where state <> 'expired'`).Scan(&left); err != nil || left != 0 {
		t.Errorf("%d were passed by (%v)", left, err)
	}
}
