package jobs

import (
	"context"
	"errors"
	"flag"
	"fmt"
	"hash/fnv"
	"io"
	"math/rand/v2"
	"strings"
	"sync"
	"testing"
	"time"

	"github.com/google/uuid"
	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgconn"
	"github.com/jackc/pgx/v5/pgxpool"

	"projectq/backend/internal/contract"
	"projectq/backend/internal/dbtest"
)

var trial = flag.Bool("trial", false, "TestManyAtOnce with 2,400 jobs on 60 sounds instead of 120 on 6: minutes, on a busy machine")

const callers, nodes = 24, 8

// Many callers, nodes and cancellations at once on few sounds: the trial of spikes/data-model, whole jobs through all
// three steps, against this code. Afterwards the rules of docs/data-model.md must hold. The size of the trial itself:
//
//	go test ./internal/processing/internal/jobs -run TestManyAtOnce -trial -count 3 -timeout 60m
func TestManyAtOnce(t *testing.T) {
	t.Parallel()
	r := &rush{t: t, told: map[string]int{}, seed: rand.Uint64(), jobsEach: 5, force: .2, sounds: 6, crashing: 1}
	if *trial {
		r.jobsEach, r.force, r.sounds, r.crashing = 100, .05, 60, 5
	}
	c := dbtest.New(t).Config()
	c.MaxConns = callers + nodes // nobody waits for a connection: they are to meet inside the database
	pool, err := pgxpool.NewWithConfig(t.Context(), c)
	if err != nil {
		t.Fatal(err)
	}
	defer pool.Close()
	r.j, r.pool = New(pool, true), pool

	start := time.Now()
	// When nothing has happened for 3 minutes, longer than any transaction may last here, something hangs. Then everybody is sent home, and the rules below say what it was.
	working, stop := context.WithCancel(t.Context())
	go func() {
		defer stop()
		var unanswered error // its own question may fail on a busy machine: that alone sends nobody home
		for events, moved := -1, time.Now(); time.Since(moved) < 3*time.Minute; time.Sleep(100 * time.Millisecond) {
			var now int
			if unanswered = pool.QueryRow(working, `select count(*) from processing.events`).Scan(&now); working.Err() != nil {
				return
			}
			if unanswered == nil && now != events {
				events, moved = now, time.Now()
			}
		}
		t.Errorf("nothing has happened for 3 minutes (the last question: %v)", unanswered)
	}()
	var atWork, asking sync.WaitGroup
	for i := range nodes {
		atWork.Go(func() { r.node(working, fmt.Sprintf("node-%d", i), rand.New(rand.NewPCG(r.seed, uint64(1000+i)))) })
	}
	for i := range callers {
		asking.Go(func() { r.caller(working, i, rand.New(rand.NewPCG(r.seed, uint64(i)))) })
	}
	asking.Wait()
	for working.Err() == nil && !t.Failed() && r.count(`select count(*) from processing.dispatches where stopped is null`) > 0 {
		time.Sleep(50 * time.Millisecond) // Renderings that go on after the last job was cancelled
	}
	stop()
	atWork.Wait()
	made := r.count(`select count(*) from processing.jobs`)
	t.Logf("%d jobs on %d sounds in %.1f s (seed %d): %v", made, r.sounds, time.Since(start).Seconds(), r.seed, r.told)
	if made != callers*r.jobsEach {
		t.Errorf("%d jobs, want %d", made, callers*r.jobsEach)
	}
	for _, how := range []string{"accepted", "late", "kept", "none", "crashed", "cancelled", "conflict"} {
		if *trial && r.told[how] == 0 { // the small one may miss a rare one
			t.Errorf("%q never happened: this run proves less than it says", how)
		}
	}
	if n := r.told["cut"]; n > 0 {
		t.Logf("Postgres cut %d connections off, and what was said was said again", n)
		if *trial { // one that waits for a lock for ever is cut off too, and would not be seen
			t.Error("this run proves less than it says: the machine is too busy for the trial")
		}
	}
	r.rules()
}

