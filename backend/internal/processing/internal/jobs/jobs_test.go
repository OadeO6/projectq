package jobs

import (
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"fmt"
	"strings"
	"testing"
	"time"

	"github.com/google/go-cmp/cmp"
	"github.com/google/uuid"
	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"

	"projectq/backend/internal/contract"
	"projectq/backend/internal/dbtest"
	"projectq/backend/internal/tracing"
)

func now() string { return time.Now().UTC().Format("2006-01-02T15:04:05.000Z") }

func sound(name string, duration int64) contract.PrepareResult {
	h := sha256.Sum256([]byte(name))
	return contract.PrepareResult{At: now(), SoundHash: hex.EncodeToString(h[:]), Duration: duration, Decoder: "ffmpeg 6.1.1", Warnings: []string{}}
}

func heard(build, mode string, duration int64) contract.Recognition {
	return contract.Recognition{Format: 1, Duration: duration, MadeBy: contract.MadeBy{Engine: "0", Build: build, Models: "m1", Mode: mode}}
}

var rendered = contract.RenderResult{At: now(), Bytes: 1408, SHA256: strings.Repeat("ab", 32), RecitationPercent: 95.7,
	Surahs: []contract.Surah{{Surah: 53, Name: "An-Najm", Ayahs: [2]int{24, 25}}}, Review: contract.Review{Reasons: []string{}}}

// world is a database of its own, and short ways to say what callers and nodes do in it.
type world struct {
	*testing.T
	j    *Jobs
	pool *pgxpool.Pool
	n    int
}

func newWorld(t *testing.T) *world {
	t.Parallel()
	pool := dbtest.New(t)
	return &world{T: t, j: New(pool, true), pool: pool}
}

func (w *world) ok(err error) {
	w.Helper()
	if err != nil {
		w.Fatal(err)
	}
}

// ask is a request for a file; change makes it another one.
func (w *world) ask(change func(*Request)) Request {
	w.n++
	r := Request{Product: "app", IdempotencyKey: fmt.Sprint(w.n), Mode: "cpu", Priority: Normal, File: &File{Bytes: 1000, Type: "audio/mp4"}, Sources: []string{"yusuf_ali"}}
	if change != nil {
		change(&r)
	}
	return r
}

func (w *world) create(change func(*Request)) uuid.UUID {
	w.Helper()
	c, err := w.j.Create(w.Context(), w.ask(change))
	w.ok(err)
	return c.Job
}

// job is a new job whose upload was prepared: it has this sound.
func (w *world) job(name string, change func(*Request)) uuid.UUID {
	w.Helper()
	id := w.create(change)
	w.ok(w.j.Uploaded(w.Context(), id, "tag"))
	w.says(accepted)(w.j.Prepared(w.Context(), w.start(w.only("job", id), "light").Attempt, sound(name, 30020)))
	return id
}

func (w *world) says(want string) func(string, error) {
	w.Helper()
	return func(got string, err error) {
		w.Helper()
		if err != nil || got != want {
			w.Fatalf("answered %q, %v; want %q", got, err, want)
		}
	}
}

type row struct {
	ID       uuid.UUID
	Mode     string
	Priority Priority
	Live     bool
	Cancel   bool
}

// sent are the Dispatches of a job ("job"), a Work ("work") or a Rendering ("rendering"), oldest first.
func (w *world) sent(kind string, id uuid.UUID) []row {
	w.Helper()
	rows, _ := w.pool.Query(w.Context(), `select id, coalesce(mode, ''), priority, stopped is null, cancel from processing.dispatches where `+kind+` = $1 order by id`, id)
	out, err := pgx.CollectRows(rows, pgx.RowToStructByPos[row])
	w.ok(err)
	return out
}

func (w *world) only(kind string, id uuid.UUID) uuid.UUID {
	w.Helper()
	d := w.sent(kind, id)
	if len(d) != 1 || !d[0].Live {
		w.Fatalf("Dispatches: %+v, want one under way", d)
	}
	return d[0].ID
}

// sentToHatchet gives every Dispatch a run, as the sender does.
func (w *world) sentToHatchet() {
	w.exec(`update processing.dispatches set run = gen_random_uuid(), sent = now() where run is null and stopped is null`)
}

func (w *world) start(dispatch uuid.UUID, build string) Order {
	w.Helper()
	o, err := w.j.Start(w.Context(), contract.Start{Dispatch: dispatch.String(), Key: uuid.NewString(), Node: "n1", Build: build})
	w.ok(err)
	return o
}

func (w *world) recognized(o Order, build string) (string, error) {
	w.Helper()
	id, err := w.j.NewID(w.Context())
	w.ok(err)
	return w.j.Recognized(w.Context(), o.Attempt, id, now(), heard(build, o.Mode, o.Duration))
}

func (w *world) exec(sql string, args ...any) {
	w.Helper()
	_, err := w.pool.Exec(w.Context(), sql, args...)
	w.ok(err)
}

func (w *world) text(sql string, args ...any) (s string) {
	w.Helper()
	w.ok(w.pool.QueryRow(w.Context(), sql, args...).Scan(&s))
	return s
}

func (w *world) id(sql string, args ...any) (id uuid.UUID) {
	w.Helper()
	w.ok(w.pool.QueryRow(w.Context(), sql, args...).Scan(&id))
	return id
}

