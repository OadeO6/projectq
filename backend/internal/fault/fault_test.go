package fault

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"strings"
	"testing"

	"github.com/google/go-cmp/cmp"

	"projectq/backend/internal/logging"
)

func TestFault(t *testing.T) {
	ctx := logging.With(context.Background(), logging.About{Job: "j1", Attempt: "a1"})
	f := New(ctx, "send", "hatchet_unreachable", true, io.ErrUnexpectedEOF)
	if got := f.Error(); got != "send: hatchet_unreachable: unexpected EOF (job j1) (attempt a1)" {
		t.Error(got)
	}
	wrapped := fmt.Errorf("while creating a job: %w", f)
	if !Retryable(wrapped) || !errors.Is(wrapped, io.ErrUnexpectedEOF) {
		t.Error("the fault is lost inside another error")
	}
	if Retryable(New(ctx, "check", "not_audio", false, nil)) || Retryable(io.EOF) || Retryable(nil) {
		t.Error("retryable without anybody saying so")
	}

	var out bytes.Buffer
	logging.New(&out, "backend").Error("failed", "error", f) // further up, where the context knows no job
	var line struct {
		Job, Attempt string
		Error        map[string]any
	}
	if err := json.Unmarshal(out.Bytes(), &line); err != nil {
		t.Fatal(err)
	}
	want := map[string]any{"step": "send", "code": "hatchet_unreachable", "retryable": true, "cause": "unexpected EOF"}
	if d := cmp.Diff(want, line.Error); d != "" || line.Job != "j1" || line.Attempt != "a1" {
		t.Errorf("%s: %s", out.String(), d)
	}
}

// Whatever is logged as an error, the line is written, with the ids that are known.
func TestAFaultOnALine(t *testing.T) {
	f := New(logging.With(context.Background(), logging.About{Job: "j1", Work: "w1"}), "send", "hatchet_unreachable", true, nil)
	other := logging.With(context.Background(), logging.About{Job: "j2"})
	var none *Fault
	for _, c := range []struct {
		name      string
		ctx       context.Context
		err       error
		job, work string
	}{
		{"wrapped", context.Background(), fmt.Errorf("while sending: %w", f), "j1", "w1"},
		{"the context knows better", other, f, "j2", "w1"},
		{"another error", other, io.EOF, "j2", ""},
		{"a nil fault", other, none, "j2", ""},
		{"nil", context.Background(), nil, "", ""},
	} {
		var out bytes.Buffer
		logging.New(&out, "backend").ErrorContext(c.ctx, "failed", "error", c.err)
		var line struct{ Msg, Job, Work string }
		if err := json.Unmarshal(out.Bytes(), &line); err != nil || line.Msg != "failed" || line.Job != c.job || line.Work != c.work {
			t.Errorf("%s: %q (%v)", c.name, out.String(), err)
		}
	}
}

// A nil *Fault in an error is somebody's mistake. It must not end the program where the error is looked at.
func TestANilFaultCanBeLookedAt(t *testing.T) {
	var none *Fault
	var err error = none
	var other *os.PathError
	if Retryable(err) || errors.Is(err, io.EOF) || errors.As(err, &other) || err.Error() == "" {
		t.Error("a nil fault says something")
	}
	var out bytes.Buffer
	logging.New(&out, "backend").Error("failed", "error", New(context.Background(), "send", "internal", false, none))
	if !strings.Contains(out.String(), `"code":"internal"`) {
		t.Error(out.String())
	}
}