type rush struct {
	t    *testing.T
	j    *Jobs
	pool *pgxpool.Pool

	seed     uint64
	jobsEach int
	force    float64 // how many of them want it processed again
	sounds   uint32
	crashing uint32 // of the sounds, the first ones crash every engine

	mu   sync.Mutex
	told map[string]int // what happened, and how often
}

func (r *rush) note(what string) {
	r.mu.Lock()
	defer r.mu.Unlock()
	r.told[what]++
}

func (r *rush) count(sql string) (n int) {
	r.t.Helper()
	if _, err := r.untilAnswered(context.Background(), func() error { return r.pool.QueryRow(context.Background(), sql).Scan(&n) }); err != nil {
		r.t.Fatalf("%s: %v", sql, err)
	}
	return n
}

// untilAnswered says the same again when the connection was cut, as real callers and workers do: every move may be made
// twice (docs/system-design.md, "Everything can be repeated"). On a busy machine a transaction runs into its time limit,
// and whoever gave up then would leave a job behind that looks as if it hung.
func (r *rush) untilAnswered(ctx context.Context, say func() error) (repeated bool, err error) {
	for {
		if err = say(); !cut(err) || ctx.Err() != nil {
			return repeated, err
		}
		repeated = true
		r.note("cut")
	}
}

// cut: there was no answer, so nobody knows whether it was done.
func cut(err error) bool {
	var said *pgconn.PgError
	if errors.As(err, &said) {
		return said.Code == "25P04" || strings.HasPrefix(said.Code, "57P") // transaction_timeout; the server ends or begins
	}
	var never *pgconn.ConnectError
	return errors.As(err, &never) || errors.Is(err, io.ErrUnexpectedEOF) || pgconn.Timeout(err)
}

func pick[T any](g *rand.Rand, from ...T) T { return from[g.IntN(len(from))] }

func (r *rush) caller(ctx context.Context, i int, g *rand.Rand) {
	for n := range r.jobsEach {
		if ctx.Err() != nil {
			return
		}
		ask := Request{Product: "app", IdempotencyKey: fmt.Sprintf("%d-%d", i, n), Mode: pick(g, "cpu", "gpu"), Priority: pick(g, Background, Normal, Waiting),
			Force: g.Float64() < r.force, Sources: pick(g, []string{"yusuf_ali"}, []string{"pickthall"}, []string{"yusuf_ali", "pickthall"}),
			File: &File{Bytes: 1000, Type: "audio/mp4"}}
		if g.Float64() < .1 { // one we have already, if there is one
			var audio uuid.UUID
			if err := r.pool.QueryRow(ctx, `select id from processing.audios order by random() limit 1`).Scan(&audio); err == nil {
				ask.File, ask.Audio = nil, &audio
			}
		}
		made := make([]Created, 1+g.IntN(2)) // now and then twice at once
		repeated := make([]bool, len(made))
		var both sync.WaitGroup
		for k := range made {
			both.Go(func() {
				var err error
				if repeated[k], err = r.untilAnswered(ctx, func() (err error) { made[k], err = r.j.Create(ctx, ask); return err }); err != nil && ctx.Err() == nil {
					r.t.Errorf("create: %v", err)
				}
			})
		}
		both.Wait()
		job := made[0].Job
		// Which of the two made it is known only when neither had to ask again.
		if ctx.Err() == nil && len(made) == 2 && (made[1].Job != job || made[0].New == made[1].New && !repeated[0] && !repeated[1]) {
			r.t.Errorf("one key made two jobs: %+v", made)
		}
		if g.Float64() < .05 {
			other := ask
			other.Sources = []string{"another"}
			if _, err := r.untilAnswered(ctx, func() error { _, err := r.j.Create(ctx, other); return err }); !errors.Is(err, ErrConflict) && ctx.Err() == nil {
				r.t.Errorf("another request with the same key: %v", err)
			}
			r.note("conflict")
		}
		if _, err := r.untilAnswered(ctx, func() error { return r.j.Uploaded(ctx, job, "tag") }); err != nil && ctx.Err() == nil {
			r.t.Errorf("uploaded: %v", err)
		}
		r.stay(ctx, job, g.Float64() < .25, g)
	}
}

