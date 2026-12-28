package dispatch

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"slices"
	"strings"
	"sync"
	"testing"
	"time"

	"github.com/google/uuid"
	"github.com/jackc/pgx/v5/pgxpool"
	"github.com/prometheus/client_golang/prometheus"

	"projectq/backend/internal/contract"
	"projectq/backend/internal/db"
	"projectq/backend/internal/dbtest"
	"projectq/backend/internal/logging"
	"projectq/backend/internal/processing/internal/jobs"
	"projectq/backend/internal/tracing"
)

// standIn is a Hatchet that does what a test tells it to. The real one: real_test.go.
type standIn struct {
	mu        sync.Mutex
	away      error
	silent    bool            // it answered when it was asked, and then no more
	refuse    map[string]bool // Dispatches
	slow      map[string]bool // the same: nobody answers in time
	during    func()          // while a run is being started
	noCancel  error
	started   []started
	cancelled []uuid.UUID
	says      map[string]state // of a run; without an entry it is under way
	cannotSay map[string]error
	noList    uuid.UUID // the list fails when it is asked about this Dispatch
	asking    func()    // while it says what became of a run
	listed    bool      // the list knows what is under way; it lags
	asked     int
}

type started struct {
	task, dispatch, trace string
	input                 []byte
	priority              int16
}

func (h *standIn) CheckEngine(context.Context) error { return h.away }

func (h *standIn) Start(ctx context.Context, task string, input any, priority int16) (string, error) {
	h.mu.Lock()
	defer h.mu.Unlock()
	b, err := json.Marshal(input)
	if err != nil {
		return "", err
	}
	var in struct{ Dispatch string }
	if err := json.Unmarshal(b, &in); err != nil {
		return "", err
	}
	if h.during != nil {
		h.during()
	}
	if h.silent {
		return "", context.DeadlineExceeded
	}
	if h.slow[in.Dispatch] {
		return "", context.DeadlineExceeded
	}
	if h.refuse[in.Dispatch] {
		return "", errors.New("refused")
	}
	h.started = append(h.started, started{task, in.Dispatch, tracing.Carry(ctx), b, priority})
	return uuid.NewString(), nil
}

func (h *standIn) alive(_ context.Context, ids []uuid.UUID, _ time.Time) (map[uuid.UUID]bool, error) {
	out := map[uuid.UUID]bool{}
	if slices.Contains(ids, h.noList) {
		return nil, errors.New("a bug of Hatchet's")
	}
	for _, id := range ids {
		out[id] = h.listed
	}
	return out, nil
}

func (h *standIn) state(_ context.Context, run string) (state, error) {
	h.asked++
	if h.asking != nil {
		h.asking()
	}
	return h.says[run], h.cannotSay[run]
}

func (h *standIn) cancel(_ context.Context, runs []uuid.UUID) error {
	if h.noCancel != nil {
		return h.noCancel
	}
	h.cancelled = append(h.cancelled, runs...)
	return nil
}

// bench is a database, the two loops on a stand-in, and short ways to make jobs.
type bench struct {
	*testing.T
	pool   *pgxpool.Pool
	j      *jobs.Jobs
	h      *standIn
	sender *Sender
	rec    *Reconciler
}

func newBench(t *testing.T) *bench {
	t.Parallel()
	pool := dbtest.New(t)
	b := &bench{T: t, pool: pool, j: jobs.New(pool, true), h: &standIn{refuse: map[string]bool{}, says: map[string]state{}}}
	b.sender = NewSender(pool, b.j, nil, logging.Discard())
	b.rec = NewReconciler(pool, b.j, nil, logging.Discard(), prometheus.NewRegistry())
	b.sender.hatchet, b.rec.hatchet = b.h, b.h
	b.hearing(time.Hour)
	return b
}

// hearing: nodes have been able to report for so long.
func (b *bench) hearing(long time.Duration) {
	b.rec.since, b.rec.last = time.Now().Add(-long), time.Now()
}

func (b *bench) ok(err error) {
	b.Helper()
	if err != nil {
		b.Fatal(err)
	}
}

// job is one whose upload is to be prepared.
func (b *bench) job(p jobs.Priority) uuid.UUID {
	b.Helper()
	return newJob(b.T, b.j, p, "cpu")
}

func newJob(t *testing.T, j *jobs.Jobs, p jobs.Priority, mode string) uuid.UUID {
	t.Helper()
	made, err := j.Create(t.Context(), jobs.Request{Product: "app", IdempotencyKey: uuid.NewString(), Mode: mode, Priority: p,
		File: &jobs.File{Bytes: 1, Type: "audio/mp4"}, Sources: []string{"yusuf_ali"}})
	if err == nil {
		err = j.Uploaded(t.Context(), made.Job, "tag")
	}
	if err != nil {
		t.Fatal(err)
	}
	return made.Job
}

