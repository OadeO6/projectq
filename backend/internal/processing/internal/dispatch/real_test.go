package dispatch

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"flag"
	"io"
	"net"
	"os"
	"strconv"
	"strings"
	"sync"
	"testing"
	"time"

	"github.com/google/uuid"
	hatchet "github.com/hatchet-dev/hatchet/sdks/go"
	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"
	"github.com/prometheus/client_golang/prometheus"
	"google.golang.org/grpc/credentials/insecure"

	"projectq/backend/internal/config"
	"projectq/backend/internal/contract"
	"projectq/backend/internal/db"
	"projectq/backend/internal/dbtest"
	"projectq/backend/internal/logging"
	"projectq/backend/internal/processing/internal/jobs"
)

var (
	slow = flag.Bool("slow", false, "the outage lasts 2 minutes and not 12 s, and a job must be sent within 1 s and not 5")
	lose = flag.Bool("lose", false, "TestHatchetLosesItsDatabase: somebody destroys Hatchet's database when it says so")
)

// The tests here run against the Hatchet of `make up`. Each has a namespace of its own there, which Hatchet puts in front
// of the tasks' names: so they do not meet each other, nor a worker of somebody else's.

type real struct {
	*testing.T
	space string
}

func realHatchet(t *testing.T) real {
	t.Helper()
	if os.Getenv("TEST_HATCHET_TOKEN_FILE") == "" || os.Getenv("TEST_HATCHET_WORKER_TOKEN_FILE") == "" {
		t.Fatal("this test needs the local setup: run `make up`, then `make check` or `make go`")
	}
	t.Parallel()
	return real{t, "t" + strings.ReplaceAll(uuid.NewString(), "-", "")[:10] + "_"}
}

// client is the backend's. at is where it finds Hatchet's engine; "" for where it is.
func (r real) client(at string) *Client {
	r.Helper()
	more := []hatchet.ClientOpt{hatchet.WithNamespace(r.space)}
	if at != "" {
		host, port, err := net.SplitHostPort(at)
		if err != nil {
			r.Fatal(err)
		}
		n, err := strconv.Atoi(port)
		if err != nil {
			r.Fatal(err)
		}
		more = append(more, hatchet.WithHostPort(host, n))
	}
	c, err := connect(config.Hatchet{Token: config.SecretFile(os.Getenv("TEST_HATCHET_TOKEN_FILE"))}, io.Discard, more...)
	if err != nil {
		r.Fatal(err)
	}
	if at != "" {
		c.reach = func(ctx context.Context) error { return reach(ctx, at, insecure.NewCredentials()) }
	}
	return c
}

type anyInput struct {
	Dispatch string `json:"dispatch"`
	Do       string `json:"do"`
}

// worker runs these tasks. The real workers declare them with the key input.dispatch: one Dispatch is one run.
func (r real) worker(do func(ctx hatchet.Context, task string, in anyInput) (map[string]string, error), key string, tasks ...string) (stop func()) {
	r.Helper()
	token, err := config.SecretFile(os.Getenv("TEST_HATCHET_WORKER_TOKEN_FILE")).Read()
	if err != nil {
		r.Fatal(err)
	}
	c, err := hatchet.NewClient(hatchet.WithToken(token), hatchet.WithTLSConfig(nil), hatchet.WithNamespace(r.space), hatchet.WithClientLogLevel("error"))
	if err != nil {
		r.Fatal(err)
	}
	var flows []hatchet.WorkflowBase
	for _, name := range tasks {
		flows = append(flows, c.NewStandaloneTask(name, func(ctx hatchet.Context, in anyInput) (map[string]string, error) { return do(ctx, name, in) },
			hatchet.WithWorkflowIdempotency(hatchet.IdempotencyConfig{Expression: key, TTL: 24 * time.Hour}),
			hatchet.WithRetries(1), hatchet.WithScheduleTimeout(10*time.Minute), hatchet.WithExecutionTimeout(10*time.Minute)))
	}
	w, err := c.NewWorker("test-"+r.space, hatchet.WithWorkflows(flows...), hatchet.WithSlots(20))
	if err != nil {
		r.Fatal(err)
	}
	end, err := w.Start()
	if err != nil {
		r.Fatal(err)
	}
	stop = sync.OnceFunc(func() { _ = end() })
	r.Cleanup(stop)
	return stop
}

