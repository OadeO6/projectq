package httpapi

import (
	"bytes"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"
	"unicode/utf8"

	"github.com/google/go-cmp/cmp"
	"github.com/prometheus/client_golang/prometheus"
	"go.opentelemetry.io/otel"
	"go.opentelemetry.io/otel/codes"
	sdktrace "go.opentelemetry.io/otel/sdk/trace"
	"go.opentelemetry.io/otel/sdk/trace/tracetest"
	"go.opentelemetry.io/otel/trace"

	"projectq/backend/internal/logging"
)

// spans records what is traced during a test.
func spans(t *testing.T) *tracetest.SpanRecorder {
	was := otel.GetTracerProvider()
	t.Cleanup(func() { otel.SetTracerProvider(was) })
	r := tracetest.NewSpanRecorder()
	otel.SetTracerProvider(sdktrace.NewTracerProvider(sdktrace.WithSpanProcessor(r)))
	return r
}

func TestARequestIsOneSpanWithItsLogLines(t *testing.T) {
	const theirs, parent = "0af7651916cd43dd8448eb211c80319c", "b7ad6b7169203331"
	for _, side := range []Side{Public, Internal} {
		t.Run(string(side), func(t *testing.T) {
			recorded := spans(t)
			var out bytes.Buffer
			log := logging.New(&out, "test")
			r := NewRouter(side, log, prometheus.NewRegistry())
			r.Get("/v1/jobs/{id}", func(w http.ResponseWriter, r *http.Request) {
				ctx := logging.With(r.Context(), logging.About{Job: "j1"})
				log.InfoContext(ctx, "inside")
				w.WriteHeader(http.StatusBadGateway)
			})
			for _, probe := range []string{"/healthz", "/readyz", "/metrics"} {
				r.Get(probe, func(http.ResponseWriter, *http.Request) {})
			}
			for _, path := range []string{"/v1/jobs/7?key=a-secret", "/healthz", "/readyz", "/metrics"} {
				req := httptest.NewRequest("GET", path, nil)
				req.Header.Set("traceparent", "00-"+theirs+"-"+parent+"-01")
				r.ServeHTTP(httptest.NewRecorder(), req)
			}

			ended := recorded.Ended()
			if len(ended) != 1 {
				t.Fatalf("%d spans for a request and three probes", len(ended))
			}
			s := ended[0]
			has := map[string]string{}
			for _, a := range s.Attributes() {
				has[string(a.Key)] = a.Value.String()
			}
			want := map[string]string{"http.request.method": "GET", "http.route": "/v1/jobs/{id}",
				"http.response.status_code": "502", "job": "j1", "request": has["request"]}
			if d := cmp.Diff(want, has); d != "" || has["request"] == "" || s.Name() != "GET /v1/jobs/{id}" || s.Status().Code != codes.Error || s.SpanKind() != trace.SpanKindServer {
				t.Errorf("%s %v %v: %s", s.Name(), s.Status(), s.SpanKind(), d)
			}
			// Our own workers go on with their trace. A stranger's is only linked to.
			ours := s.SpanContext().TraceID().String()
			if side == Internal && (ours != theirs || s.Parent().SpanID().String() != parent) {
				t.Errorf("the worker's trace ends here: %v", s.Parent())
			}
			if side == Public && (ours == theirs || s.Parent().IsValid() || len(s.Links()) != 1 || s.Links()[0].SpanContext.TraceID().String() != theirs) {
				t.Errorf("a stranger chose the trace, or is not linked: %s, %v, %v", ours, s.Parent(), s.Links())
			}
			for _, l := range strings.Split(strings.TrimSpace(out.String()), "\n") {
				var line struct{ Trace, Span string }
				if err := json.Unmarshal([]byte(l), &line); err != nil || line.Trace != ours || line.Span != s.SpanContext().SpanID().String() {
					t.Errorf("not in the trace %s: %s", ours, l)
				}
			}
			if n := strings.Count(out.String(), "\n"); n != 2 {
				t.Errorf("%d lines", n)
			}
		})
	}
}