func (b *bench) text(sql string, args ...any) (s string) {
	b.Helper()
	b.ok(b.pool.QueryRow(b.Context(), sql, args...).Scan(&s))
	return s
}

func (b *bench) exec(sql string, args ...any) {
	b.Helper()
	_, err := b.pool.Exec(b.Context(), sql, args...)
	b.ok(err)
}

// last is the newest Dispatch of a job.
func (b *bench) last(job uuid.UUID) string {
	b.Helper()
	return b.text(`select id::text from processing.dispatches where job = $1 order by id desc limit 1`, job)
}

func (b *bench) state(job uuid.UUID) string {
	b.Helper()
	return b.text(`select concat_ws(' ', state, error, retryable) from processing.jobs where id = $1`, job)
}

// waiting is for how many whole seconds the oldest Dispatch has waited to be sent.
func (b *bench) waiting() int {
	b.Helper()
	s, err := b.sender.q.OldestToSend(b.Context())
	b.ok(err)
	return int(s)
}

func at() string { return time.Now().UTC().Format(logging.TimeFormat) }

func TestEverythingDueIsSentTheMostUrgentFirst(t *testing.T) {
	b := newBench(t)
	const trace = "00-0af7651916cd43dd8448eb211c80319c-b7ad6b7169203331-01"
	for range together + 2 {
		b.job(jobs.Background)
	}
	high := b.job(jobs.Waiting)
	b.exec(`update processing.dispatches set traceparent = $1 where job = $2`, trace, high)
	if next := b.sender.round(t.Context()); next != (db.Next{In: sendEvery}) {
		t.Errorf("then waits %+v", next)
	}
	all := len(b.h.started)
	is := slices.IndexFunc(b.h.started, func(s started) bool { return s.dispatch == b.last(high) })
	if all != together+3 || is < 0 || is >= together {
		t.Fatalf("%d sent, the urgent one as number %d of those", all, is)
	}
	first := b.h.started[is]
	if first.task != "prepare" || first.priority != 3 || first.trace != trace {
		t.Errorf("sent %+v", first)
	}
	if in, err := contract.Read[contract.PrepareInput](first.input); err != nil || in.Job != high.String() {
		t.Errorf("%s: %v", first.input, err)
	}
	b.sender.round(t.Context())
	if len(b.h.started) != all {
		t.Error("sent twice")
	}

	// The next steps: recognize in its mode, and one render for each Source.
	step := func(dispatch string, build string) jobs.Order {
		t.Helper()
		o, err := b.j.Start(t.Context(), contract.Start{Dispatch: dispatch, Key: uuid.NewString(), Node: "n", Build: build})
		b.ok(err)
		return o
	}
	o := step(first.dispatch, "light")
	_, err := b.j.Prepared(t.Context(), o.Attempt, contract.PrepareResult{At: at(), SoundHash: strings.Repeat("0a", 32), Duration: 1000, Decoder: "f", Warnings: []string{}})
	b.ok(err)
	b.sender.round(t.Context())
	third := b.h.started[all]
	if in, err := contract.Read[contract.RecognizeInput](third.input); third.task != "recognize-cpu" || err != nil || in.Audio != b.text(`select id::text from processing.audios`) {
		t.Errorf("%+v %s: %v", third, third.input, err)
	}
	o = step(third.dispatch, "b1")
	id, err := b.j.NewID(t.Context())
	b.ok(err)
	_, err = b.j.Recognized(t.Context(), o.Attempt, id, at(), contract.Recognition{Duration: 1000, MadeBy: contract.MadeBy{Engine: "0", Build: "b1", Models: "m", Mode: "cpu"}})
	b.ok(err)
	b.sender.round(t.Context())
	fourth := b.h.started[all+1]
	if in, err := contract.Read[contract.RenderInput](fourth.input); fourth.task != "render" || err != nil || in.Recognition != id.String() || in.Source != "yusuf_ali" {
		t.Errorf("%+v %s: %v", fourth, fourth.input, err)
	}
}

