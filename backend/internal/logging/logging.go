// Package logging writes one JSON object per line. What a line is about (its job, Work and attempt) travels in the context,
// so that every line written on the way carries it and one job can be followed through every part (R12, R13).
// The workers write the same form: workers/src/projectq_workers/logs.py.
package logging

import (
	"context"
	"io"
	"log/slog"
	"time"
)

// About names what the lines written with a context are about. Empty fields are left out.
type About struct {
	Job, Work, Attempt string
}

type key struct{}

// With returns a context whose lines also carry a. What was already known and is not in a stays.
func With(ctx context.Context, a About) context.Context {
	was := Of(ctx)
	if a.Job == "" {
		a.Job = was.Job
	}
	if a.Work == "" {
		a.Work = was.Work
	}
	if a.Attempt == "" {
		a.Attempt = was.Attempt
	}
	return context.WithValue(ctx, key{}, a)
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
	for _, v := range []struct{ name, id string }{{"job", a.Job}, {"work", a.Work}, {"attempt", a.Attempt}} {
		if v.id != "" {
			r.AddAttrs(slog.String(v.name, v.id))
		}
	}
	return h.Handler.Handle(ctx, r)
}

func (h handler) WithAttrs(as []slog.Attr) slog.Handler { return handler{h.Handler.WithAttrs(as)} }
func (h handler) WithGroup(name string) slog.Handler    { return handler{h.Handler.WithGroup(name)} }

// Discard is a logger for tests that do not look at the lines.
func Discard() *slog.Logger { return slog.New(slog.DiscardHandler) }

// Since is a duration as it is written everywhere: whole milliseconds.
func Since(t time.Time) int64 { return time.Since(t).Milliseconds() }
