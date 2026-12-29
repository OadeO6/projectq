package jobs

import (
	"errors"
	"slices"
	"sync"
	"testing"
	"time"

	"github.com/google/go-cmp/cmp"
	"github.com/google/uuid"

	"projectq/backend/internal/contract"
	"projectq/backend/internal/processing/internal/queries"
)

func (w *world) view(job uuid.UUID) View {
	w.Helper()
	v, err := w.j.View(w.Context(), "app", job)
	w.ok(err)
	return v
}

func TestViewAtEachState(t *testing.T) {
	w := newWorld(t)
	id := w.create(func(r *Request) {
		r.Sources, r.Reference, r.Priority = []string{"yusuf_ali", "pickthall"}, "post_8812", Waiting
	})
	v := w.view(id)
	if v.State != "waiting_for_upload" || v.Reference != "post_8812" || v.Priority != Waiting || v.Captions.State != "pending" || len(v.Captions.Sources) != 2 ||
		v.File == nil || v.File.Bytes != 1000 || v.File.Type != "audio/mp4" || v.Uploaded != nil || v.Audio != nil {
		t.Errorf("%+v", v)
	}
	seen := v
	changed := func(want bool) {
		t.Helper()
		if is, err := w.j.Changed(t.Context(), seen); err != nil || is != want {
			t.Errorf("changed: %v, %v", is, err)
		}
	}
	changed(false)
	w.ok(w.j.Uploaded(t.Context(), id, "tag"))
	changed(true)
	if v = w.view(id); v.State != "checking" || v.File != nil || v.Uploaded == nil {
		t.Errorf("%+v", v)
	}
	found := sound("a", 30020)
	found.Warnings = []string{"audio_very_short"}
	w.says(accepted)(w.j.Prepared(t.Context(), w.start(w.only("job", id), "light").Attempt, found))
	if v = w.view(id); v.State != "queued" || v.Audio == nil || v.Queued == nil || v.Captions.State != "pending" || v.Captions.Files != nil {
		t.Errorf("%+v", v)
	}
	w.finish(id, "b1")
	v = w.view(id)
	rec := v.Captions.Recognition
	want := Output{State: "completed", Sources: []string{"yusuf_ali", "pickthall"}, Recognition: rec,
		Files:             map[string]string{"yusuf_ali": captionsKey(rec, "yusuf_ali", "r1"), "pickthall": captionsKey(rec, "pickthall", "r1")},
		RecitationPercent: rendered.RecitationPercent, Surahs: rendered.Surahs, Review: rendered.Review,
		Warnings: []string{"audio_very_short", "no_recitation_found"}, Engine: "0", Build: "b1", Mode: "cpu"} // heard() has no captions
	if d := cmp.Diff(want, v.Captions); d != "" || v.State != "completed" || v.Started == nil || v.Ended == nil {
		t.Errorf("%+v\n%s", v, d)
	}

	again := w.job("a", nil)
	if v = w.view(again); v.State != "completed" || !v.Captions.Reused || slices.Contains(v.Captions.Warnings, "audio_very_short") {
		t.Errorf("a known sound: %+v", v) // the warning was about the other upload
	}

	bad := w.create(nil)
	w.ok(w.j.Uploaded(t.Context(), bad, "tag"))
	w.says(accepted)(w.j.Failed(t.Context(), w.start(w.only("job", bad), "light").Attempt, contract.Failure{At: now(), Code: "not_audio"}))
	if v = w.view(bad); v.State != "failed" || v.Error != "not_audio" || v.Retryable || v.Captions.State != "failed" {
		t.Errorf("%+v", v)
	}
	if _, err := w.j.View(t.Context(), "another product", id); !errors.Is(err, ErrUnknown) {
		t.Errorf("somebody else's job: %v", err)
	}
}