func (w *world) work(job uuid.UUID) uuid.UUID {
	w.Helper()
	return w.id(`select work from processing.job_outputs where job = $1`, job)
}

func (w *world) rendering(job uuid.UUID, source string) uuid.UUID {
	w.Helper()
	return w.id(`select r.id from processing.job_outputs o join processing.renderings r on r.recognition = o.recognition where o.job = $1 and r.source = $2 order by r.id desc limit 1`, job, source)
}

// is checks a job's state, with its error and whether it may be sent again: "failed processing_failed false".
func (w *world) is(job uuid.UUID, want string) {
	w.Helper()
	got := w.text(`select concat_ws(' ', state, error, case when retryable then 'true' when not retryable then 'false' end) from processing.jobs where id = $1`, job)
	if got != want {
		w.Fatalf("the job is %q, want %q", got, want)
	}
}

// finish takes a job whose Work is open to its caption files.
func (w *world) finish(job uuid.UUID, build string) {
	w.Helper()
	w.says(accepted)(w.recognized(w.start(w.sent("work", w.work(job))[0].ID, build), build))
	for _, source := range strings.Split(w.text(`select array_to_string(sources, ',') from processing.job_outputs where job = $1`, job), ",") {
		w.says(accepted)(w.j.Rendered(w.Context(), w.start(w.only("rendering", w.rendering(job, source)), "r1").Attempt, rendered))
	}
	w.is(job, "completed")
}

func TestAJobFromItsUploadToItsCaptions(t *testing.T) {
	w := newWorld(t)
	const trace = "00-0af7651916cd43dd8448eb211c80319c-b7ad6b7169203331-01"
	ctx := tracing.Continue(t.Context(), trace)
	made, err := w.j.Create(ctx, w.ask(func(r *Request) { r.Sources = []string{"yusuf_ali", "pickthall"}; r.Priority = Waiting; r.Mode = "gpu" }))
	w.ok(err)
	job := made.Job
	w.is(job, "waiting_for_upload")
	if n := len(w.sent("job", job)); n != 0 {
		t.Errorf("%d Dispatches before there is a file", n)
	}
	w.ok(w.j.Uploaded(ctx, job, "tag"))
	w.ok(w.j.Uploaded(ctx, job, "tag")) // said twice
	w.is(job, "checking")
	prepare := w.only("job", job)
	if got := w.text(`select traceparent from processing.dispatches where id = $1`, prepare); got != trace {
		t.Errorf("sent in the trace %q", got)
	}
	o := w.start(prepare, "light")
	want := Order{Step: "prepare", Attempt: o.Attempt, Read: "uploads/" + made.Upload.String(), Tag: "tag", Write: "work/" + o.Attempt.String() + ".flac", Track: "sound/" + made.Upload.String()}
	if d := cmp.Diff(want, o); d != "" {
		t.Error(d)
	}
	video := sound("a", 30020)
	video.Track, video.Warnings = &contract.Track{Type: "audio/mp4", Bytes: 250098}, []string{"audio_shorter_than_declared"}
	w.says(accepted)(w.j.Prepared(ctx, o.Attempt, video))
	w.is(job, "queued")
	if got := w.text(`select concat_ws(' ', track_key, track_type, track_bytes, warnings) from processing.uploads where id = $1`, made.Upload); got != "sound/"+made.Upload.String()+" audio/mp4 250098 {audio_shorter_than_declared}" {
		t.Errorf("the upload knows %s", got)
	}

	recognize := w.sent("work", w.work(job))
	if len(recognize) != 1 || recognize[0].Mode != "gpu" || recognize[0].Priority != Waiting {
		t.Fatalf("%+v", recognize)
	}
	read := o.Write
	o = w.start(recognize[0].ID, "b1")
	w.is(job, "recognising")
	if d := cmp.Diff(Order{Step: "recognize", Attempt: o.Attempt, Read: read, Mode: "gpu", Duration: 30020}, o); d != "" {
		t.Error(d)
	}
	for n, stage := range []string{"read", "acoustic", "acoustic"} {
		if wanted, err := w.j.Progress(ctx, o.Attempt, contract.Progress{N: int64(n + 1), At: "2026-12-24T09:15:03.480Z", Stage: stage}); err != nil || !wanted {
			t.Errorf("progress: %t %v", wanted, err)
		}
	}
	if got := w.text(`select to_char(at at time zone 'utc', 'YYYY-MM-DD HH24:MI:SS.MS') from processing.events where stage = 'read'`); got != "2026-12-24 09:15:03.480" {
		t.Errorf("the stage began at %s, by the worker's clock", got)
	}
	w.says(accepted)(w.recognized(o, "b1"))
	w.is(job, "finishing")
	if got := w.text(`select concat_ws(' ', build, engine, models, status) from processing.engine_builds`); got != "b1 0 m1 accepted" {
		t.Errorf("the build is known as %s", got)
	}

	for i, source := range []string{"yusuf_ali", "pickthall"} {
		r := w.rendering(job, source)
		o = w.start(w.only("rendering", r), "r1")
		of := w.id(`select recognition from processing.job_outputs where job = $1`, job)
		want = Order{Step: "render", Attempt: o.Attempt, Read: "recognitions/" + of.String() + ".json.gz", Write: "captions/" + of.String() + "/" + source + "-r1.json", Recognition: of, Source: source}
		if d := cmp.Diff(want, o); d != "" {
			t.Error(d)
		}
		w.says(accepted)(w.j.Rendered(ctx, o.Attempt, rendered))
		w.is(job, []string{"finishing", "completed"}[i])
	}
	if got := w.text(`select string_agg(stage, ' ' order by id) from processing.events where job = $1`, job); got != "created uploaded queued completed" {
		t.Errorf("the job's events: %s", got)
	}
	if got := w.text(`select string_agg(e.stage, ' ' order by e.id) from processing.events e join processing.attempts a on a.id = e.attempt join processing.dispatches d on d.id = a.dispatch where d.work = $1`, w.work(job)); got != "started read acoustic result" {
		t.Errorf("the Attempt's events: %s", got)
	}
	if w.text(`select (created <= uploaded and uploaded <= queued and queued <= started and started <= ended and since = ended)::text from processing.jobs where id = $1`, job) != "true" {
		t.Error("the job's times are not in order")
	}
}