func TestWhatHatchetSaysOfARun(t *testing.T) {
	r := realHatchet(t)
	var mu sync.Mutex
	ran := map[string]int{}
	r.worker(func(ctx hatchet.Context, _ string, in anyInput) (map[string]string, error) {
		mu.Lock()
		ran[in.Dispatch]++
		mu.Unlock()
		switch in.Do {
		case "wait":
			<-ctx.Done()
			return nil, ctx.Err()
		case "fail":
			return nil, os.ErrInvalid
		}
		return map[string]string{}, nil
	}, "input.dispatch", "x")
	c := r.client("")
	begin := time.Now()
	runs, ids := map[string]string{}, map[string]uuid.UUID{}
	for _, do := range []string{"wait", "fail", "end", "cancel"} {
		ids[do] = uuid.New()
		in := anyInput{ids[do].String(), do}
		if do == "cancel" {
			in.Do = "wait"
		}
		run, err := c.Start(t.Context(), "x", in, 2)
		if err != nil {
			t.Fatal(err)
		}
		runs[do] = run
		if again, err := c.Start(t.Context(), "x", in, 2); err != nil || again != run {
			t.Errorf("%s started again: %s %v, want %s", do, again, err, run)
		}
	}
	ids["never"], runs["never"] = uuid.New(), uuid.NewString()
	is := func(do string, want state, within time.Duration) {
		t.Helper()
		var got state
		var err error
		for end := time.Now().Add(10 * within); time.Now().Before(end); time.Sleep(100 * time.Millisecond) { // see within, below
			if got, err = c.state(t.Context(), runs[do]); err == nil && got == want {
				t.Logf("%s is %d after %v", do, got, time.Since(begin).Round(time.Millisecond))
				return
			}
		}
		t.Errorf("%s is %d, %v; want %d", do, got, err, want)
	}
	is("never", unknown, time.Second)
	is("end", over, 20*time.Second)
	is("fail", failed, 40*time.Second)
	is("wait", underWay, time.Second)
	run := uuid.MustParse(runs["cancel"])
	if err := c.cancel(t.Context(), []uuid.UUID{run, uuid.New()}); err != nil { // one of them it does not know
		t.Errorf("cancelling: %v", err)
	}
	is("cancel", over, 20*time.Second)
	if err := c.cancel(t.Context(), []uuid.UUID{run, uuid.MustParse(runs["end"])}); err != nil { // they are over
		t.Errorf("cancelling twice: %v", err)
	}
	all := []uuid.UUID{ids["wait"], ids["fail"], ids["end"], ids["cancel"], ids["never"]}
	var alive map[uuid.UUID]bool
	var err error
	for end := time.Now().Add(200 * time.Second); time.Now().Before(end); time.Sleep(200 * time.Millisecond) {
		if alive, err = c.alive(t.Context(), all, begin); err != nil {
			t.Fatal(err)
		}
		if len(alive) == 1 && alive[ids["wait"]] {
			t.Logf("the list was right after %v", time.Since(begin).Round(time.Millisecond))
			break
		}
	}
	if len(alive) != 1 || !alive[ids["wait"]] {
		t.Errorf("alive: %v, want only %s", alive, ids["wait"])
	}
	_ = c.cancel(context.WithoutCancel(t.Context()), []uuid.UUID{uuid.MustParse(runs["wait"])})
	mu.Lock()
	defer mu.Unlock()
	for do, want := range map[string]int{"wait": 1, "end": 1, "fail": 2} { // it is tried again, once
		if n := ran[ids[do].String()]; n != want {
			t.Errorf("%s ran %d times, want %d", do, n, want)
		}
	}
}

// line stands between the sender and Hatchet's engine, and can fail.
type line struct {
	t       *testing.T
	address string // where the sender connects to
	engine  string

	mu     sync.Mutex
	listen net.Listener
	conns  []net.Conn
	mute   bool // what Hatchet answers is lost
}