func TestARecognitionWithCaptionsHasNoSuchWarning(t *testing.T) {
	w := newWorld(t)
	id := w.job("a", nil)
	o := w.start(w.only("work", w.work(id)), "b1")
	rec, err := w.j.NewID(t.Context())
	w.ok(err)
	r := heard("b1", "cpu", 30020)
	r.Captions = []contract.Cut{{}}
	w.says(accepted)(w.j.Recognized(t.Context(), o.Attempt, rec, now(), r))
	w.says(accepted)(w.j.Rendered(t.Context(), w.start(w.only("rendering", w.rendering(id, "yusuf_ali")), "r1").Attempt, rendered))
	if v := w.view(id); len(v.Captions.Warnings) != 0 || v.Captions.Warnings == nil {
		t.Errorf("%#v", v.Captions.Warnings)
	}
}

// Captions that may not fit their file are looked at by a person. That is said of the job: the caption file belongs to
// everybody who has the same sound.
func TestSoundOutOfStepIsReviewed(t *testing.T) {
	w := newWorld(t)
	id := w.create(nil)
	w.ok(w.j.Uploaded(t.Context(), id, "tag"))
	found := sound("a", 30020)
	found.Warnings = []string{"audio_very_short", outOfStep}
	w.says(accepted)(w.j.Prepared(t.Context(), w.start(w.only("job", id), "light").Attempt, found))
	w.finish(id, "b1")
	if v := w.view(id); !v.Captions.Review.Needed || !slices.Equal(v.Captions.Review.Reasons, []string{outOfStep}) {
		t.Errorf("%+v", v.Captions.Review)
	}
	if v := w.view(w.job("a", nil)); v.State != "completed" || v.Captions.Review.Needed {
		t.Errorf("another file with the same sound: %+v", v)
	}
}

// Warnings are about a file. A job that names an Audio is prepared again from the file somebody else sent, and must not
// show what was wrong with that one.
func TestTheWarningsOfAnothersFileAreNotShown(t *testing.T) {
	w := newWorld(t)
	theirs := w.create(nil)
	w.ok(w.j.Uploaded(t.Context(), theirs, "tag"))
	found := sound("a", 30020)
	found.Warnings = []string{"audio_very_short"}
	w.says(accepted)(w.j.Prepared(t.Context(), w.start(w.only("job", theirs), "light").Attempt, found))
	w.finish(theirs, "b1")
	if v := w.view(theirs); !slices.Contains(v.Captions.Warnings, "audio_very_short") {
		t.Fatalf("their own: %v", v.Captions.Warnings)
	}
	w.exec(`update processing.audios set sound_made = now() - interval '7 days'`)
	audio := w.view(theirs).Audio
	named := w.create(func(r *Request) { r.File, r.Audio, r.Force = nil, audio, true })
	w.is(named, "checking") // from their file
	w.says(accepted)(w.j.Prepared(t.Context(), w.start(w.only("job", named), "light").Attempt, found))
	w.finish(named, "b1")
	if v := w.view(named); slices.Contains(v.Captions.Warnings, "audio_very_short") {
		t.Errorf("somebody else's: %v", v.Captions.Warnings)
	}
}

func TestExpire(t *testing.T) {
	w := newWorld(t)
	never, there := w.create(nil), w.create(nil)
	w.ok(w.j.Uploaded(t.Context(), there, "tag"))
	for _, id := range []uuid.UUID{never, never, there} {
		w.ok(w.j.Expire(t.Context(), id))
	}
	w.is(never, "expired")
	w.is(there, "checking")
	if v := w.view(never); v.Captions.State != "cancelled" || v.Ended == nil || v.File != nil {
		t.Errorf("%+v", v)
	}
	w.ok(w.j.Uploaded(t.Context(), never, "tag")) // too late
	w.is(never, "expired")
	if n := w.text(`select count(*)::text from processing.events where job = $1 and stage = 'expired'`, never); n != "1" {
		t.Errorf("%s events", n)
	}
	if !errors.Is(w.j.Expire(t.Context(), uuid.New()), ErrUnknown) {
		t.Error("an unknown job expired")
	}
}

