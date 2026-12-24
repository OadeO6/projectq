// Package logging writes one JSON object per line. What a line is about (its job, Work and attempt) travels in the context,
// so that every line written on the way carries it and one job can be followed through every part (R12, R13).
// The workers write the same form: workers/src/projectq_workers/logs.py.
package logging

import (
	"cmp"
	"context"
	"errors"
	"io"
	"log/slog"
	"time"
)

// About names what the lines written with a context are about. Empty fields are left out.
type About struct {
	Job, Work, Attempt string
}

// IDs are the names and values of what is known.
func (a About) IDs() (known [][2]string) {
	for _, v := range [][2]string{{"job", a.Job}, {"work", a.Work}, {"attempt", a.Attempt}} {
		if v[1] != "" {
			known = append(known, v)
		}
	}
	return known
}

// over returns a, with what it leaves empty taken from b.
func (a About) over(b About) About {
	return About{Job: cmp.Or(a.Job, b.Job), Work: cmp.Or(a.Work, b.Work), Attempt: cmp.Or(a.Attempt, b.Attempt)}
}

// about lets the handler find the About inside an error that is logged: a fault.Fault, also a wrapped one.
func (a About) about() About { return a }

func within(v any) (a About) {
	defer func() { _ = recover() }() // a nil *Fault holds none, and logging it must not end the program
	var f interface{ about() About }
	if err, ok := v.(error); ok && errors.As(err, &f) {
		a = f.about()
	}
	return a
}

type key struct{}

// With returns a context whose lines also carry a. What was already known and is not in a stays.
func With(ctx context.Context, a About) context.Context {
	return context.WithValue(ctx, key{}, a.over(Of(ctx)))
}

// Of returns what a context is about.
func Of(ctx context.Context) About {
	a, _ := ctx.Value(key{}).(About)
	return a
}

// New makes a logger. part says which program writes: "backend".
//
// time, level, msg, part, job, work and attempt are taken: a field of a line's own needs another name. Inside a group
// (WithGroup) the ids would land in the group, so we do not use groups.
func New(w io.Writer, part string) *slog.Logger {
	h := slog.NewJSONHandler(w, &slog.HandlerOptions{ReplaceAttr: func(_ []string, a slog.Attr) slog.Attr {
		if a.Value.Kind() == slog.KindTime { // the line's own time, and any other
			return slog.String(a.Key, a.Value.Time().UTC().Format(TimeFormat))
		}
		return a
	}})
	return slog.New(handler{h}).With("part", part)
}

// TimeFormat is how a moment is written everywhere: UTC, to the millisecond (docs/code-structure.md, Conventions).
const TimeFormat = "2006-01-02T15:04:05.000Z"

type handler struct{ slog.Handler }

func (h handler) Handle(ctx context.Context, r slog.Record) error {
	a := Of(ctx)
	r.Attrs(func(field slog.Attr) bool { // where a fault is logged, the context may know nothing of the job any more
		a = a.over(within(field.Value.Any()))
		return true
	})
	for _, v := range a.IDs() {
		r.AddAttrs(slog.String(v[0], v[1]))
	}
	return h.Handler.Handle(ctx, r)
}

func (h handler) WithAttrs(as []slog.Attr) slog.Handler { return handler{h.Handler.WithAttrs(as)} }
func (h handler) WithGroup(name string) slog.Handler    { return handler{h.Handler.WithGroup(name)} }

// Discard is a logger for tests that do not look at the lines.
func Discard() *slog.Logger { return slog.New(slog.DiscardHandler) }

// Since is a duration as it is written everywhere: whole milliseconds.
func Since(t time.Time) int64 { return time.Since(t).Milliseconds() }