func newLine(t *testing.T) *line {
	t.Helper()
	token, err := config.SecretFile(os.Getenv("TEST_HATCHET_TOKEN_FILE")).Read()
	if err != nil {
		t.Fatal(err)
	}
	engine, err := engineAddress(token)
	if err != nil {
		t.Fatal(err)
	}
	l := &line{t: t, address: "127.0.0.1:0", engine: engine}
	l.mend()
	t.Cleanup(l.cut)
	return l
}

func (l *line) mend() {
	l.t.Helper()
	at, err := new(net.ListenConfig).Listen(context.Background(), "tcp", l.address)
	if err != nil {
		l.t.Fatal(err)
	}
	l.mu.Lock()
	defer l.mu.Unlock()
	l.listen, l.address = at, at.Addr().String()
	go func() {
		for {
			from, err := at.Accept()
			if err != nil {
				return
			}
			to, err := new(net.Dialer).DialContext(context.Background(), "tcp", l.engine)
			if err != nil {
				_ = from.Close()
				continue
			}
			l.mu.Lock()
			l.conns = append(l.conns, from, to)
			l.mu.Unlock()
			go func() { _, _ = io.Copy(to, from); _ = to.Close() }()
			go func() { _, _ = io.Copy(answers{l, from}, to); _ = from.Close() }()
		}
	}()
}

// cut ends the connections, and nobody answers any more.
func (l *line) cut() {
	l.mu.Lock()
	defer l.mu.Unlock()
	_ = l.listen.Close()
	for _, c := range l.conns {
		_ = c.Close()
	}
	l.conns, l.mute = nil, false
}

func (l *line) loseAnswers() {
	l.mu.Lock()
	defer l.mu.Unlock()
	l.mute = true
}

type answers struct {
	l  *line
	to net.Conn
}

func (a answers) Write(b []byte) (int, error) {
	a.l.mu.Lock()
	mute := a.l.mute
	a.l.mu.Unlock()
	if mute {
		return len(b), nil
	}
	return a.to.Write(b)
}

// copy runs the loops of one backend on their own pool. The returned function stops it.
func (r real) copy(pool *pgxpool.Pool, c *Client) (stop func()) {
	r.Helper()
	own, err := pgxpool.NewWithConfig(r.Context(), pool.Config())
	if err != nil {
		r.Fatal(err)
	}
	j := jobs.New(own, true)
	ctx, cancel := context.WithCancel(r.Context())
	var loops sync.WaitGroup
	log := logging.New(r.Output(), "backend") // shown when the test fails: why something was not sent
	for _, l := range []db.Loop{NewSender(own, j, c, log).Loop(), NewReconciler(own, j, c, log, prometheus.NewRegistry()).Loop()} {
		loops.Go(func() { l.Run(ctx, own, log) })
	}
	once := sync.OnceFunc(func() { cancel(); loops.Wait(); own.Close() })
	r.Cleanup(once)
	return once
}

func node(j *jobs.Jobs, work func(jobs.Order)) func(hatchet.Context, string, anyInput) (map[string]string, error) {
	return func(ctx hatchet.Context, _ string, in anyInput) (map[string]string, error) {
		return do(ctx, j, work, in)
	}
}

// do does the work of a Dispatch as a real worker does, with an engine that hears nothing. What it has to say it says until
// it is answered: a start with the same key, and the one result that it has.
func do(ctx context.Context, j *jobs.Jobs, work func(jobs.Order), in anyInput) (map[string]string, error) {
	start := contract.Start{Dispatch: in.Dispatch, Key: uuid.NewString(), Node: "n", Build: "b1"}
	o, err := answered(ctx, func() (jobs.Order, error) { return j.Start(ctx, start) })
	if err != nil || o.Step == "none" {
		return nil, err
	}
	work(o)
	out := ""
	switch o.Step {
	case "prepare":
		sum := sha256.Sum256([]byte(o.Read))
		found := contract.PrepareResult{At: at(), SoundHash: hex.EncodeToString(sum[:]), Duration: 1000, Decoder: "f", Warnings: []string{}}
		out, err = answered(ctx, func() (string, error) { return j.Prepared(ctx, o.Attempt, found) })
	case "recognize":
		var id uuid.UUID
		if id, err = answered(ctx, func() (uuid.UUID, error) { return j.NewID(ctx) }); err != nil {
			break
		}
		when, heard := at(), contract.Recognition{Duration: 1000, MadeBy: contract.MadeBy{Engine: "0", Build: "b1", Models: "m", Mode: o.Mode}}
		out, err = answered(ctx, func() (string, error) { return j.Recognized(ctx, o.Attempt, id, when, heard) })
	case "render":
		made := contract.RenderResult{At: at(), Bytes: 1, SHA256: strings.Repeat("0a", 32), Surahs: []contract.Surah{}, Review: contract.Review{Reasons: []string{}}}
		out, err = answered(ctx, func() (string, error) { return j.Rendered(ctx, o.Attempt, made) })
	}
	return map[string]string{"outcome": out}, err
}