func TestTheSameRequestAgain(t *testing.T) {
	w := newWorld(t)
	ask := w.ask(func(r *Request) { r.Reference, r.OnBehalfOf, r.File.Name = "post_1", "u_1", "a.mp4" })
	first, err := w.j.Create(t.Context(), ask)
	w.ok(err)
	second, err := w.j.Create(t.Context(), ask)
	if err != nil || second.Job != first.Job || *second.Upload != *first.Upload || second.New || !first.New {
		t.Errorf("%+v, then %+v, %v", first, second, err)
	}
	for name, change := range map[string]func(*Request){
		"reference": func(r *Request) { r.Reference = "" }, "user": func(r *Request) { r.OnBehalfOf = "u_2" }, "mode": func(r *Request) { r.Mode = "gpu" },
		"other mode": func(r *Request) { r.AllowOtherMode = true }, "priority": func(r *Request) { r.Priority = Waiting }, "force": func(r *Request) { r.Force = true },
		"size": func(r *Request) { r.File = &File{Bytes: 1, Type: "audio/mp4", Name: "a.mp4"} }, "source": func(r *Request) { r.Sources = []string{"pickthall"} },
	} {
		other := ask
		change(&other)
		if _, err := w.j.Create(t.Context(), other); !errors.Is(err, ErrConflict) {
			t.Errorf("another %s: %v", name, err)
		}
	}
	ask.Product = "social"
	if other, err := w.j.Create(t.Context(), ask); err != nil || other.Job == first.Job {
		t.Errorf("another product may use the same key: %+v, %v", other, err)
	}
}

func TestAKnownSoundIsNotProcessedAgain(t *testing.T) {
	w := newWorld(t)
	first := w.job("a", nil)
	w.finish(first, "b1")
	made := w.id(`select recognition from processing.job_outputs where job = $1`, first)

	again := w.job("a", func(r *Request) { r.Mode = "gpu" })
	w.is(again, "completed") // at once, whichever mode made it: its file is there too

	other := w.job("a", func(r *Request) { r.Sources = []string{"yusuf_ali", "pickthall"} })
	w.is(other, "finishing") // only the Source that is missing is rendered
	w.says(accepted)(w.j.Rendered(t.Context(), w.start(w.only("rendering", w.rendering(other, "pickthall")), "r1").Attempt, rendered))
	w.is(other, "completed")

	forced := w.job("a", func(r *Request) { r.Force = true })
	w.is(forced, "queued")
	w.finish(forced, "b2")
	newer := w.id(`select recognition from processing.job_outputs where job = $1`, forced)
	uses := func(want uuid.UUID, why string) {
		t.Helper()
		if got := w.id(`select recognition from processing.job_outputs where job = $1`, w.job("a", nil)); got != want {
			t.Errorf("%s: reused %s, want %s", why, got, want)
		}
	}
	uses(newer, "the newest")
	w.exec(`update processing.engine_builds set status = 'replaced' where build = 'b2'`)
	uses(made, "that build was replaced")
	person := uuid.New()
	w.exec(`insert into processing.recognitions (id, audio, made_by, key, captions, created) select $1, audio, 'person', 'x', 1, '2020-01-01' from processing.recognitions where id = $2`, person, made)
	uses(person, "a person corrected it")
}

func TestJobsWaitOnOneWork(t *testing.T) {
	w := newWorld(t)
	a, b, c := w.job("a", nil), w.job("a", nil), w.job("a", nil)
	if w.work(a) != w.work(b) {
		t.Fatal("two Works for one sound")
	}
	dispatch := w.only("work", w.work(a))
	w.ok(w.j.Cancel(t.Context(), a))
	w.ok(w.j.Cancel(t.Context(), a)) // twice
	w.is(a, "cancelled")
	o := w.start(dispatch, "b1")
	w.is(b, "recognising")
	late := w.job("a", nil)
	w.is(late, "recognising") // it joined while a node was at work
	if wanted, err := w.j.Progress(t.Context(), o.Attempt, contract.Progress{N: 1, At: now(), Stage: "read"}); !wanted || err != nil {
		t.Errorf("wanted %t, %v", wanted, err)
	}
	w.ok(w.j.Cancel(t.Context(), c))
	w.ok(w.j.Cancel(t.Context(), late))
	w.says(accepted)(w.recognized(o, "b1"))
	w.is(b, "finishing")
	w.is(a, "cancelled")
}