func TestWhileHatchetIsAwayTheSenderWaitsLonger(t *testing.T) {
	b := newBench(t)
	b.h.away = errors.New("away")
	for range 3 {
		b.job(jobs.Normal)
	}
	for i, want := range []time.Duration{1, 2, 4, 8, 10, 10} {
		if next := b.sender.round(t.Context()); next != (db.Next{In: want * time.Second, Deaf: true}) {
			t.Errorf("after failure %d: %+v, want %d s", i+1, next, want)
		}
	}
	b.exec(`update processing.dispatches set due = due - interval '90 seconds'`)
	if s := b.waiting(); s < 90 || s > 120 {
		t.Errorf("the oldest has been due for %d s", s)
	}
	b.h.away = nil
	if next := b.sender.round(t.Context()); next != (db.Next{In: sendEvery}) || len(b.h.started) != 3 || b.waiting() != 0 {
		t.Errorf("when it is back: %+v, %d sent, due for %d s", next, len(b.h.started), b.waiting())
	}
	b.h.away = errors.New("away again")
	if next := b.sender.round(t.Context()); next.In != time.Second {
		t.Errorf("the next outage begins with a wait of %v", next.In)
	}
}

func TestOneBadDispatchDoesNotHoldUpTheOthers(t *testing.T) {
	b := newBench(t)
	bad := b.job(jobs.Waiting) // the first in line
	b.h.refuse[b.last(bad)] = true
	for range together {
		b.job(jobs.Normal)
	}
	if next := b.sender.round(t.Context()); next.In != time.Second || len(b.h.started) != together-1 {
		t.Fatalf("a failure ends the round: %+v, %d sent", next, len(b.h.started))
	}
	b.exec(`update processing.dispatches set last_failed = last_failed - interval '1 minute' where job = $1`, bad) // before the others
	for n := 1; n <= 5; n++ {
		if next := b.sender.round(t.Context()); next.Deaf {
			t.Fatalf("round %d: its own fault stopped the sending", n)
		}
		if len(b.h.started) != together+n-1 {
			t.Fatalf("round %d: %d others went out", n, len(b.h.started))
		}
		if n == 5 {
			break
		}
		b.exec(`update processing.dispatches set created = now() - interval '90 seconds' where job = $1`, bad)
		if s := b.waiting(); b.state(bad) != "checking" || s < 90 { // the alarm hears of it, though it is not due now
			t.Fatalf("after %d times: %s, has waited for %d s", n, b.state(bad), s)
		}
		if s := b.text(`select round(extract(epoch from due - last_failed))::text from processing.dispatches where job = $1`, bad); s != "60" {
			t.Fatalf("it is due again %s s after it failed", s)
		}
		b.exec(`update processing.dispatches set due = now(), last_failed = last_failed - interval '1 minute' where job = $1`, bad)
		b.job(jobs.Normal) // others keep going out
	}
	if got := b.state(bad); got != "failed processing_failed t" {
		t.Errorf("after the fifth time: %s", got)
	}
}

// A Hatchet that is short of processor time lets some through and not others.
func TestAStartThatOnlyTakesTooLongNeverFailsAJob(t *testing.T) {
	b := newBench(t)
	slow := b.job(jobs.Waiting)
	b.h.slow = map[string]bool{b.last(slow): true}
	for n := range 8 {
		b.job(jobs.Normal) // these go out
		b.sender.round(t.Context())
		b.exec(`update processing.dispatches set due = now(), last_failed = last_failed - interval '1 minute' where job = $1`, slow)
		if got := b.state(slow); got != "checking" {
			t.Fatalf("after %d times: %s", n+1, got)
		}
	}
	b.h.slow, b.h.refuse[b.last(slow)] = nil, true
	b.job(jobs.Normal)
	b.sender.round(t.Context())
	if got := b.state(slow); got != "checking" {
		t.Fatalf("a single refusal after them: %s", got)
	}
	b.h.refuse = map[string]bool{}
	b.exec(`update processing.dispatches set due = now() where job = $1`, slow)
	b.sender.round(t.Context())
	if n := b.text(`select count(*)::text from processing.dispatches where job = $1 and run is not null`, slow); n != "1" {
		t.Errorf("when Hatchet has time again: %s runs", n)
	}
}

// What the SDK takes for a trouble of Hatchet's it tries again by itself, until our time is over: we never hear that this
// one was refused.
func TestAStartThatIsNeverAnsweredComesToAnEnd(t *testing.T) {
	b := newBench(t)
	job := b.job(jobs.Waiting)
	b.h.slow = map[string]bool{b.last(job): true}
	b.exec(`update processing.dispatches set created = created - interval '1 hour' where job = $1`, job)
	rounds := 0
	for ; b.state(job) == "checking" && rounds < 20; rounds++ {
		b.job(jobs.Normal)
		b.sender.round(t.Context())
		b.exec(`update processing.dispatches set due = now(), last_failed = last_failed - interval '1 minute' where job = $1`, job)
	}
	if got := b.state(job); got != "failed processing_failed t" || rounds != 6 { // the first says nothing yet about whose fault it is
		t.Errorf("after an hour and %d rounds: %s", rounds, got)
	}
}