func TestCaptionsInAnotherSource(t *testing.T) {
	w := newWorld(t)
	id := w.job("a", nil)
	w.finish(id, "b1")
	rec := w.view(id).Captions.Recognition
	ask := func(source, want string, why error) {
		t.Helper()
		if key, err := w.j.Captions(t.Context(), rec, source); key != want || !errors.Is(err, why) {
			t.Errorf("%s: %q, %v", source, key, err)
		}
	}
	ask("yusuf_ali", captionsKey(rec, "yusuf_ali", "r1"), nil)

	var all sync.WaitGroup
	for range 8 { // viewers of one video ask at once
		all.Go(func() { ask("pickthall", "", nil) })
	}
	all.Wait()
	one := w.only("rendering", w.rendering(id, "pickthall"))
	if d := w.sent("rendering", w.rendering(id, "pickthall")); d[0].Priority != Waiting {
		t.Errorf("somebody is waiting for it: %+v", d)
	}
	w.says(accepted)(w.j.Rendered(t.Context(), w.start(one, "r1").Attempt, rendered))
	ask("pickthall", captionsKey(rec, "pickthall", "r1"), nil)

	ask("urdu", "", nil)
	w.says(accepted)(w.j.Failed(t.Context(), w.start(w.only("rendering", w.rendering(id, "urdu")), "r1").Attempt, contract.Failure{At: now(), Code: "render_failed"}))
	ask("urdu", "", ErrRender) // not made again at every question
	w.exec(`update processing.renderings set ended = ended - interval '61 seconds' where state = 'failed'`)
	ask("urdu", "", nil)
	w.only("rendering", w.rendering(id, "urdu"))

	if _, err := w.j.Captions(t.Context(), uuid.New(), "pickthall"); !errors.Is(err, ErrUnknown) {
		t.Errorf("an unknown Recognition: %v", err)
	}
	if work := w.text(`select count(*)::text from processing.works`); work != "1" {
		t.Errorf("%s pieces of Work: another Source is only rendered", work)
	}
}

func TestWithoutAGPU(t *testing.T) {
	w := newWorld(t)
	with := w.j
	w.j = New(w.pool, false)
	gpu := func(r *Request) { r.Mode = "gpu" }
	if _, err := w.j.Create(t.Context(), w.ask(gpu)); !errors.Is(err, ErrMode) {
		t.Errorf("taken, and nobody would ever do it: %v", err)
	}
	either := w.job("a", func(r *Request) { r.Mode, r.AllowOtherMode = "gpu", true })
	if d := w.sent("work", w.work(either)); len(d) != 1 || d[0].Mode != "cpu" {
		t.Errorf("%+v", d)
	}
	if v := w.view(either); v.Mode != "gpu" { // what was asked for; made_by says what made it
		t.Errorf("%+v", v)
	}
	w.job("a", func(r *Request) { r.Mode, r.AllowOtherMode = "gpu", true }) // joins, and does not send it again for the GPU
	if d := w.sent("work", w.work(either)); len(d) != 1 {
		t.Errorf("%+v", d)
	}
	r := w.ask(gpu)
	made, err := with.Create(t.Context(), r)
	w.ok(err)
	if again, err := w.j.Create(t.Context(), r); err != nil || again.New || again.Job != made.Job {
		t.Errorf("the same request, after the GPU went away: %+v, %v", again, err)
	}
}