func answered[T any](ctx context.Context, say func() (T, error)) (T, error) {
	for {
		if got, err := say(); !dbtest.Cut(err) || ctx.Err() != nil {
			return got, err
		}
	}
}

func nothing(jobs.Order) {}

var tasks = []string{"prepare", "recognize-cpu", "recognize-gpu", "render"}

func number(t *testing.T, pool *pgxpool.Pool, sql string, args ...any) (n int) {
	t.Helper()
	if err := pool.QueryRow(t.Context(), sql, args...).Scan(&n); err != nil {
		t.Fatal(err)
	}
	return n
}

// within waits until something is so, and says how long that took. The limit is what a quiet server needs at the most; a
// busy one gets ten times as much and at least 5 minutes, because it must be right there too, and may be slow: a start that
// Hatchet does not answer takes 10 s, and four in a row were too many for 50 s at a load of 160.
func within(t *testing.T, limit time.Duration, what string, is func() bool) time.Duration {
	t.Helper()
	limit = max(10*limit, 5*time.Minute)
	begin := time.Now()
	for !is() {
		if time.Since(begin) > limit {
			t.Fatalf("not within %v: %s", limit, what)
		}
		time.Sleep(20 * time.Millisecond)
	}
	return time.Since(begin)
}

const (
	notSent     = `select count(*) from processing.dispatches where run is null and stopped is null`
	uploadSent  = `select count(*) from processing.dispatches where job = $1 and (run is not null or stopped is not null)`
	notDone     = `select count(*) from processing.jobs where state <> 'completed'`
	triedTwice  = `select count(*) from (select from processing.attempts a join processing.dispatches d on d.id = a.dispatch group by coalesce(d.job, d.work, d.rendering) having count(*) > 1) x`
	leaderOf    = `select count(pg_terminate_backend(l.pid)) from pg_locks l join pg_database b on b.oid = l.database where b.datname = current_database() and l.locktype = 'advisory' and l.granted and ((l.classid::bigint << 32) | l.objid::bigint) = hashtextextended($1, 0)`
	sentAgain   = `select count(*) from processing.dispatches where before > 0`
	dispatchIDs = `select id::text from processing.dispatches where job = $1`
)

// Two copies of the backend: whichever stored a job, it reaches Hatchet within a second and is done to its end. On a busy
// machine, with everything else running, it is given 5: still a signal, because the round without one comes after 10.
func TestTwoCopiesSendAtOnce(t *testing.T) {
	r := realHatchet(t)
	pool := dbtest.New(t)
	r.worker(node(jobs.New(pool, true), nothing), "input.dispatch", tasks...)
	for range 2 {
		r.copy(pool, r.client(""))
	}
	within(t, 10*time.Second, "one copy leads each loop", func() bool {
		return number(t, pool, `select count(*) from pg_locks l join pg_database b on b.oid = l.database where b.datname = current_database() and l.locktype = 'advisory' and l.granted`) == 2
	})
	time.Sleep(200 * time.Millisecond) // the leader's first round, which looks without a signal
	j := jobs.New(pool, true)          // stores, and does not send
	limit := 5 * time.Second
	if *slow {
		limit = time.Second
	}
	for range 5 {
		job := newJob(t, j, jobs.Waiting, "gpu")
		took := within(t, limit, "it was sent", func() bool { return number(t, pool, uploadSent, job) == 1 })
		t.Logf("sent within %v", took.Round(time.Millisecond))
	}
	within(t, 30*time.Second, "every job is done", func() bool { return number(t, pool, notDone) == 0 })
	if n := number(t, pool, triedTwice); n != 0 {
		t.Errorf("%d things were done twice", n)
	}

	// The connection of the one that sends is cut: the other takes over, or it does so again, and the next job goes out.
	if n := number(t, pool, leaderOf, "processing.sender"); n != 1 {
		t.Fatalf("%d copies held the sender's lock", n)
	}
	newJob(t, j, jobs.Waiting, "cpu")
	took := within(t, 10*time.Second, "a job was sent after the leader's connection was cut", func() bool { return number(t, pool, notSent) == 0 })
	t.Logf("sent after %v", took.Round(time.Millisecond))
	within(t, 30*time.Second, "it is done", func() bool { return number(t, pool, notDone) == 0 })
	if n := number(t, pool, sentAgain); n != 0 {
		t.Errorf("%d were sent again without need", n)
	}
}