func TestCancellingTheLastStopsTheWork(t *testing.T) {
	w := newWorld(t)
	a := w.job("a", nil)
	w.sentToHatchet()
	o := w.start(w.only("work", w.work(a)), "b1")
	w.ok(w.j.Cancel(t.Context(), a))
	if d := w.sent("work", w.work(a)); d[0].Live || !d[0].Cancel {
		t.Errorf("its run goes on in Hatchet: %+v", d)
	}
	if wanted, err := w.j.Progress(t.Context(), o.Attempt, contract.Progress{N: 1, At: now(), Stage: "read"}); wanted || err != nil {
		t.Errorf("wanted %t, %v", wanted, err)
	}
	if o := w.start(w.sent("work", w.work(a))[0].ID, "b1"); o.Step != "none" {
		t.Errorf("a second node was told to %s", o.Step)
	}
	w.says(kept)(w.recognized(o, "b1")) // it was paid for
	b := w.job("a", nil)
	w.is(b, "finishing") // and the next gets it

	// Three nodes were on the next one: one result of each build is kept.
	c := w.job("c", nil)
	d := w.only("work", w.work(c))
	x, y, z := w.start(d, "b1"), w.start(d, "b1"), w.start(d, "b2")
	w.ok(w.j.Cancel(t.Context(), c))
	w.says(kept)(w.recognized(x, "b1"))
	w.says(late)(w.recognized(y, "b1"))
	w.says(kept)(w.recognized(z, "b2"))

	// Cancelled, and asked for again while the first node was still at it: its result is the one that is waited for.
	first := w.job("e", nil)
	o = w.start(w.only("work", w.work(first)), "b1")
	w.ok(w.j.Cancel(t.Context(), first))
	second := w.job("e", nil)
	w.sentToHatchet()
	at2 := w.start(w.only("work", w.work(second)), "b1")
	w.says(accepted)(w.recognized(o, "b1"))
	w.is(second, "finishing")
	if d := w.sent("work", w.work(second)); d[0].Live || !d[0].Cancel {
		t.Errorf("the second run is not needed any more: %+v", d)
	}
	w.says(late)(w.recognized(at2, "b1"))

	never := w.create(nil) // before there is a file, and before it is prepared
	w.ok(w.j.Cancel(t.Context(), never))
	w.ok(w.j.Uploaded(t.Context(), never, "tag"))
	w.is(never, "cancelled")
	soon := w.create(nil)
	w.ok(w.j.Uploaded(t.Context(), soon, "tag"))
	at := w.start(w.only("job", soon), "light")
	w.ok(w.j.Cancel(t.Context(), soon))
	if d := w.sent("job", soon); d[0].Live || d[0].Cancel { // not sent: nothing to cancel in Hatchet
		t.Errorf("%+v", d)
	}
	w.says(kept)(w.j.Prepared(t.Context(), at.Attempt, sound("b", 1000)))
	w.is(soon, "cancelled")
	if got := w.text(`select count(*)::text from processing.uploads u join processing.audios a on a.id = u.audio join processing.jobs j on j.upload = u.id where j.id = $1`, soon); got != "1" {
		t.Error("the upload's sound was found, and is not noted")
	}
	if err := w.j.Cancel(t.Context(), uuid.New()); !errors.Is(err, ErrUnknown) {
		t.Errorf("a job that does not exist: %v", err)
	}
}

func TestAReplacedBuildClosesNoNewWork(t *testing.T) {
	w := newWorld(t)
	a := w.job("a", nil)
	old := w.start(w.only("work", w.work(a)), "b1")
	w.ok(w.j.Cancel(t.Context(), a))
	w.exec(`update processing.engine_builds set status = 'replaced' where build = 'b1'`) // its captions may be wrong
	b := w.job("a", nil)
	good := w.start(w.only("work", w.work(b)), "b2")
	w.says(kept)(w.recognized(old, "b1"))
	w.is(b, "recognising")
	w.says(accepted)(w.recognized(good, "b2"))
	w.is(b, "finishing")
	if got := w.text(`select build from processing.recognitions r join processing.job_outputs o on o.recognition = r.id where o.job = $1 limit 1`, b); got != "b2" {
		t.Errorf("the job got what build %s heard", got)
	}
}

// listening counts the signals that are committed from now on.
func (w *world) listening() (signals func() int) {
	w.Helper()
	conn, err := w.pool.Acquire(w.Context())
	w.ok(err)
	w.Cleanup(conn.Release)
	_, err = conn.Exec(w.Context(), "listen "+Signal)
	w.ok(err)
	return func() (n int) { // Postgres passes signals on in the order of their commits: behind the mark there is none left
		w.Helper()
		mark := uuid.NewString()
		w.exec(`select pg_notify($1, $2)`, Signal, mark)
		for {
			s, err := conn.Conn().WaitForNotification(w.Context())
			w.ok(err)
			if s.Payload == mark {
				return n
			}
			n++
		}
	}
}