// However a handler ends, its span ends once, and a panic's text stays in the log.
func TestASpanEndsHoweverTheHandlerDoes(t *testing.T) {
	recorded := spans(t)
	r := NewRouter(Public, logging.Discard(), prometheus.NewRegistry())
	r.Get("/broken", func(http.ResponseWriter, *http.Request) { panic("https://r2/x?X-Amz-Signature=1") })
	r.Get("/late", func(w http.ResponseWriter, _ *http.Request) {
		w.WriteHeader(202)
		panic("https://r2/x?X-Amz-Signature=1")
	})
	r.Get("/dropped", func(http.ResponseWriter, *http.Request) { panic(http.ErrAbortHandler) })
	for i, path := range []string{"/broken", "/late", "/dropped"} {
		func() {
			defer func() { _ = recover() }()
			r.ServeHTTP(httptest.NewRecorder(), httptest.NewRequest("GET", path, nil))
		}()
		ended := recorded.Ended()
		if len(ended) != i+1 {
			t.Fatalf("%s: %d spans", path, len(ended))
		}
		s := ended[i]
		if path != "/dropped" && s.Status().Code != codes.Error {
			t.Errorf("%s: %v", path, s.Status())
		}
		if len(s.Events()) != 0 || strings.Contains(fmt.Sprint(s.Status(), s.Attributes()), "Signature") {
			t.Errorf("%s: the panic's text is in the span: %v %v %v", path, s.Status(), s.Events(), s.Attributes())
		}
	}
}

// Spans are sent together: what one caller sends must not cost the others theirs, nor fill the memory or the receiver.
func TestNothingACallerSendsIsInASpan(t *testing.T) {
	for _, side := range []Side{Public, Internal} {
		recorded := spans(t)
		r := NewRouter(side, logging.Discard(), prometheus.NewRegistry())
		r.Get("/healthz", func(http.ResponseWriter, *http.Request) {}) // without any route, chi skips what every route needs
		long := strings.Repeat("x", 5000)
		for _, req := range []*http.Request{httptest.NewRequest("GET", "/%ff", nil), httptest.NewRequest("GET", "/"+long, nil), httptest.NewRequest(long, "/", nil)} {
			req.Header.Set("traceparent", "00-0af7651916cd43dd8448eb211c80319c-b7ad6b7169203331-01")
			req.Header.Set("tracestate", "evil="+long[:200])
			r.ServeHTTP(httptest.NewRecorder(), req)
		}
		for _, s := range recorded.Ended() {
			all := fmt.Sprint(s.Name(), s.Attributes(), s.SpanContext().TraceState(), s.Parent().TraceState())
			for _, l := range s.Links() {
				all += l.SpanContext.TraceState().String()
			}
			if !utf8.ValidString(all) || strings.Contains(all, "xxx") || len(all) > 400 {
				t.Errorf("%s, %d characters: %.300q", side, len(all), all)
			}
		}
		if n := len(recorded.Ended()); n != 3 {
			t.Errorf("%s: %d spans", side, n)
		}
	}
}

func TestTheTimeOfARequestIsInSeconds(t *testing.T) {
	registry := prometheus.NewRegistry()
	r := NewRouter(Public, logging.Discard(), registry)
	r.Get("/slow", func(http.ResponseWriter, *http.Request) { time.Sleep(30 * time.Millisecond) })
	r.ServeHTTP(httptest.NewRecorder(), httptest.NewRequest("GET", "/slow", nil))
	families, err := registry.Gather()
	if err != nil {
		t.Fatal(err)
	}
	if took := families[0].GetMetric()[0].GetHistogram().GetSampleSum(); took < 0.03 || took > 3 {
		t.Errorf("30 ms measured as %v", took)
	}
}

