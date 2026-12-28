package jobs

import (
	"testing"
	"time"

	"github.com/google/go-cmp/cmp"
	"github.com/google/uuid"
)

var one, two, three = uuid.UUID{1}, uuid.UUID{2}, uuid.UUID{3}

func TestDecide(t *testing.T) {
	for _, c := range []struct {
		name  string
		force bool
		known known
		want  verdict
	}{
		{"nothing is known", false, known{}, begin},
		{"known already", false, known{recognition: &one}, reuse},
		{"known, and made again at this moment for somebody who forced it", false, known{recognition: &one, work: &two}, reuse},
		{"known, and it crashed once: the result counts", false, known{recognition: &one, crashed: true}, reuse},
		{"it crashed this build", false, known{crashed: true}, refused},
		{"it crashed this build, and somebody forced it", false, known{crashed: true, work: &one}, refused},
		{"under way", false, known{work: &one}, join},
		{"forced: again, although it is known", true, known{recognition: &one}, begin},
		{"forced: again, although it crashed", true, known{crashed: true}, begin},
		{"forced, but under way: one at a time", true, known{recognition: &one, work: &two}, join},
	} {
		if got := decide(c.force, c.known); got != c.want {
			t.Errorf("%s: %d, want %d", c.name, got, c.want)
		}
	}
}

func TestPlace(t *testing.T) {
	cpu := func(id uuid.UUID, p Priority, atWork bool) sending { return sending{id, "cpu", p, atWork} }
	gpu := func(id uuid.UUID, p Priority, atWork bool) sending { return sending{id, "gpu", p, atWork} }
	for _, c := range []struct {
		name  string
		under []sending
		mode  string
		p     Priority
		want  *placement
	}{
		{"as urgent as the copy there is", []sending{cpu(one, Normal, false)}, "cpu", Normal, nil},
		{"less urgent", []sending{cpu(one, Waiting, false)}, "cpu", Background, nil},
		{"more urgent: in its place", []sending{cpu(one, Normal, false)}, "cpu", Waiting, &placement{"cpu", Waiting, []uuid.UUID{one}}},
		{"more urgent, but a node is at work", []sending{cpu(one, Normal, true)}, "cpu", Waiting, nil},
		{"wants the GPU: the copy on the CPU stays", []sending{cpu(one, Normal, false)}, "gpu", Normal, &placement{"gpu", Normal, nil}},
		{"wants the GPU, and a CPU is at work", []sending{cpu(one, Normal, true)}, "gpu", Background, &placement{"gpu", Normal, nil}},
		{"wants the CPU, and it is on the GPU", []sending{gpu(one, Normal, false)}, "cpu", Normal, nil},
		{"wants the CPU, more urgently: on the GPU all the same", []sending{gpu(one, Normal, false)}, "cpu", Waiting, &placement{"gpu", Waiting, []uuid.UUID{one}}},
		{"both are under way, and the GPU is at work", []sending{cpu(one, Normal, false), gpu(two, Normal, true)}, "gpu", Waiting, nil},
		{"both are under way, and only the CPU is at work", []sending{cpu(one, Normal, true), gpu(two, Normal, false)}, "gpu", Waiting, &placement{"gpu", Waiting, []uuid.UUID{two}}},
		{"a rendering has no mode", []sending{{three, "", Background, false}}, "", Waiting, &placement{"", Waiting, []uuid.UUID{three}}},
		{"nothing is under way", nil, "cpu", Normal, &placement{"cpu", Normal, nil}},
	} {
		if d := cmp.Diff(c.want, place(c.under, c.mode, c.p), cmp.AllowUnexported(placement{})); d != "" {
			t.Errorf("%s: %s", c.name, d)
		}
	}
}

func TestReceive(t *testing.T) {
	for _, c := range []struct {
		open, have bool
		want       outcome
	}{{true, false, accepted}, {true, true, accepted}, {false, true, late}, {false, false, kept}} {
		if got := receive(c.open, c.have); got != c.want {
			t.Errorf("open %t, have %t: %s, want %s", c.open, c.have, got, c.want)
		}
	}
}

func TestShown(t *testing.T) {
	for _, c := range []struct {
		code      string
		again     bool
		public    string
		retryable bool
	}{
		{"too_long", false, "too_long", false},
		{"not_audio", true, "not_audio", false},
		{"engine_crashed", true, "processing_failed", false},
		{"storage_failed", true, "processing_failed", true},
		{"engine_failed", false, "processing_failed", false},
		{"a_code_of_tomorrow", true, "processing_failed", true},
	} {
		if public, retryable := shown(c.code, c.again); public != c.public || retryable != c.retryable {
			t.Errorf("%s: %s %t, want %s %t", c.code, public, retryable, c.public, c.retryable)
		}
	}
}

// A worker reports at least every 30 s while a task runs (docs/system-design.md; its own tests hold it to that). Several may
// come late on a slow server, and it is still at work.
func TestANodeIsNotSilentBecauseAFewReportsAreLate(t *testing.T) {
	const report = 30 * time.Second
	if late := Silence / report; late < 4 {
		t.Errorf("a node counts as silent after %d reports that did not come", late)
	}
}
