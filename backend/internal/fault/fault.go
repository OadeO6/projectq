// Package fault is the one error type for a step that failed: which job, which step, and whether trying again can help.
// The workers have the same: workers/src/projectq_workers/fault.py.
package fault

import (
	"context"
	"errors"
	"fmt"
	"log/slog"

	"projectq/backend/internal/logging"
)

// Fault says what failed. Code is stable and for programs; Err is for people.
type Fault struct {
	logging.About
	Step      string // what was being done: "send", "store_result"
	Code      string // e.g. "hatchet_unreachable"
	Retryable bool   // would the same thing, tried again, have a chance?
	Err       error
}

// New takes the job, Work and attempt from the context.
func New(ctx context.Context, step, code string, retryable bool, err error) *Fault {
	return &Fault{About: logging.Of(ctx), Step: step, Code: code, Retryable: retryable, Err: err}
}

func (f *Fault) Error() string {
	s := f.Step + ": " + f.Code
	if f.Err != nil {
		s += ": " + f.Err.Error()
	}
	for _, v := range f.ids() {
		s += fmt.Sprintf(" (%s %s)", v[0], v[1])
	}
	return s
}

func (f *Fault) ids() (known [][2]string) {
	for _, v := range [][2]string{{"job", f.Job}, {"work", f.Work}, {"attempt", f.Attempt}} {
		if v[1] != "" {
			known = append(known, v)
		}
	}
	return known
}

func (f *Fault) Unwrap() error { return f.Err }

// LogValue writes the parts as fields, so that lines can be searched by code. The ids too: where a fault is logged, the
// context may know nothing of the job any more.
func (f *Fault) LogValue() slog.Value {
	as := []slog.Attr{slog.String("step", f.Step), slog.String("code", f.Code), slog.Bool("retryable", f.Retryable)}
	for _, v := range f.ids() {
		as = append(as, slog.String(v[0], v[1]))
	}
	if f.Err != nil {
		as = append(as, slog.String("cause", f.Err.Error()))
	}
	return slog.GroupValue(as...)
}

// Retryable reports whether trying again can help. An error that is not a Fault was not foreseen: it is not retried
// blindly.
func Retryable(err error) bool {
	var f *Fault
	return errors.As(err, &f) && f.Retryable
}
