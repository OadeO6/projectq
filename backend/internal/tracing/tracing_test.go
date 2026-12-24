package tracing

import (
	"bytes"
	"context"
	"io"
	"log/slog"
	"net/http"
	"net/http/httptest"
	"slices"
	"strings"
	"testing"
	"testing/synctest"
	"time"

	"go.opentelemetry.io/otel"
	"go.opentelemetry.io/otel/trace"

	"projectq/backend/internal/logging"
)

func setup(t *testing.T, endpoint string, log *slog.Logger) func(context.Context) error {
	t.Helper()
	was := otel.GetTracerProvider()
	t.Cleanup(func() { otel.SetTracerProvider(was) })
	stop, err := Setup(t.Context(), "projectq-test", "1262c40", endpoint, log)
	if err != nil {
		t.Fatal(err)
	}
	return stop
}

func TestWithoutAReceiverOnlyTheIdsExist(t *testing.T) {
	stop := setup(t, "", logging.Discard())
	ctx, span := otel.Tracer("test").Start(t.Context(), "a request")
	if span.IsRecording() || span.SpanContext().IsSampled() {
		t.Error("something is recorded, and nobody will ever read it")
	}
	carried := Carry(ctx)
	if !span.SpanContext().IsValid() || !strings.Contains(carried, span.SpanContext().TraceID().String()) {
		t.Errorf("no ids for the logs: %q", carried)
	}
	_, later := otel.Tracer("test").Start(Continue(context.Background(), carried), "the work")
	if later.SpanContext().TraceID() != span.SpanContext().TraceID() {
		t.Error("the trace was lost on the way through a row")
	}
	if err := stop(t.Context()); err != nil {
		t.Error(err)
	}
}

func TestCarryAndContinueNothing(t *testing.T) {
	if c := Carry(context.Background()); c != "" {
		t.Errorf("%q from no trace", c)
	}
	// The workers' library also sets the newer flag for random ids: 02, and 03 when sampled.
	for flags, sampled := range map[string]bool{"00": false, "01": true, "02": false, "03": true} {
		s := trace.SpanContextFromContext(Continue(context.Background(), "00-0af7651916cd43dd8448eb211c80319c-b7ad6b7169203331-"+flags))
		if !s.IsValid() || s.IsSampled() != sampled {
			t.Errorf("flags %s: %v, sampled %v", flags, s.IsValid(), s.IsSampled())
		}
	}
	for _, c := range []string{"", "nonsense", "00-00000000000000000000000000000000-0000000000000000-01"} {
		if trace.SpanContextFromContext(Continue(context.Background(), c)).IsValid() {
			t.Errorf("%q became a trace", c)
		}
	}
}

func TestSpansArriveAtTheReceiver(t *testing.T) {
	type request struct {
		path, body string
	}
	got := make(chan request, 1)
	srv := httptest.NewServer(http.HandlerFunc(func(_ http.ResponseWriter, r *http.Request) {
		b, _ := io.ReadAll(r.Body)
		got <- request{r.URL.Path, string(b)}
	}))
	defer srv.Close()
	stop := setup(t, srv.URL+"/v1/traces", logging.Discard())
	ctx, parent := otel.Tracer("test").Start(t.Context(), "a request")
	_, child := otel.Tracer("test").Start(ctx, "a part of it")
	child.End()
	parent.End()
	defer func() { _ = stop(context.Background()) }()
	for flags, recorded := range map[string]bool{"00": false, "01": true} { // whoever began the trace decided
		_, s := otel.Tracer("test").Start(Continue(context.Background(), "00-0af7651916cd43dd8448eb211c80319c-b7ad6b7169203331-"+flags), "x")
		if s.SpanContext().IsSampled() != recorded {
			t.Errorf("a trace with flags %s: recorded %v", flags, !recorded)
		}
	}
	if f := format.Fields(); slices.Contains(f, "baggage") {
		t.Errorf("a caller's baggage would travel on: %v", f)
	}
	r := <-got
	id := parent.SpanContext().TraceID()
	if r.path != "/v1/traces" || strings.Count(r.body, string(id[:])) != 2 ||
		!strings.Contains(r.body, "projectq-test") || !strings.Contains(r.body, "1262c40") || !strings.Contains(r.body, "a part of it") {
		t.Errorf("%s: %q", r.path, r.body)
	}
}

func TestAReceiverThatIsAwayIsLoggedOnceAndHoldsNobody(t *testing.T) {
	var out bytes.Buffer
	stop := setup(t, "http://127.0.0.1:1/v1/traces", logging.New(&out, "test"))
	_, span := otel.Tracer("test").Start(t.Context(), "a request")
	span.End()
	ctx, cancel := context.WithTimeout(t.Context(), 300*time.Millisecond)
	defer cancel()
	start := time.Now()
	_ = stop(ctx)
	if took := time.Since(start); took > time.Second {
		t.Errorf("held the program for %v", took)
	}
	for range 5 {
		otel.Handle(io.ErrUnexpectedEOF)
	}
	if n := strings.Count(out.String(), "traces are not arriving"); n != 1 {
		t.Errorf("%d lines:\n%s", n, out.String())
	}
}

func TestSetupRefusesWhatIsNoAddress(t *testing.T) {
	for _, endpoint := range []string{"127.0.0.1:4318", "yes", "ftp://x/y"} {
		if _, err := Setup(t.Context(), "x", "", endpoint, logging.Discard()); err == nil {
			t.Errorf("%q was taken", endpoint)
		}
	}
}

func TestAReceiverThatStaysAwayIsLoggedAgainAfterAMinute(t *testing.T) {
	synctest.Test(t, func(t *testing.T) {
		var out bytes.Buffer
		e := &errorLog{log: logging.New(&out, "test")}
		for range 130 { // seconds
			e.Handle(io.ErrUnexpectedEOF)
			time.Sleep(time.Second)
		}
		if n := strings.Count(out.String(), "\n"); n != 3 {
			t.Errorf("%d lines in 130 s", n)
		}
	})
}