func TestAnEngineThatIsSlowIsNotLost(t *testing.T) {
	c := realHatchet(t).client("")
	reached := true
	c.reach = func(context.Context) error {
		if reached {
			return nil
		}
		return errors.New("nobody there")
	}
	over, cancel := context.WithTimeout(t.Context(), 0)
	defer cancel()
	for _, one := range []struct {
		why     string
		ctx     context.Context
		reached bool
		clients int // new ones, in all
	}{
		{"a connection of our own gets through", hurried{t.Context()}, true, 0},
		{"no time was left to ask, which says nothing about Hatchet", over, false, 0},
		{"an outage", hurried{t.Context()}, false, 1},
	} {
		reached = one.reached
		if err := c.CheckEngine(one.ctx); err == nil {
			t.Fatal("it answered in no time")
		}
		reached = true
		if err := c.CheckEngine(t.Context()); err != nil || c.replaced != one.clients {
			t.Errorf("%s: %v, %d new clients, want %d", one.why, err, c.replaced, one.clients)
		}
	}
}

// hurried leaves no time for the first question, and then goes on.
type hurried struct{ context.Context }

func (hurried) Deadline() (time.Time, bool) { return time.Now(), true }

func TestHatchetIsAwayForAWhile(t *testing.T) {
	r := realHatchet(t)
	pool, l := dbtest.New(t), newLine(t)
	r.worker(node(jobs.New(pool, true), nothing), "input.dispatch", tasks...)
	c := r.client(l.address)
	r.copy(pool, c)
	j := jobs.New(pool, true)
	newJob(t, j, jobs.Normal, "cpu")
	within(t, 30*time.Second, "all is well before", func() bool { return number(t, pool, notDone) == 0 })
	l.cut()
	outage := 12 * time.Second
	if *slow {
		outage = 2 * time.Minute
	}
	end := time.Now().Add(outage)
	for range 40 {
		newJob(t, j, jobs.Normal, "cpu")
	}
	time.Sleep(time.Until(end))
	if n := number(t, pool, notSent); n != 40 {
		t.Fatalf("%d of 40 are waiting: Hatchet is not away", n)
	}
	l.mend()
	back := time.Now()
	within(t, time.Minute, "all 40 have gone out", func() bool {
		return number(t, pool, `select count(*) from processing.dispatches where job is not null and run is null and stopped is null`) == 0
	})
	var first, last time.Time
	if err := pool.QueryRow(t.Context(), `select min(sent), max(sent) from processing.dispatches where job is not null and sent > $1`, back).Scan(&first, &last); err != nil {
		t.Fatal(err)
	}
	t.Logf("sent from %v to %v after it was back", first.Sub(back).Round(time.Millisecond), last.Sub(back).Round(time.Millisecond))
	// Within 20 s on a quiet server; 30 s were seen at a load of 64 on 4 cores. Not a failure: they went out, and once.
	within(t, 2*time.Minute, "every job is done", func() bool { return number(t, pool, notDone) == 0 })
	if n := number(t, pool, triedTwice); n != 0 {
		t.Errorf("%d things were done twice", n)
	}
	c.checking.Lock()
	defer c.checking.Unlock()
	if c.replaced != 1 {
		t.Errorf("%d new clients", c.replaced)
	}
}