func TestRouter(t *testing.T) {
	var log bytes.Buffer
	registry := prometheus.NewRegistry()
	r := NewRouter(Public, logging.New(&log, "test"), registry)
	r.Get("/v1/jobs/{id}", func(w http.ResponseWriter, _ *http.Request) { w.WriteHeader(http.StatusNoContent) })
	r.Get("/broken", func(http.ResponseWriter, *http.Request) { panic("a bug") })
	r.Get("/late", func(w http.ResponseWriter, _ *http.Request) { w.WriteHeader(http.StatusAccepted); panic("a late bug") })
	r.Get("/dropped", func(http.ResponseWriter, *http.Request) { panic(http.ErrAbortHandler) })
	r.Get("/healthz", func(http.ResponseWriter, *http.Request) {})
	r.Post("/body", func(w http.ResponseWriter, r *http.Request) {
		var tooBig *http.MaxBytesError
		if _, err := io.Copy(io.Discard, r.Body); errors.As(err, &tooBig) {
			w.WriteHeader(http.StatusRequestEntityTooLarge)
		}
	})

	for _, c := range []struct {
		name, method, address string
		body                  int
		status                int
		code                  string // of the error answered
		lines                 []string
	}{
		{"a route", "GET", "/v1/jobs/7?key=a-secret", 0, 204, "", []string{"INFO"}},
		{"no such address", "GET", "/nowhere", 0, 404, "not_found", []string{"INFO"}},
		{"another method", "DELETE", "/v1/jobs/7", 0, 405, "method_not_allowed", []string{"INFO"}},
		{"a panic", "GET", "/broken", 0, 500, "internal", []string{"ERROR", "ERROR"}},
		{"a panic after the answer began", "GET", "/late", 0, 202, "", []string{"ERROR", "INFO"}},
		{"a handler that drops the connection", "GET", "/dropped", 0, 200, "", nil},
		{"only the head", "HEAD", "/v1/jobs/7", 0, 204, "", []string{"INFO"}},
		{"a probe", "GET", "/healthz", 0, 200, "", nil},
		{"a body within the limit", "POST", "/body", int(maxBody[Public]), 200, "", []string{"INFO"}},
		{"a body over the limit", "POST", "/body", int(maxBody[Public]) + 1, 413, "", []string{"INFO"}},
	} {
		t.Run(c.name, func(t *testing.T) {
			log.Reset()
			req := httptest.NewRequest(c.method, c.address, strings.NewReader(strings.Repeat("x", c.body)))
			req.Header.Set("X-Forwarded-For", "6.6.6.6")
			req.Header.Set("X-Request-Id", "chosen-by-the-caller")
			res := httptest.NewRecorder()
			var dropped any
			func() {
				defer func() { dropped = recover() }()
				r.ServeHTTP(res, req)
			}()
			err, _ := dropped.(error)
			if want := c.address == "/late" || c.address == "/dropped"; errors.Is(err, http.ErrAbortHandler) != want {
				t.Errorf("connection dropped: %v, want %v", dropped, want)
			}
			if res.Code != c.status {
				t.Errorf("answered %d, want %d", res.Code, c.status)
			}
			if c.code != "" {
				var a ErrorAnswer
				if err := json.Unmarshal(res.Body.Bytes(), &a); err != nil || a.Error.Code != c.code || a.Error.Message == "" {
					t.Errorf("answered %q (%v), want the code %s", res.Body, err, c.code)
				}
				if ct := res.Header().Get("Content-Type"); ct != "application/json" {
					t.Errorf("content type %q", ct)
				}
			} else if res.Body.Len() != 0 {
				t.Errorf("something was added to the handler's answer: %q", res.Body)
			}
			if s := log.String(); strings.Contains(s, "secret") || strings.Contains(s, "chosen-by-the-caller") || strings.Contains(s, "6.6.6.6") {
				t.Errorf("the log holds the query, or believes a caller's header:\n%s", s)
			}
			var levels []string
			for dec := json.NewDecoder(&log); ; {
				var line struct{ Level, Msg, Request, From, Route string }
				if err := dec.Decode(&line); err == io.EOF {
					break
				} else if err != nil {
					t.Fatal(err)
				}
				levels = append(levels, line.Level)
				if line.Request == "" || line.Request != res.Header().Get("X-Request-Id") || line.From != "192.0.2.1" {
					t.Errorf("line without its request id or address: %+v", line)
				}
				if strings.HasPrefix(c.address, "/v1/") && c.status == 204 && line.Route != "/v1/jobs/{id}" {
					t.Errorf("line without its route: %+v", line)
				}
			}
			if strings.Join(levels, " ") != strings.Join(c.lines, " ") {
				t.Errorf("logged %v, want %v", levels, c.lines)
			}
		})
	}
	// Every request was counted, under labels that nobody outside can choose.
	r.ServeHTTP(httptest.NewRecorder(), httptest.NewRequest("BREW", "/v1/jobs/7", nil))
	counted := map[string]uint64{}
	families, err := registry.Gather()
	if err != nil {
		t.Fatal(err)
	}
	for _, m := range families[0].GetMetric() {
		var labels []string
		for _, l := range m.GetLabel() {
			labels = append(labels, l.GetValue())
		}
		counted[strings.Join(labels, " ")] = m.GetHistogram().GetSampleCount()
	}
	want := map[string]uint64{
		"GET /v1/jobs/{id} public 204": 1, "HEAD /v1/jobs/{id} public 204": 1, "GET unmatched public 404": 1,
		"DELETE unmatched public 405": 1, "other unmatched public 405": 1, "GET /broken public 500": 1, "GET /late public 202": 1,
		"GET /healthz public 200": 1, "POST /body public 200": 1, "POST /body public 413": 1,
	}
	if d := cmp.Diff(want, counted); d != "" {
		t.Error(d)
	}
}