func TestWhose(t *testing.T) {
	w := newWorld(t)
	id := w.create(nil)
	w.ok(w.j.Uploaded(t.Context(), id, "tag"))
	step := func(attempt uuid.UUID, want Doing) {
		t.Helper()
		if d, err := w.j.Whose(t.Context(), attempt, "n1"); err != nil || d != want {
			t.Errorf("%+v, %v, want %+v", d, err, want)
		}
		if _, err := w.j.Whose(t.Context(), attempt, "n2"); !errors.Is(err, ErrUnknown) {
			t.Errorf("another node's: %v", err)
		}
	}
	prepare := w.start(w.only("job", id), "light").Attempt
	step(prepare, Doing{Step: "prepare"})
	w.says(accepted)(w.j.Prepared(t.Context(), prepare, sound("a", 30020)))
	step(prepare, Doing{Step: "prepare", Over: true})
	o := w.start(w.only("work", w.work(id)), "b1")
	step(o.Attempt, Doing{Step: "recognize"})
	w.says(accepted)(w.recognized(o, "b1"))
	step(w.start(w.only("rendering", w.rendering(id, "yusuf_ali")), "r1").Attempt, Doing{Step: "render"})
	if _, err := w.j.Whose(t.Context(), uuid.New(), "n1"); !errors.Is(err, ErrUnknown) {
		t.Errorf("an unknown Attempt: %v", err)
	}
}

// A caller that reads on from where it was must meet every end once, also those of transactions that overlap.
func TestEnds(t *testing.T) {
	w := newWorld(t)
	place := ""
	look := func() (jobs []uuid.UUID, next string) {
		t.Helper()
		ends, next, err := w.j.Ends(t.Context(), "app", place, 100)
		w.ok(err)
		for _, e := range ends {
			jobs = append(jobs, e.Job)
		}
		return jobs, next
	}
	// read goes on from the place it was at. The tests beside this one share the Postgres server, and its open transactions
	// hold our events back too: so it asks until they are there.
	read := func(want ...uuid.UUID) {
		t.Helper()
		got, next := look()
		for end := time.Now().Add(time.Minute); len(got) < len(want) && time.Now().Before(end); got, next = look() {
			time.Sleep(50 * time.Millisecond)
		}
		if !slices.Equal(got, want) {
			t.Fatalf("%v, want %v", got, want)
		}
		place = next
	}
	read()
	read()
	first, second, third := w.create(nil), w.create(func(r *Request) { r.Reference = "mine" }), w.create(nil)
	theirs := w.create(func(r *Request) { r.Product = "other" })

	// The first one's end is stored before the second one's, and commits after it.
	tx, err := w.pool.Begin(t.Context())
	w.ok(err)
	defer func() { _ = tx.Rollback(t.Context()) }()
	w.ok(queries.New(tx).JobStopped(t.Context(), queries.JobStoppedParams{ID: first, State: "cancelled"}))
	w.ok(w.j.Cancel(t.Context(), second))
	w.ok(w.j.Cancel(t.Context(), theirs))
	read() // the second is there, and a reader who had seen it would pass the first one by
	w.ok(tx.Commit(t.Context()))
	read(first, second)
	read()
	w.ok(w.j.Expire(t.Context(), third))
	read(third)
	fourth := w.create(nil)
	w.ok(queries.New(w.pool).JobsFailed(t.Context(), queries.JobsFailedParams{Jobs: []uuid.UUID{fourth}, Error: "not_audio", Info: []byte("{}")}))
	read(fourth) // completed is in cmd/server's tests

	ends, next, err := w.j.Ends(t.Context(), "app", "", 2)
	w.ok(err)
	if len(ends) != 2 || ends[1].Reference != "mine" || ends[1].State != "cancelled" || ends[0].ID == uuid.Nil {
		t.Errorf("%+v", ends)
	}
	if rest, _, err := w.j.Ends(t.Context(), "app", next, 2); err != nil || len(rest) != 2 || rest[0].Job != third || rest[0].State != "expired" || rest[1].State != "failed" {
		t.Errorf("the second page: %+v, %v", rest, err)
	}
	for _, wrong := range []string{"x", "1", "1.", ".", "-1." + uuid.NewString(), "1." + uuid.NewString() + "x", "1; drop.x", "99999999999999999999." + uuid.NewString()} {
		if _, _, err := w.j.Ends(t.Context(), "app", wrong, 2); !errors.Is(err, ErrPlace) {
			t.Errorf("%q: %v", wrong, err)
		}
	}
}
