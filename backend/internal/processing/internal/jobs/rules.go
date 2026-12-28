package jobs

import (
	"slices"

	"github.com/google/uuid"
)

// The rules of docs/data-model.md that decide something, without a database: each takes the state and says what to do.

// Priority orders the runs of one task. Hatchet has the same three.
type Priority int16

// The three priorities of docs/api.md.
const (
	Background Priority = iota + 1
	Normal
	Waiting // somebody is looking at the screen
)

// verdict is what becomes of a job once its Audio is known.
type verdict int

const (
	begin   verdict = iota // new Work
	join                   // wait on the Work that is open
	reuse                  // the Recognition there is
	refused                // this build crashed on this very sound
)

// known is what we hold of an Audio when a job for it arrives.
type known struct {
	recognition *uuid.UUID // the one to reuse
	crashed     bool
	work        *uuid.UUID // the open one
}

// runsOn is the mode a job is processed in: the one it asked for, or the other one when that cannot serve and the job
// allows it (R8).
func runsOn(asked string, allowOther, gpu bool) string {
	if asked == "gpu" && !gpu && allowOther {
		return "cpu"
	}
	return asked
}

func decide(force bool, k known) verdict {
	switch {
	case k.recognition != nil && !force:
		return reuse
	case k.crashed && !force:
		return refused
	case k.work != nil:
		return join
	}
	return begin
}

// sending is a Dispatch that is under way.
type sending struct {
	id       uuid.UUID
	mode     string // "" for a rendering: it has none
	priority Priority
	atWork   bool // a node is working on it
}

// placement is a Dispatch to be made.
type placement struct {
	mode     string
	priority Priority
	instead  []uuid.UUID // of these, which nobody has begun
}

// place says how something that is under way has to be sent again for one more who waits for it. nil: it is placed well
// enough, or being worked on already, and a second copy would only do the same work beside the first.
//
// A copy on the CPU stays when one for the GPU is added: whichever finishes first counts, and the GPU may be away.
func place(under []sending, mode string, p Priority) *placement {
	if slices.ContainsFunc(under, func(s sending) bool { return s.mode == "gpu" }) {
		mode = "gpu" // never back to the slower one
	}
	to := &placement{mode: mode, priority: p}
	for _, s := range under {
		if s.mode != mode {
			to.priority = max(to.priority, s.priority)
			continue
		}
		if s.atWork || s.priority >= p {
			return nil
		}
		to.instead = append(to.instead, s.id)
	}
	return to
}

// outcome is what a worker is told about its result: the receipt of the contract.
type outcome = string

const (
	accepted outcome = "accepted" // it is the result
	late     outcome = "late"     // another came first
	kept     outcome = "kept"     // nobody waits for it any more; it was paid for, and the next who asks gets it
)

// receive decides about a result for something that is open, or done, or has failed or was cancelled. have: we hold the
// same already.
func receive(open, have bool) outcome {
	switch {
	case open:
		return accepted
	case have:
		return late
	}
	return kept
}

// The codes that are more than text here. All of them: packages/contracts/schemas/node.schema.json.
const (
	engineCrashed    = "engine_crashed"
	processingFailed = "processing_failed"
	stopped          = "cancelled" // the worker was told to stop: no fault
)

var fileCodes = []string{"empty_file", "not_audio", "no_audio_stream", "no_audio_samples", "audio_too_short", "decode_failed", "too_long", "too_big"}

// shown turns the code of a failure into what the caller sees, and whether sending the same again makes sense. What is
// wrong with a file is said as it is; everything else is our fault, and which one is for us (docs/api.md).
func shown(code string, again bool) (string, bool) {
	if slices.Contains(fileCodes, code) {
		return code, false
	}
	return processingFailed, again && code != engineCrashed
}