// Without it a job waits for the round that comes every 10 s, and the tests on a slow server would not notice.
func TestTheSenderHearsTheSignal(t *testing.T) {
	if l := newBench(t).sender.Loop(); l.Listen != jobs.Signal {
		t.Errorf("it listens to %q", l.Listen)
	}
}

func TestAGroupOfBadOnesInFrontGoesBehindTheOthers(t *testing.T) {
	b := newBench(t)
	for range together { // as many as are sent at once
		b.h.refuse[b.last(b.job(jobs.Waiting))] = true
	}
	for range 3 {
		b.job(jobs.Background)
	}
	if b.sender.round(t.Context()); len(b.h.started) != 0 {
		t.Fatalf("%d sent: the bad ones were not in front", len(b.h.started))
	}
	if b.sender.round(t.Context()); len(b.h.started) != 3 {
		t.Errorf("%d of 3 others went out", len(b.h.started))
	}
}

func TestABadDispatchAloneKeepsTheAlarmRinging(t *testing.T) {
	b := newBench(t)
	job := b.job(jobs.Normal)
	b.h.refuse[b.last(job)] = true
	cancelled := b.job(jobs.Waiting)
	b.sender.round(t.Context())
	b.ok(b.j.Cancel(t.Context(), cancelled))
	b.exec(`update processing.dispatches set sent = sent - interval '1 hour'`) // long before: nothing goes out any more
	for range 8 {                                                              // nothing says whether it is Hatchet or the Dispatch
		if next := b.sender.round(t.Context()); next.Deaf {
			t.Fatal("whoever comes next has to wait for it")
		}
	}
	if len(b.h.cancelled) != 1 {
		t.Errorf("%d runs cancelled meanwhile", len(b.h.cancelled))
	}
	b.exec(`update processing.dispatches set due = due - interval '2 minutes'`)
	if b.state(job) != "checking" || b.waiting() < 120 {
		t.Errorf("%s, due for %d s", b.state(job), b.waiting())
	}
}

func TestHatchetGoesSilentInTheMiddleOfARound(t *testing.T) {
	b := newBench(t)
	b.job(jobs.Normal)
	b.h.silent = true
	if next := b.sender.round(t.Context()); next != (db.Next{In: time.Second, Deaf: true}) {
		t.Errorf("%+v", next)
	}
}

func TestMoreThanOneBatch(t *testing.T) {
	b := newBench(t)
	const all = batch + 10
	for range all {
		b.job(jobs.Normal)
	}
	b.sender.round(t.Context())
	if len(b.h.started) != all {
		t.Fatalf("%d of %d sent in one round", len(b.h.started), all)
	}
	b.exec(`update processing.dispatches set sent = sent - interval '1 minute'`)
	last := b.text(`select run from processing.dispatches order by id desc limit 1`)
	b.h.says[last] = unknown
	b.rec.round(t.Context())
	if n := b.text(`select count(*)::text from processing.dispatches where before = 1`); n != "1" || b.h.asked != all {
		t.Errorf("asked about %d of %d runs, and the last one, which was lost, was sent again %s times", b.h.asked, all, n)
	}
}

func TestAListThatFailsKeepsNobodyElseFromIt(t *testing.T) {
	b := newBench(t)
	for range batch + 1 {
		b.job(jobs.Normal)
	}
	b.sender.round(t.Context())
	b.exec(`update processing.dispatches set sent = sent - interval '1 minute'`)
	b.h.noList = uuid.MustParse(b.text(`select id::text from processing.dispatches order by id limit 1`))
	b.h.says[b.text(`select run from processing.dispatches order by id desc limit 1`)] = unknown
	b.rec.round(t.Context())
	b.rec.round(t.Context())
	if n := b.text(`select count(*)::text from processing.dispatches where before = 1`); n != "1" {
		t.Error("the one behind the first hundred was lost, and not sent again")
	}
}