func TestARunOfWhichWeNeverHeard(t *testing.T) {
	r := realHatchet(t)
	pool, l := dbtest.New(t), newLine(t)
	j := jobs.New(pool, true)
	noted := make(chan struct{}) // the node must not be done before the sender comes by: then there is nothing left to note
	r.worker(node(j, func(jobs.Order) { <-noted }), "input.dispatch", tasks...)

	// A sender was killed after its call and before it wrote the run down.
	killed := newJob(t, j, jobs.Normal, "cpu")
	var dispatch string
	if err := pool.QueryRow(t.Context(), dispatchIDs, killed).Scan(&dispatch); err != nil {
		t.Fatal(err)
	}
	run, err := r.client("").Start(t.Context(), "prepare", contract.PrepareInput{Dispatch: dispatch, Job: killed.String(), Upload: uuid.NewString()}, 2)
	if err != nil {
		t.Fatal(err)
	}
	c := r.client(l.address)
	s := NewSender(pool, j, c, logging.Discard())
	if err := c.CheckEngine(t.Context()); err != nil {
		t.Fatal(err)
	}
	s.round(t.Context())
	is := func(job uuid.UUID, want string) {
		t.Helper()
		var got *string
		if err := pool.QueryRow(t.Context(), `select run from processing.dispatches where job = $1`, job).Scan(&got); err != nil {
			t.Fatal(err)
		}
		if got == nil || *got != want {
			t.Errorf("the run written down is not %s", want)
		}
	}
	is(killed, run)

	// Hatchet saves the run, and its answer is lost on the way.
	lost := newJob(t, j, jobs.Normal, "cpu")
	if err := pool.QueryRow(t.Context(), dispatchIDs, lost).Scan(&dispatch); err != nil {
		t.Fatal(err)
	}
	due, err := s.q.ToSend(t.Context(), batch)
	if err != nil {
		t.Fatal(err)
	}
	l.loseAnswers()
	for _, d := range due {
		if d.ID.String() == dispatch {
			if err := s.start(t.Context(), d); err == nil {
				t.Fatal("the answer was not lost")
			}
		}
	}
	l.cut()
	l.mend()
	within(t, 30*time.Second, "it is sent once more", func() bool { s.round(t.Context()); return number(t, pool, notSent) == 0 })
	if run, err = r.client("").Start(t.Context(), "prepare", contract.PrepareInput{Dispatch: dispatch, Job: lost.String(), Upload: uuid.NewString()}, 2); err != nil {
		t.Fatal(err)
	}
	is(lost, run)
	close(noted)
	within(t, 30*time.Second, "both jobs are done", func() bool { s.round(t.Context()); return number(t, pool, notDone) == 0 })
	if n := number(t, pool, triedTwice); n != 0 {
		t.Errorf("%d things were done twice", n)
	}
}

// A run of a task that no worker has registered yet is taken by Hatchet, and gone.
func TestARunThatHatchetForgets(t *testing.T) {
	r := realHatchet(t)
	pool := dbtest.New(t)
	j, c := jobs.New(pool, true), r.client("")
	s, rec := NewSender(pool, j, c, logging.Discard()), NewReconciler(pool, j, c, logging.Discard(), prometheus.NewRegistry())
	newJob(t, j, jobs.Normal, "cpu")
	if next := s.round(t.Context()); next.Deaf || number(t, pool, notSent) != 0 {
		t.Fatalf("no worker has registered the task yet, and Hatchet takes the run all the same: %+v", next)
	}
	r.worker(node(j, nothing), "input.dispatch", tasks...)
	if _, err := pool.Exec(t.Context(), `update processing.dispatches set sent = sent - interval '1 minute'`); err != nil {
		t.Fatal(err)
	}
	rec.round(t.Context())
	if number(t, pool, sentAgain) != 1 {
		t.Fatal("Hatchet has forgotten the run, and it was not sent again")
	}
	within(t, 30*time.Second, "the job is done", func() bool { s.round(t.Context()); return number(t, pool, notDone) == 0 })
}