// stay follows a job to its end. A caller who cancels does so at any moment of the job's life: right away, or once a node
// has begun on one of its steps. Callers who ran ahead of the nodes would only ever cancel what nobody had begun.
func (r *rush) stay(ctx context.Context, job uuid.UUID, cancel bool, g *rand.Rand) {
	begun := g.IntN(4) // on so many Attempts
	for ctx.Err() == nil {
		var ended bool
		var attempts int
		if _, err := r.untilAnswered(ctx, func() error {
			return r.pool.QueryRow(ctx, `select ended is not null, (select count(*) from processing.dispatches d join processing.attempts a on a.dispatch = d.id
			where d.job = j.id or d.work = (select work from processing.job_outputs where job = j.id)) from processing.jobs j where id = $1`, job).Scan(&ended, &attempts)
		}); err != nil {
			if ctx.Err() == nil {
				r.t.Errorf("reading the job: %v", err)
			}
			return
		}
		if cancel && attempts >= begun {
			if _, err := r.untilAnswered(ctx, func() error { return r.j.Cancel(ctx, job) }); err != nil && ctx.Err() == nil {
				r.t.Errorf("cancel: %v", err)
			}
			return
		}
		if ended {
			return
		}
		time.Sleep(time.Duration(5+g.IntN(20)) * time.Millisecond)
	}
}

// node takes whatever is under way, as Hatchet would hand it out, and now and then something that is not any more. Two
// nodes often take the same: that is a node that was cut off, and a run that Hatchet gave to another one.
func (r *rush) node(ctx context.Context, name string, g *rand.Rand) {
	for ctx.Err() == nil {
		var dispatch uuid.UUID
		err := r.pool.QueryRow(ctx, `select id from processing.dispatches where stopped is null or random() < .02 order by random() limit 1`).Scan(&dispatch)
		if errors.Is(err, pgx.ErrNoRows) {
			time.Sleep(2 * time.Millisecond)
			continue
		}
		if cut(err) {
			r.note("cut")
			continue
		}
		if err == nil {
			err = r.work(ctx, name, dispatch, g)
		}
		if err != nil && ctx.Err() == nil {
			r.t.Errorf("%s: %v", name, err)
		}
	}
}

func (r *rush) work(ctx context.Context, name string, dispatch uuid.UUID, g *rand.Rand) error {
	start := contract.Start{Dispatch: dispatch.String(), Key: uuid.NewString(), Node: name, Build: "b1"}
	var order Order
	_, err := r.untilAnswered(ctx, func() (err error) { order, err = r.j.Start(ctx, start); return err })
	if err != nil {
		return fmt.Errorf("start: %w", err)
	}
	if order.Step == "none" {
		r.note("none")
		return nil
	}
	time.Sleep(time.Duration(g.IntN(10)) * time.Millisecond)
	var wanted bool
	_, err = r.untilAnswered(ctx, func() (err error) {
		wanted, err = r.j.Progress(ctx, order.Attempt, contract.Progress{N: 1, At: now(), Stage: "read"})
		return err
	})
	if err != nil {
		return fmt.Errorf("progress: %w", err)
	}
	// deliver says how it ended, until it is answered.
	deliver := func(say func() (string, error)) (out string, err error) {
		_, err = r.untilAnswered(ctx, func() (err error) { out, err = say(); return err })
		return out, err
	}
	if !wanted && g.IntN(2) == 0 { // the other half did not hear it in time, and delivers
		r.note("cancelled")
		return r.said(deliver(func() (string, error) {
			return r.j.Failed(ctx, order.Attempt, contract.Failure{At: now(), Code: "cancelled"})
		}))
	}
	result := func() (string, error) { return r.j.Rendered(ctx, order.Attempt, rendered) }
	switch order.Step {
	case "prepare":
		h := fnv.New32()
		_, _ = h.Write([]byte(order.Read)) // the same upload always has the same sound
		n := h.Sum32() % r.sounds
		result = func() (string, error) { return r.j.Prepared(ctx, order.Attempt, sound(fmt.Sprint(n), length(n))) }
	case "recognize":
		if order.Duration < length(r.crashing) {
			r.note("crashed")
			return r.said(deliver(func() (string, error) {
				return r.j.Failed(ctx, order.Attempt, contract.Failure{At: now(), Code: "engine_crashed"})
			}))
		}
		var file uuid.UUID
		if _, err := r.untilAnswered(ctx, func() (err error) { file, err = r.j.NewID(ctx); return err }); err != nil {
			return err
		}
		result = func() (string, error) {
			return r.j.Recognized(ctx, order.Attempt, file, now(), heard("b1", order.Mode, order.Duration))
		}
	}
	first, err := deliver(result)
	if err == nil && g.IntN(20) == 0 { // the answer was lost: once more
		var again string
		if again, err = deliver(result); err == nil && again != first {
			r.t.Errorf("%s: %q, then %q", order.Step, first, again)
		}
	}
	return r.said(first, err)
}

