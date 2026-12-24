package logging

import (
	"bytes"
	"context"
	"encoding/json"
	"strings"
	"testing"
	"time"

	"github.com/google/go-cmp/cmp"
	"go.opentelemetry.io/otel/trace"
)

// The workers write the same line: workers/tests/test_logs.py.
func TestLine(t *testing.T) {
	var out bytes.Buffer
	log := New(&out, "backend")
	ctx := With(context.Background(), About{Job: "j1"})
	inner := With(ctx, About{Work: "w1", Attempt: "a1"})
	log.InfoContext(inner, "stage began", "stage", "read", "at", time.UnixMilli(1500).In(time.FixedZone("", 3600)), "time", 7)
	log.With("n", 1).WarnContext(ctx, "again") // what With and an inner context add stays apart
	log.Info("no job")
	in := trace.ContextWithSpanContext(context.Background(), trace.NewSpanContext(trace.SpanContextConfig{TraceID: trace.TraceID{15: 1}, SpanID: trace.SpanID{7: 2}}))
	log.InfoContext(in, "in a trace")

	want := []map[string]any{
		{"level": "INFO", "msg": "stage began", "part": "backend", "job": "j1", "work": "w1", "attempt": "a1", "stage": "read", "at": "1970-01-01T00:00:01.500Z"},
		{"level": "WARN", "msg": "again", "part": "backend", "job": "j1", "n": 1.0},
		{"level": "INFO", "msg": "no job", "part": "backend"},
		{"level": "INFO", "msg": "in a trace", "part": "backend", "trace": "00000000000000000000000000000001", "span": "0000000000000002"},
	}
	// A line's own field called time does not end the program, and does not replace the line's.
	if s := out.String(); strings.Count(s, `,"time":7`) != 1 {
		t.Fatal(s)
	}
	dec := json.NewDecoder(strings.NewReader(strings.Replace(out.String(), `,"time":7`, "", 1)))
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
		if d := cmp.Diff(w, got); d != "" {
			t.Error(d)
		}
	}
}