// A node works for longer than 2 minutes, reports as it must, and meanwhile Hatchet loses everything: a new one is set up
// from nothing, with new tokens. The node's work must not be done a second time; what nobody had begun is sent again.
//
// Whoever runs this makes Hatchet lose its database when the test says so (docs/operations.md, "Drills"):
//
//	go test ./internal/processing/internal/dispatch -run TestHatchetLosesItsDatabase -lose -v -timeout 10m
func TestHatchetLosesItsDatabase(t *testing.T) {
	if !*lose {
		t.Skip("only by hand: it needs a Hatchet that may be destroyed")
	}
	r := realHatchet(t)
	pool := dbtest.New(t)
	j := jobs.New(pool, true)
	token := func() string {
		b, _ := os.ReadFile(os.Getenv("TEST_HATCHET_TOKEN_FILE"))
		return string(b)
	}
	old := token()
	working := make(chan struct{}, 1)
	long := func(o jobs.Order) {
		working <- struct{}{}
		for n := range int64(9) { // 180 s
			if wanted, err := j.Progress(context.Background(), o.Attempt, contract.Progress{N: n + 1, At: at(), Stage: "acoustic"}); err != nil || !wanted {
				t.Errorf("report %d: wanted %t, %v", n, wanted, err)
			}
			time.Sleep(20 * time.Second)
		}
	}
	// The work goes on by itself, like an engine's process: Hatchet's Go worker ends the program when its token is refused.
	stopWorker := r.worker(func(ctx hatchet.Context, task string, in anyInput) (map[string]string, error) {
		if task == "prepare" {
			return node(j, nothing)(ctx, task, in)
		}
		go func() {
			if _, err := do(context.Background(), j, long, in); err != nil {
				t.Errorf("the long work: %v", err)
			}
		}()
		return nil, nil
	}, "input.dispatch", "prepare", "recognize-cpu")
	stop := r.copy(pool, r.client(""))
	slow := newJob(t, j, jobs.Normal, "cpu")
	<-working
	waiting := newJob(t, j, jobs.Normal, "gpu") // no node takes it
	within(t, time.Minute, "it waits in Hatchet", func() bool {
		return number(t, pool, `select count(*) from processing.dispatches where mode = 'gpu' and run is not null`) == 1
	})
	stopWorker()
	t.Log("LOSE NOW")
	within(t, 4*time.Minute, "there is a new Hatchet", func() bool { return token() != old && token() != "" })
	stop() // the backend is started again with the new token; the node goes on
	c := r.client("")
	within(t, time.Minute, "the new Hatchet answers", func() bool { return c.CheckEngine(t.Context()) == nil })
	t.Log("the backend is back at ", time.Now().UTC().Format("15:04:05.000"))
	r.copy(pool, c)
	r.worker(node(j, nothing), "input.dispatch", tasks...)
	t.Log("the new worker is started at ", time.Now().UTC().Format("15:04:05.000"))
	is := func(job uuid.UUID, want string) func() bool {
		return func() bool {
			return number(t, pool, `select count(*) from processing.jobs where id = $1 and state = $2`, job, want) == 1
		}
	}
	within(t, 3*time.Minute, "the job that waited is done", is(waiting, "completed"))
	within(t, 4*time.Minute, "the long one is done", is(slow, "completed"))
	if n := number(t, pool, `select count(*) from processing.dispatches d join processing.job_outputs o on o.work = d.work where o.job = $1`, slow); n != 1 {
		t.Errorf("the long one was sent %d times", n)
	}
	if n := number(t, pool, triedTwice); n != 0 {
		t.Errorf("%d things were done twice", n)
	}
	// Each time, and how long the run before it had been in Hatchet. Right after the new one is set up a run can go to a
	// task that no worker has registered yet: Hatchet takes it and forgets it.
	rows, err := pool.Query(t.Context(), `select concat_ws(' ', coalesce('recognize-' || n.mode, case when n.job is null then 'render' else 'prepare' end), 'number', n.before,
		'at', to_char(n.created, 'HH24:MI:SS.MS'), 'the run before it was sent at', to_char(o.sent, 'HH24:MI:SS.MS'), 'and Attempts at that:', (select count(*) from processing.attempts a where a.dispatch = o.id))
		from processing.dispatches n join processing.dispatches o on o.before = n.before - 1 and (o.job = n.job or o.work = n.work or o.rendering = n.rendering) where n.before > 0 order by n.created`)
	if err != nil {
		t.Fatal(err)
	}
	again, err := pgx.CollectRows(rows, pgx.RowTo[string])
	if err != nil {
		t.Fatal(err)
	}
	for _, one := range again {
		t.Log("sent again: ", one)
	}
}