func TestTheSenderIsWokenOnlyForSomethingToDo(t *testing.T) {
	w := newWorld(t)
	signals := w.listening()
	a := w.job("a", nil)
	if signals() == 0 {
		t.Error("something is to be sent, and nobody was woken")
	}
	w.ok(w.j.Cancel(t.Context(), a)) // nothing had been sent: nothing is to be cancelled
	if n := signals(); n != 0 {
		t.Errorf("woken %d times for nothing", n)
	}
	b := w.job("a", nil)
	w.sentToHatchet()
	signals()
	w.ok(w.j.Cancel(t.Context(), b)) // its run is
	if signals() == 0 {
		t.Error("a run is to be cancelled, and nobody was woken")
	}
	c := w.job("a", nil)
	w.sentToHatchet()
	signals()
	for lost, want := range []int{1, 0} { // the first time at once, then after a pause
		w.sentToHatchet()
		again, err := w.j.SendAgain(t.Context(), w.id(`select id from processing.dispatches where work = $1 and stopped is null`, w.work(c)), false)
		w.ok(err)
		if n := signals(); !again || n != want {
			t.Errorf("lost %d times: sent again %t, woken %d times", lost+1, again, n)
		}
	}
}

func TestSomebodyMoreUrgentJoins(t *testing.T) {
	w := newWorld(t)
	work := w.work(w.job("a", nil))
	w.sentToHatchet()
	first := w.only("work", work)
	w.job("a", func(r *Request) { r.Priority = Waiting })
	d := w.sent("work", work)
	if len(d) != 2 || d[0].Live || !d[0].Cancel || d[1].Priority != Waiting {
		t.Fatalf("not in the place of the first: %+v", d)
	}
	if o := w.start(first, "b1"); o.Step != "none" {
		t.Errorf("the copy that was replaced was started: %+v", o)
	}
	w.sentToHatchet()
	cpu := w.start(d[1].ID, "b1")
	w.job("a", func(r *Request) { r.Mode = "gpu" })
	d = w.sent("work", work)
	if len(d) != 3 || !d[1].Live || !d[2].Live || d[2].Mode != "gpu" || d[2].Priority != Waiting {
		t.Fatalf("not on the GPU beside the CPU: %+v", d)
	}
	w.sentToHatchet()
	gpu := w.start(d[2].ID, "b1")
	w.job("a", func(r *Request) { r.Mode, r.Priority = "gpu", Waiting })
	if n := len(w.sent("work", work)); n != 3 {
		t.Errorf("sent %d times, although the GPU is at work", n)
	}
	w.says(accepted)(w.recognized(gpu, "b1"))
	d = w.sent("work", work)
	if d[1].Live || !d[1].Cancel || d[2].Live || d[2].Cancel {
		t.Errorf("the run on the CPU is to be cancelled, and the one that is ending is not: %+v", d)
	}
	w.says(late)(w.recognized(cpu, "b1"))
	if got := w.text(`select count(*)::text from processing.recognitions`); got != "1" {
		t.Errorf("%s Recognitions", got)
	}
}

func TestANodeThatFellSilentIsNotAtWork(t *testing.T) {
	w := newWorld(t)
	work := w.work(w.job("a", nil))
	o := w.start(w.only("work", work), "b1")
	silent := func() { w.exec(`update processing.attempts set heard = now() - interval '3 minutes'`) }
	silent()
	if _, err := w.j.Progress(t.Context(), o.Attempt, contract.Progress{N: 1, At: now(), Stage: "read"}); err != nil {
		t.Fatal(err)
	}
	w.job("a", func(r *Request) { r.Priority = Waiting })
	if n := len(w.sent("work", work)); n != 1 {
		t.Errorf("sent %d times, although a node was heard a moment ago", n)
	}
	silent()
	w.job("a", func(r *Request) { r.Priority = Waiting })
	if d := w.sent("work", work); len(d) != 2 || d[0].Live || d[1].Priority != Waiting {
		t.Errorf("nobody is at work: %+v", d)
	}
}

func TestARenderingIsAsUrgentAsTheMostUrgentWhoWaits(t *testing.T) {
	w := newWorld(t)
	for i, order := range [][]Priority{{Background, Waiting, Normal}, {Waiting, Background, Normal}, {Normal, Background, Waiting}} {
		name := fmt.Sprint(i)
		var job uuid.UUID
		for _, p := range order {
			job = w.job(name, func(r *Request) { r.Priority = p })
		}
		for _, d := range w.sent("work", w.work(job)) {
			if d.Live {
				w.says(accepted)(w.recognized(w.start(d.ID, "b1"), "b1"))
			}
		}
		if d := w.sent("rendering", w.rendering(job, "yusuf_ali")); len(d) != 1 || d[0].Priority != Waiting {
			t.Errorf("%v wait: %+v", order, d)
		}
	}
	low := w.job("x", func(r *Request) { r.Priority = Background })
	w.says(accepted)(w.recognized(w.start(w.only("work", w.work(low)), "b1"), "b1"))
	w.job("x", func(r *Request) { r.Priority = Waiting })
	if d := w.sent("rendering", w.rendering(low, "yusuf_ali")); len(d) != 2 || d[0].Live || d[1].Priority != Waiting {
		t.Errorf("somebody more urgent joined: %+v", d)
	}
}