func TestWhatIsCancelledIsNotSent(t *testing.T) {
	b := newBench(t)
	job := b.job(jobs.Normal)
	b.exec(`update processing.dispatches set due = due - interval '2 minutes'`)
	b.ok(b.j.Cancel(t.Context(), job))
	if b.waiting() != 0 {
		t.Error("it still counts as waiting")
	}
	b.sender.round(t.Context())
	if len(b.h.started) != 0 || len(b.h.cancelled) != 0 {
		t.Errorf("sent %v, cancelled %v", b.h.started, b.h.cancelled)
	}

	job = b.job(jobs.Normal)
	b.h.during = func() { b.ok(b.j.Cancel(t.Context(), job)) } // while Hatchet is taking it
	b.h.noCancel = errors.New("the API is away")
	if next := b.sender.round(t.Context()); next.Deaf {
		t.Error("cancelling failed, and that stopped the sending")
	}
	b.h.during, b.h.noCancel = nil, nil
	b.sender.round(t.Context())
	b.sender.round(t.Context())
	if len(b.h.started) != 1 || len(b.h.cancelled) != 1 || b.text(`select run from processing.dispatches where job = $1`, job) != b.h.cancelled[0].String() {
		t.Errorf("sent %v, cancelled %v: its run is to be cancelled, once", b.h.started, b.h.cancelled)
	}
}

func TestARunThatWasLostIsSentAgain(t *testing.T) {
	b := newBench(t)
	job := b.job(jobs.Normal)
	look := func() {
		t.Helper()
		if next := b.rec.round(t.Context()); next.In != lookEvery || b.rec.failing {
			t.Fatalf("%+v %t", next, b.rec.failing)
		}
	}
	b.sender.round(t.Context())
	b.h.says[b.text(`select run from processing.dispatches`)] = unknown
	look()
	if b.h.asked != 0 {
		t.Error("asked right after it was sent, when Hatchet does not report it yet")
	}
	sentLongAgo := func() {
		b.exec(`update processing.dispatches set sent = sent - interval '1 minute' where stopped is null`)
	}
	for lost, want := range []int{0, 60, 120, 240, 480, 600, 600, 600, 600, 600} {
		sentLongAgo()
		look()
		got := b.text(`select concat_ws(' ', before, round(extract(epoch from due - created))) from processing.dispatches where stopped is null`)
		if got != fmt.Sprint(lost+1, " ", want) {
			t.Fatalf("after %d were lost: %s, want it due after %d s", lost+1, got, want)
		}
		if b.state(job) != "checking" {
			t.Fatal(b.state(job))
		}
		b.exec(`update processing.dispatches set due = now() where stopped is null`)
		b.sender.round(t.Context())
		b.h.says[b.text(`select run from processing.dispatches where stopped is null`)] = unknown
	}
	sentLongAgo()
	look()
	if got := b.state(job); got != "failed processing_failed t" {
		t.Errorf("after eleven: %s", got)
	}
	if n := b.text(`select count(*)::text from processing.dispatches`); n != "11" || len(b.h.started) != 11 {
		t.Errorf("%s Dispatches, %d sent", n, len(b.h.started))
	}
	if len(b.h.cancelled) != 0 {
		t.Error("cancelled a run that Hatchet does not know")
	}
}

func TestARunThatNobodyCanAskAboutKeepsNobodyElseFromIt(t *testing.T) {
	b := newBench(t)
	first, second := b.job(jobs.Normal), b.job(jobs.Normal)
	b.sender.round(t.Context())
	b.exec(`update processing.dispatches set sent = sent - interval '1 minute'`)
	run := func(job uuid.UUID) string {
		return b.text(`select run from processing.dispatches where job = $1 and run is not null order by id limit 1`, job)
	}
	b.h.cannotSay = map[string]error{run(first): errors.New("a bug of Hatchet's")}
	b.h.says[run(second)] = unknown
	b.rec.round(t.Context())
	b.rec.round(t.Context())
	if n := b.text(`select count(*)::text from processing.dispatches where job = $1`, second); n != "2" {
		t.Error("the one behind it was lost, and not sent again")
	}
	asked := b.h.asked
	b.rec.round(t.Context())
	if b.h.asked == asked || !b.rec.failing {
		t.Error("it is not asked about any more")
	}
}

func TestWhileHatchetIsAwayTheReconcilerAsksNothing(t *testing.T) {
	b := newBench(t)
	b.job(jobs.Normal)
	b.sender.round(t.Context())
	b.exec(`update processing.dispatches set sent = sent - interval '1 minute'`)
	b.h.away = errors.New("away")
	if b.rec.round(t.Context()); b.h.asked != 0 || !b.rec.failing { // the question is also how its client finds back
		t.Errorf("asked %d times, failing %t", b.h.asked, b.rec.failing)
	}
}