func (r *rush) said(out string, err error) error {
	if err == nil {
		r.note(out)
	}
	return err
}

func length(n uint32) int64 { return int64(n+1) * 1000 } // tells a node which sound it has

// rules are what must hold when all is over. Each counts what breaks it.
func (r *rush) rules() {
	for rule, broken := range map[string]string{
		"every job has ended": `select count(*) from processing.jobs where ended is null`,
		"each job has ended once, with one notice": `select count(*) from (select j.id from processing.jobs j
			left join processing.events e on e.job = j.id and e.stage in ('completed', 'failed', 'cancelled') group by j.id having count(e.id) <> 1) x`,
		"a completed job has a Recognition of its own Audio, and a file of it in every Source": `select count(*) from processing.jobs j
			join processing.job_outputs o on o.job = j.id left join processing.recognitions r on r.id = o.recognition
			where j.state = 'completed' and (r.id is null or r.audio is distinct from j.audio or exists (select from unnest(o.sources) s(source)
				where not exists (select from processing.renderings x where x.recognition = r.id and x.source = s.source and x.state = 'done')))`,
		"no Audio is processed again without force, or a cancel before it": `select count(*) from processing.works w
			where w.state = 'done' and exists (select from processing.recognitions r where r.audio = w.audio and r.created < w.created)
			and not exists (select from processing.job_outputs o join processing.jobs j on j.id = o.job where o.work = w.id and j.force)`,
		"no job waits for something that has stopped": `select count(*) from processing.job_outputs o left join processing.works w on w.id = o.work
			where o.state = 'waiting' and w.state <> 'open' or o.state in ('pending', 'rendering')`,
		"cancelled Work had nobody left waiting": `select count(*) from processing.works w where w.state = 'cancelled'
			and exists (select from processing.job_outputs o where o.work = w.id and o.state <> 'cancelled')`,
		"a sound that crashes this build is tried once": `select count(*) from (select w.audio from processing.works w where w.state = 'failed'
			and not exists (select from processing.job_outputs o join processing.jobs j on j.id = o.job where o.work = w.id and j.force)
			group by w.audio having count(*) > 1) x`,

		"nothing that has ended is still to be sent": `select count(*) from processing.dispatches where stopped is null`,
		"one result was accepted for each thing":     `select count(*) from (select 1 from processing.attempts a join processing.dispatches d on d.id = a.dispatch where a.outcome = 'accepted' and a.error is null group by coalesce(d.job, d.work, d.rendering) having count(*) > 1) x`,
		"a job's state and its output's agree":       `select count(*) from processing.jobs j join processing.job_outputs o on o.job = j.id where j.state <> o.state`,
		"a Rendering is made once":                   `select count(*) from (select 1 from processing.renderings group by recognition, source having count(*) > 1) x`,
	} {
		if n := r.count(broken); n != 0 {
			r.t.Errorf("BROKEN %d times: %s", n, rule)
		}
	}
}