// Moves that have to wait for a lock: what they do afterwards, and the time they write down.
func TestWaitingForALock(t *testing.T) {
	w := newWorld(t)
	hold := func(sql string, args ...any) (release func() string) {
		t.Helper()
		tx, err := w.pool.Begin(t.Context())
		w.ok(err)
		_, err = tx.Exec(t.Context(), sql, args...)
		w.ok(err)
		return func() (at string) {
			t.Helper()
			w.ok(tx.QueryRow(t.Context(), `select clock_timestamp()::text`).Scan(&at))
			w.ok(tx.Commit(t.Context()))
			return at
		}
	}
	waits := func(what string, n int, move func() error) (done func()) {
		t.Helper()
		ended := make(chan error, n)
		for range n {
			go func() { ended <- move() }()
		}
		time.Sleep(300 * time.Millisecond)
		if len(ended) != 0 {
			t.Fatalf("%s did not wait", what)
		}
		return func() {
			t.Helper()
			for range n {
				w.ok(<-ended)
			}
		}
	}

	job := w.create(nil)
	release := hold(`select from processing.jobs where id = $1 for update`, job)
	done := waits("the upload", 1, func() error { return w.j.Uploaded(t.Context(), job, "tag") })
	at := release()
	done()
	if w.text(`select (uploaded > $2 and since > $2)::text from processing.jobs where id = $1`, job, at) != "true" {
		t.Error("the upload is noted as earlier than the lock it waited for")
	}

	// The same result twice at once: the second is told the same.
	o := w.start(w.only("job", job), "light")
	release = hold(`select from processing.jobs where id = $1 for update`, job)
	done = waits("the results", 2, func() error {
		out, err := w.j.Prepared(t.Context(), o.Attempt, sound("a", 30020))
		if err == nil && out != accepted {
			err = fmt.Errorf("told %q", out)
		}
		return err
	})
	release()
	done()
	if n := w.text(`select count(*)::text from processing.events where stage = 'result'`); n != "1" {
		t.Errorf("%s results", n)
	}

	audio := w.id(`select audio from processing.jobs where id = $1`, job)
	w.ok(w.j.Cancel(t.Context(), job))
	release = hold(`select from processing.audios where id = $1 for no key update`, audio)
	done = waits("the job", 1, func() error {
		_, err := w.j.Create(t.Context(), w.ask(func(r *Request) { r.File, r.Audio = nil, &audio }))
		return err
	})
	at = release()
	done()
	if w.text(`select (created > $1)::text from processing.works where state = 'open'`, at) != "true" {
		t.Error("the Work is older than the lock it was made under")
	}

	// A cancel reads that no Audio is known, and waits for the job. When the job has one after all, the Audio's lock comes first.
	soon := w.create(nil)
	w.ok(w.j.Uploaded(t.Context(), soon, "tag"))
	know := hold(`update processing.jobs set audio = $2, state = 'queued' where id = $1`, soon, audio)
	done = waits("the cancel", 1, func() error { return w.j.Cancel(t.Context(), soon) })
	release = hold(`select from processing.audios where id = $1 for no key update`, audio)
	know()
	time.Sleep(300 * time.Millisecond)
	if got := w.text(`select state from processing.jobs where id = $1`, soon); got != "queued" {
		t.Errorf("the job is %s, and its Audio is locked by somebody else", got)
	}
	release()
	done()
	w.is(soon, "cancelled")
}

func TestTheFirstResultCounts(t *testing.T) {
	w := newWorld(t)
	job := w.create(nil)
	w.ok(w.j.Uploaded(t.Context(), job, "tag"))
	d := w.only("job", job)
	one, two := w.start(d, "light"), w.start(d, "light")
	w.says(accepted)(w.j.Prepared(t.Context(), one.Attempt, sound("a", 30020)))
	w.says(late)(w.j.Prepared(t.Context(), two.Attempt, sound("other", 30020)))
	w.says(accepted)(w.j.Prepared(t.Context(), one.Attempt, sound("a", 30020))) // its answer was lost
	w.says(late)(w.j.Prepared(t.Context(), two.Attempt, sound("other", 30020)))

	d = w.only("work", w.work(job))
	one, two = w.start(d, "b1"), w.start(d, "b1")
	w.says(accepted)(w.recognized(two, "b1"))
	w.says(late)(w.recognized(one, "b1"))
	w.says(accepted)(w.recognized(two, "b1"))
	w.says(late)(w.j.Failed(t.Context(), w.attemptOf(d), contract.Failure{At: now(), Code: "engine_crashed"}))

	d = w.only("rendering", w.rendering(job, "yusuf_ali"))
	one, two = w.start(d, "r1"), w.start(d, "r2")
	w.says(accepted)(w.j.Rendered(t.Context(), one.Attempt, rendered))
	w.says(late)(w.j.Rendered(t.Context(), two.Attempt, rendered))
	w.says(accepted)(w.j.Rendered(t.Context(), one.Attempt, rendered))
	w.is(job, "completed")
	if got := w.text(`select renderer from processing.renderings`); got != "r1" {
		t.Errorf("made by %s", got)
	}
}

// attemptOf puts one more Attempt on a Dispatch that is over: a third node that was cut off before.
func (w *world) attemptOf(dispatch uuid.UUID) uuid.UUID {
	w.Helper()
	return w.id(`insert into processing.attempts (dispatch, key, node, build) values ($1, gen_random_uuid(), 'n3', 'b1') returning id`, dispatch)
}