func TestAfterOurOwnAbsenceSilenceSaysNothing(t *testing.T) {
	b := newBench(t)
	job := b.job(jobs.Normal)
	b.sender.round(t.Context())
	_, err := b.j.Start(t.Context(), contract.Start{Dispatch: b.last(job), Key: uuid.NewString(), Node: "n", Build: "light"})
	b.ok(err)
	b.exec(`update processing.dispatches set sent = sent - interval '1 hour'`)
	b.exec(`update processing.attempts set heard = now() - interval '10 minutes'`) // for as long as we were away
	run := b.text(`select run from processing.dispatches`)
	sent := func() string { return b.text(`select count(*)::text from processing.dispatches`) }
	for _, says := range []state{unknown, failed, over} {
		b.h.says[run] = says
		b.rec.since, b.rec.last = time.Time{}, time.Time{} // the program has just started
		b.rec.round(t.Context())
		b.hearing(time.Hour)
		b.rec.last = b.rec.last.Add(-2 * time.Minute) // or our database is back, or we lead again
		b.rec.round(t.Context())
		b.hearing(jobs.Silence - 10*time.Second)
		b.rec.round(t.Context())
		if sent() != "1" || b.state(job) != "checking" {
			t.Fatalf("Hatchet says %d: %s, and the node could not tell us that it is at work", says, b.state(job))
		}
	}
	b.hearing(jobs.Silence)
	b.rec.round(t.Context())
	if sent() != "2" {
		t.Error("it could have reported for 2 minutes, and nobody works on it: not sent again")
	}
}

func TestALongRoundIsNoAbsence(t *testing.T) {
	b := newBench(t)
	b.job(jobs.Normal)
	b.sender.round(t.Context())
	b.exec(`update processing.dispatches set sent = sent - interval '1 minute'`)
	var asked time.Time
	b.h.asking = func() { asked = time.Now() }
	b.rec.round(t.Context())
	if asked.IsZero() || b.rec.last.Before(asked) {
		t.Error("the time without a round is counted from the begin of the last")
	}
}

// two is a job on which one node is silent, and a second one has begun on the Dispatch that replaced the first's.
func (b *bench) two(job uuid.UUID) (slow, second jobs.Order) {
	b.Helper()
	start := func() jobs.Order {
		b.sender.round(b.Context())
		b.exec(`update processing.dispatches set sent = sent - interval '1 minute'`)
		o, err := b.j.Start(b.Context(), contract.Start{Dispatch: b.last(job), Key: uuid.NewString(), Node: "n", Build: "light"})
		b.ok(err)
		return o
	}
	slow = start()
	b.silent(slow)
	b.h.says[b.run(job)] = unknown
	b.rec.round(b.Context()) // and so it is sent again
	return slow, start()
}

func (b *bench) silent(o jobs.Order) {
	b.Helper()
	b.exec(`update processing.attempts set heard = now() - interval '3 minutes' where id = $1`, o.Attempt)
}

// run is that of a job's newest Dispatch.
func (b *bench) run(job uuid.UUID) string {
	b.Helper()
	return b.text(`select run from processing.dispatches where id::text = $1`, b.last(job))
}

func (b *bench) fails(o jobs.Order, code string) {
	b.Helper()
	_, err := b.j.Failed(b.Context(), o.Attempt, contract.Failure{At: at(), Code: code})
	b.ok(err)
}

func TestWhatIsWrongWithAFileEndsItsJobAtOnce(t *testing.T) {
	b := newBench(t)
	job := b.job(jobs.Normal)
	b.sender.round(t.Context())
	node := func() jobs.Order {
		o, err := b.j.Start(t.Context(), contract.Start{Dispatch: b.last(job), Key: uuid.NewString(), Node: "n", Build: "light"})
		b.ok(err)
		return o
	}
	node() // it died a moment ago, and nobody knows
	b.fails(node(), "not_audio")
	if got := b.state(job); got != "failed not_audio f" {
		t.Errorf("the job is %s", got)
	}
}

func TestTheVerdictOfANodeThatWasReplacedIsRemembered(t *testing.T) {
	b := newBench(t)
	job := b.job(jobs.Normal)
	slow, second := b.two(job)
	b.fails(slow, "storage_failed")
	b.silent(second) // and the other dies without a word
	b.h.says[b.run(job)] = failed
	b.rec.round(t.Context())
	if got := b.text(`select info->>'code' from processing.events where job = $1 and stage = 'failed'`, job); got != "storage_failed" {
		t.Errorf("it failed with %s", got)
	}
}

