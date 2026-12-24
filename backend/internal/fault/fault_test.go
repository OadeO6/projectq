package fault

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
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