func TestFailures(t *testing.T) {
	w := newWorld(t)
	fails := func(o Order, code string, retryable bool) {
		t.Helper()
		w.says(accepted)(w.j.Failed(t.Context(), o.Attempt, contract.Failure{At: now(), Code: code, Retryable: retryable, Stage: "read", Detail: "x"}))
	}
	bad := w.create(nil)
	w.ok(w.j.Uploaded(t.Context(), bad, "tag"))
	bads := w.start(w.only("job", bad), "light")
	w.exec(`insert into processing.dispatches (job, priority) values ($1, 2)`, bad) // sent again meanwhile
	fails(bads, "no_audio_stream", false)
	w.is(bad, "failed no_audio_stream false")
	for _, d := range w.sent("job", bad) {
		if d.Live {
			t.Errorf("still to be sent, although the file is no good: %+v", d)
		}
	}

	a, b := w.job("a", nil), w.job("a", nil)
	d := w.only("work", w.work(a))
	o := w.start(d, "b1")
	fails(o, "storage_failed", true) // Hatchet tries again
	fails(o, "storage_failed", true) // said twice
	w.is(a, "recognising")
	if _, err := w.recognized(o, "b1"); !errors.Is(err, ErrEnded) {
		t.Errorf("a result after the failure: %v", err)
	}
	fails(w.start(d, "b1"), "cancelled", false) // Hatchet stopped it: no fault
	w.is(a, "recognising")
	kept1 := w.start(d, "b1")
	w.exec(`update processing.attempts set heard = now() - interval '3 minutes' where id = $1`, kept1.Attempt) // cut off
	fails(w.start(d, "b1"), "engine_crashed", false)
	w.is(a, "failed processing_failed false")
	w.is(b, "failed processing_failed false")
	if got := w.text(`select concat_ws(' ', state, error, build) from processing.works`); got != "failed engine_crashed b1" {
		t.Errorf("the Work: %s", got)
	}
	if w.sent("work", w.work(a))[0].Live {
		t.Error("still to be sent")
	}

	again := w.job("a", nil) // the same sound does not crash this build once more
	w.is(again, "failed processing_failed false")
	forced := w.job("a", func(r *Request) { r.Force = true })
	w.is(forced, "queued")
	w.ok(w.j.Cancel(t.Context(), forced))
	w.exec(`insert into processing.engine_builds (build) values ('b2')`)
	better := w.job("a", nil) // a new build tries again
	w.is(better, "queued")
	w.ok(w.j.Cancel(t.Context(), better))
	w.says(kept)(w.recognized(kept1, "b1")) // a node that was cut off managed it after all
	w.is(w.job("a", nil), "finishing")

	// The copy on the GPU has nothing to spend, and a node of ours is at work: only when that fails too, the job does.
	p := w.job("p", nil)
	cpu := w.start(w.only("work", w.work(p)), "b2")
	w.job("p", func(r *Request) { r.Mode = "gpu" })
	fails(w.start(w.sent("work", w.work(p))[1].ID, "b2"), "provider_budget", false)
	w.is(p, "recognising")
	if d := w.sent("work", w.work(p)); !d[0].Live || d[1].Live {
		t.Errorf("%+v", d)
	}
	fails(cpu, "engine_failed", false)
	w.is(p, "failed processing_failed false")

	c := w.job("c", func(r *Request) { r.Sources = []string{"yusuf_ali", "pickthall"} })
	both := w.job("c", nil)
	w.says(accepted)(w.recognized(w.start(w.only("work", w.work(c)), "b2"), "b2"))
	fails(w.start(w.only("rendering", w.rendering(c, "pickthall")), "r1"), "render_failed", false)
	w.is(c, "failed processing_failed false")
	w.is(both, "finishing") // it does not need that Source
	next := w.job("c", func(r *Request) { r.Sources = []string{"pickthall"} })
	w.is(next, "finishing")
	w.only("rendering", w.rendering(next, "pickthall")) // it is tried again
}

func TestAnAudioThatWeHave(t *testing.T) {
	w := newWorld(t)
	first := w.job("a", nil)
	audio := w.id(`select audio from processing.jobs where id = $1`, first)
	named := func(r *Request) { r.File, r.Audio, r.Force = nil, &audio, true }
	if job := w.create(named); w.work(job) != w.work(first) {
		t.Error("did not join")
	}
	w.finish(first, "b1")
	w.is(w.create(named), "queued")
	w.exec(`update processing.works set state = 'cancelled', ended = now() where state = 'open'`)

	newest := w.job("a", nil) // the same sound from another file: that is the one to go back to, today's decoder gives this sound of it
	w.exec(`update processing.audios set sound_made = now() - interval '7 days'`)
	ask := w.ask(named)
	made, err := w.j.Create(t.Context(), ask)
	w.ok(err)
	w.is(made.Job, "checking") // the normalised copy is gone: an upload it came from is prepared again
	o := w.start(w.only("job", made.Job), "light")
	if want := w.text(`select u.key from processing.uploads u join processing.jobs j on j.upload = u.id where j.id = $1`, newest); o.Read != want {
		t.Errorf("reads %s, want %s", o.Read, want)
	}
	w.says(accepted)(w.j.Prepared(t.Context(), o.Attempt, sound("a", 30020)))
	w.is(made.Job, "queued")
	if o := w.start(w.only("work", w.work(made.Job)), "b1"); !strings.HasPrefix(o.Read, "work/") || o.Read == "" {
		t.Errorf("%+v", o)
	}
	if again, err := w.j.Create(t.Context(), ask); err != nil || again.Job != made.Job || again.Upload != nil {
		t.Errorf("the same request again: %+v, %v; the upload is another job's", again, err)
	}

	// Another decoder gives another sound for the same file. Both can be asked for again, also when their copies are gone.
	old := func() { w.exec(`update processing.audios set sound_made = now() - interval '7 days'`) }
	w.exec(`update processing.works set state = 'cancelled', ended = now() where state = 'open'`)
	old()
	moved := w.create(named)
	w.says(accepted)(w.j.Prepared(t.Context(), w.start(w.only("job", moved), "light").Attempt, sound("a, decoded otherwise", 30020)))
	w.ok(w.j.Cancel(t.Context(), moved))
	old()
	other := w.id(`select id from processing.audios where id <> $1`, audio)
	for _, a := range []uuid.UUID{audio, other} {
		o := w.start(w.only("job", w.create(func(r *Request) { r.File, r.Audio, r.Force = nil, &a, true })), "light")
		if o.Step != "prepare" || !strings.HasPrefix(o.Read, "uploads/") {
			t.Errorf("%+v", o)
		}
	}
	unknown := uuid.New()
	if _, err := w.j.Create(t.Context(), w.ask(func(r *Request) { r.File, r.Audio = nil, &unknown })); !errors.Is(err, ErrUnknown) {
		t.Errorf("an Audio we do not have: %v", err)
	}
}