func TestANodeThatWasReplacedDoesNotEndTheJob(t *testing.T) {
	b := newBench(t)
	job := b.job(jobs.Normal)
	slow, second := b.two(job)
	b.fails(slow, "storage_failed") // it is back, only to say so
	if got := b.state(job); got != "checking" {
		t.Fatalf("the job is %s, and another node is at work on it", got)
	}
	out, err := b.j.Prepared(t.Context(), second.Attempt, contract.PrepareResult{At: at(), SoundHash: strings.Repeat("0a", 32), Duration: 1000, Decoder: "f", Warnings: []string{}})
	if out != "accepted" || err != nil {
		t.Errorf("%s, %v", out, err)
	}
}

func TestAVerdictIsRememberedWhileAnotherNodeTries(t *testing.T) {
	b := newBench(t)
	job := b.job(jobs.Normal)
	b.sender.round(t.Context())
	o, err := b.j.Start(t.Context(), contract.Start{Dispatch: b.last(job), Key: uuid.NewString(), Node: "n", Build: "light"})
	b.ok(err)
	_, err = b.j.Prepared(t.Context(), o.Attempt, contract.PrepareResult{At: at(), SoundHash: strings.Repeat("0a", 32), Duration: 1000, Decoder: "f", Warnings: []string{}})
	b.ok(err)
	b.sender.round(t.Context())
	b.exec(`update processing.dispatches set sent = sent - interval '1 minute'`)
	work := b.text(`select id::text from processing.dispatches where work is not null`)
	node := func() jobs.Order {
		o, err := b.j.Start(t.Context(), contract.Start{Dispatch: work, Key: uuid.NewString(), Node: "n", Build: "b1"})
		b.ok(err)
		return o
	}
	first, later := node(), node()
	b.fails(first, "engine_crashed")
	if got := b.state(job); got != "recognising" {
		t.Fatalf("the job is %s, and another node is at work on it", got)
	}
	b.silent(later)
	b.h.says[b.text(`select run from processing.dispatches where id::text = $1`, work)] = failed
	b.rec.round(t.Context())
	if got := b.state(job) + ", " + b.text(`select concat_ws(' ', state, error, build) from processing.works`); got != "failed processing_failed f, failed engine_crashed b1" {
		t.Errorf("the job and its Work: %s", got)
	}
}

func TestANodeThatIsBackKeepsTheJobAlive(t *testing.T) {
	for _, ends := range []string{"it fails", "its run failed", "its run was lost"} {
		t.Run(ends, func(t *testing.T) {
			b := newBench(t)
			job := b.job(jobs.Normal)
			slow, second := b.two(job)
			run := b.run(job)
			if wanted, err := b.j.Progress(t.Context(), slow.Attempt, contract.Progress{N: 1, At: at(), Stage: "read"}); !wanted || err != nil {
				t.Fatalf("the first node is back: wanted %t, %v", wanted, err)
			}

			end := func() {
				t.Helper()
				switch ends {
				case "it fails":
					b.fails(second, "storage_failed")
					b.h.says[run] = failed
				case "its run failed":
					b.silent(second)
					b.h.says[run] = failed
				default:
					b.silent(second)
					b.h.says[run] = unknown
				}
				b.rec.round(t.Context())
			}
			end()
			if n := b.text(`select count(*)::text from processing.dispatches`); b.state(job) != "checking" || n != "2" {
				t.Fatalf("%s, sent %s times, while the first node works on it", b.state(job), n)
			}
			// It falls silent for good: somebody notices.
			b.silent(slow)
			b.rec.round(t.Context())
			want, sent := "failed processing_failed f", "2"
			switch ends {
			case "its run failed":
				want = "failed processing_failed t"
			case "its run was lost":
				want, sent = "checking", "3"
			}
			if n := b.text(`select count(*)::text from processing.dispatches`); b.state(job) != want || n != sent {
				t.Errorf("%s, sent %s times, and nobody works on it any more", b.state(job), n)
			}
		})
	}
}

