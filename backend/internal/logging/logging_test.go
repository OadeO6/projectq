package logging

import (
	"bytes"
	"context"
	"encoding/json"
	"testing"
	"time"

	"github.com/google/go-cmp/cmp"
)

// The workers write the same line: workers/tests/test_logs.py.
func TestLine(t *testing.T) {
	var out bytes.Buffer
	log := New(&out, "backend")
	ctx := With(context.Background(), About{Job: "j1"})
	inner := With(ctx, About{Work: "w1", Attempt: "a1"})
	log.InfoContext(inner, "stage began", "stage", "read", "at", time.UnixMilli(1500))
	log.With("n", 1).WarnContext(ctx, "again") // what With and an inner context add stays apart
	log.Info("no job")

	want := []map[string]any{
		{"level": "INFO", "msg": "stage began", "part": "backend", "job": "j1", "work": "w1", "attempt": "a1", "stage": "read"},
		{"level": "WARN", "msg": "again", "part": "backend", "job": "j1", "n": 1.0},
		{"level": "INFO", "msg": "no job", "part": "backend"},
	}
	dec := json.NewDecoder(&out)
	for _, w := range want {
		var got map[string]any
		if err := dec.Decode(&got); err != nil {
			t.Fatal(err)
		}
		at, err := time.Parse(TimeFormat, got["time"].(string))
		if err != nil || time.Since(at) > time.Minute || time.Until(at) > time.Minute {
			t.Errorf("time %v: %v", got["time"], err)
		}
		delete(got, "time")
		delete(got, "at")
		if d := cmp.Diff(w, got); d != "" {
			t.Error(d)
		}
	}
}