func TestAResultMustBeWhatWasOrdered(t *testing.T) {
	w := newWorld(t)
	job := w.job("a", nil)
	o := w.start(w.only("work", w.work(job)), "b1")
	id, err := w.j.NewID(t.Context())
	w.ok(err)
	for name, r := range map[string]contract.Recognition{
		"another build": heard("b2", "cpu", 30020), "another mode": heard("b1", "gpu", 30020), "another sound": heard("b1", "cpu", 31000),
	} {
		if _, err := w.j.Recognized(t.Context(), o.Attempt, id, now(), r); !errors.Is(err, ErrMismatch) {
			t.Errorf("%s: %v", name, err)
		}
	}
	if _, err := w.j.Prepared(t.Context(), o.Attempt, sound("a", 30020)); !errors.Is(err, ErrMismatch) {
		t.Errorf("a prepare's result: %v", err)
	}
	if _, err := w.j.Rendered(t.Context(), o.Attempt, rendered); !errors.Is(err, ErrMismatch) {
		t.Errorf("a render's result: %v", err)
	}
	w.is(job, "recognising")
	w.says(accepted)(w.j.Recognized(t.Context(), o.Attempt, id, now(), heard("b1", "cpu", 30024))) // rounded
	if _, err := w.j.Recognized(t.Context(), uuid.New(), id, now(), heard("b1", "cpu", 30020)); !errors.Is(err, ErrUnknown) {
		t.Errorf("an unknown Attempt: %v", err)
	}
}

func TestStartingTwice(t *testing.T) {
	w := newWorld(t)
	job := w.job("a", nil)
	m := contract.Start{Dispatch: w.only("work", w.work(job)).String(), Key: uuid.NewString(), Node: "n1", Build: "b1"}
	first, err := w.j.Start(t.Context(), m)
	w.ok(err)
	second, err := w.j.Start(t.Context(), m)
	if err != nil || first != second {
		t.Errorf("%+v, then %+v, %v", first, second, err)
	}
	w.exec(`update processing.dispatches set stopped = now()`) // sent again: Hatchet had lost the run
	if o, err := w.j.Start(t.Context(), m); err != nil || o != first {
		t.Errorf("a node at work asks for fresh addresses: %+v, %v", o, err)
	}
	if o := w.start(uuid.MustParse(m.Dispatch), "b1"); o.Step != "none" {
		t.Errorf("a new Attempt at a stopped Dispatch: %+v", o)
	}
	w.says(accepted)(w.recognized(first, "b1"))
	if o, err := w.j.Start(t.Context(), m); err != nil || o.Step != "none" {
		t.Errorf("after the end: %+v, %v", o, err)
	}
	m.Dispatch = uuid.NewString()
	if _, err := w.j.Start(t.Context(), m); !errors.Is(err, ErrUnknown) {
		t.Errorf("a Dispatch we never made: %v", err)
	}
}

func TestProgressIsStoredOnce(t *testing.T) {
	w := newWorld(t)
	o := w.start(w.only("work", w.work(w.job("a", nil))), "b1")
	half := 0.5
	for _, p := range []contract.Progress{{N: 1, Stage: "read"}, {N: 2, Stage: "acoustic"}, {N: 1, Stage: "read"}, {N: 2, Stage: "acoustic"}, {N: 4, Stage: "acoustic", Part: &half}, {N: 3, Stage: "acoustic"}} {
		p.At = now()
		if wanted, err := w.j.Progress(t.Context(), o.Attempt, p); err != nil || !wanted {
			t.Errorf("%+v: %t %v", p, wanted, err)
		}
	}
	if got := w.text(`select concat_ws(' ', n, stage, part) from processing.attempts where id = $1`, o.Attempt); got != "4 acoustic 0.5" {
		t.Errorf("it is at %s", got)
	}
	if got := w.text(`select string_agg(stage, ' ' order by id) from processing.events where attempt = $1`, o.Attempt); got != "started read acoustic" {
		t.Errorf("stored: %s", got)
	}
	if _, err := w.j.Progress(t.Context(), uuid.New(), contract.Progress{N: 1, At: now(), Stage: "read"}); !errors.Is(err, ErrUnknown) {
		t.Errorf("an unknown Attempt: %v", err)
	}
}