func TestARunIsLeftAloneWhileANodeIsAtWork(t *testing.T) {
	b := newBench(t)
	job := b.job(jobs.Normal)
	b.sender.round(t.Context())
	b.exec(`update processing.dispatches set sent = sent - interval '1 hour'`)
	run := b.text(`select run from processing.dispatches`)
	b.h.listed = true
	b.rec.round(t.Context())
	if b.h.asked != 0 {
		t.Error("asked about a run that the list has")
	}
	b.h.listed = false // the list lags
	b.rec.round(t.Context())
	if n := b.text(`select count(*)::text from processing.dispatches`); n != "1" || b.h.asked != 1 {
		t.Errorf("%s Dispatches after asking %d times: it is under way", n, b.h.asked)
	}

	o, err := b.j.Start(t.Context(), contract.Start{Dispatch: b.last(job), Key: uuid.NewString(), Node: "n", Build: "light"})
	b.ok(err)
	for _, says := range []state{unknown, failed, over} { // Hatchet's database was lost; the node was cut off from Hatchet alone
		b.h.says[run] = says
		b.exec(`update processing.attempts set heard = now() - interval '115 seconds'`)
		b.rec.round(t.Context())
		if n := b.text(`select count(*)::text from processing.dispatches where stopped is null and before = 0`); n != "1" || b.state(job) != "checking" {
			t.Fatalf("Hatchet says %d: %s, and a node is at work on it", says, b.state(job))
		}
	}
	b.exec(`update processing.attempts set heard = now() - interval '125 seconds'`) // silent for too long
	b.rec.round(t.Context())
	if n := b.text(`select before::text from processing.dispatches where stopped is null`); n != "1" {
		t.Error("nobody works on it, and it was not sent again")
	}
	if wanted, err := b.j.Progress(t.Context(), o.Attempt, contract.Progress{N: 1, At: at(), Stage: "read"}); !wanted || err != nil {
		t.Errorf("the node is back, and may finish: wanted %t, %v", wanted, err)
	}
}

func TestARunThatFailedForGood(t *testing.T) {
	b := newBench(t)
	job := b.job(jobs.Normal)
	b.sender.round(t.Context())
	fail := func(dispatch, code string) {
		t.Helper()
		o, err := b.j.Start(t.Context(), contract.Start{Dispatch: dispatch, Key: uuid.NewString(), Node: "n", Build: "b1"})
		b.ok(err)
		_, err = b.j.Failed(t.Context(), o.Attempt, contract.Failure{At: at(), Code: code, Retryable: true})
		b.ok(err)
	}
	settle := func() {
		t.Helper()
		b.exec(`update processing.dispatches set sent = sent - interval '1 minute' where stopped is null`)
		b.rec.round(t.Context())
	}
	o, err := b.j.Start(t.Context(), contract.Start{Dispatch: b.last(job), Key: uuid.NewString(), Node: "n", Build: "light"})
	b.ok(err)
	_, err = b.j.Prepared(t.Context(), o.Attempt, contract.PrepareResult{At: at(), SoundHash: strings.Repeat("0a", 32), Duration: 1000, Decoder: "f", Warnings: []string{}})
	b.ok(err)
	b.sender.round(t.Context())
	work := `select id::text from processing.dispatches where work is not null and mode = '%s' and stopped is null`
	cpu := b.text(fmt.Sprintf(work, "cpu"))
	fail(cpu, "storage_failed")
	fail(cpu, "engine_crashed")

	// Somebody wants the same on the GPU: that copy goes on when the one on the CPU has failed.
	b.exec(`insert into processing.dispatches (work, mode, priority) select work, 'gpu', 3 from processing.dispatches where id = $1`, cpu)
	b.sender.round(t.Context())
	b.h.says[b.text(`select run from processing.dispatches where id = $1`, cpu)] = failed
	settle()
	if b.state(job) != "recognising" || b.text(`select (stopped is not null)::text from processing.dispatches where id = $1`, cpu) != "true" {
		t.Fatalf("%s: the other copy may still succeed", b.state(job))
	}
	gpu := b.text(fmt.Sprintf(work, "gpu"))
	fail(gpu, "engine_crashed")
	b.h.says[b.text(`select run from processing.dispatches where id = $1`, gpu)] = failed
	settle()
	if got := b.state(job); got != "failed processing_failed f" {
		t.Errorf("the job is %s", got)
	}
	if got := b.text(`select concat_ws(' ', state, error, build) from processing.works`); got != "failed engine_crashed b1" {
		t.Errorf("the Work is %s: the sound that crashed this build is remembered", got)
	}

	stopped := b.job(jobs.Normal) // Hatchet stopped the last try: that is no reason
	b.sender.round(t.Context())
	fail(b.last(stopped), "cancelled")
	b.h.says[b.text(`select run from processing.dispatches where job = $1`, stopped)] = failed
	settle()
	if got := b.text(`select info->>'code' from processing.events where job = $1 and stage = 'failed'`, stopped); got != "internal" {
		t.Errorf("it failed with %s", got)
	}

	silent := b.job(jobs.Normal) // and one whose node said nothing before it died
	b.sender.round(t.Context())
	b.h.says[b.text(`select run from processing.dispatches where job = $1`, silent)] = failed
	settle()
	if got := b.state(silent); got != "failed processing_failed t" {
		t.Errorf("the job is %s", got)
	}
}
