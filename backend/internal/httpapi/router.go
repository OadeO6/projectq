// Package httpapi is the public HTTP side of the backend. It translates requests into calls of the modules' services and
// holds no rules of its own (decision 0015). api.gen.go is generated from packages/contracts/openapi/api.json.
package httpapi

import (
	"cmp"
	"context"
	"crypto/rand"
	"encoding/json"
	"errors"
	"fmt"
	"log/slog"
	"net/http"
	"runtime/debug"
	"slices"
	"strconv"
	"time"

	"github.com/go-chi/chi/v5"
	"github.com/go-chi/chi/v5/middleware"
	"github.com/prometheus/client_golang/prometheus"
	"go.opentelemetry.io/otel"
	"go.opentelemetry.io/otel/attribute"
	"go.opentelemetry.io/otel/codes"
	semconv "go.opentelemetry.io/otel/semconv/v1.40.0"
	"go.opentelemetry.io/otel/trace"

	"projectq/backend/internal/logging"
	"projectq/backend/internal/tracing"
)

// The limits are far above any request we take: files go straight to storage, never through here. The largest is a worker's
// Recognition, about 2.6 kB for a minute of recording.
var maxBody = map[Side]int64{Public: 1 << 20, Internal: 16 << 20}

// Side is who a router serves.
type Side string

const (
	Public   Side = "public"   // anybody
	Internal Side = "internal" // our own: workers, probes, the owner
)

// NewRouter is an empty router with what every route needs: a request id, the caller's address, a trace, one log line
// and one measurement per request, an answer when a handler panics, and a limit on the body.
//
// The caller's address is the connection's. When Caddy stands in front (M4), this becomes ClientIPFromXFF with Caddy's
// address: chi's older RealIP believes whatever a client writes into a header.
func NewRouter(side Side, log *slog.Logger, metrics prometheus.Registerer) *chi.Mux {
	requests := prometheus.NewHistogramVec(prometheus.HistogramOpts{
		Name: "http_request_duration_seconds", Help: "Requests answered, by route and status, and how long they took.",
		ConstLabels: prometheus.Labels{"side": string(side)}, Buckets: prometheus.DefBuckets,
	}, []string{"method", "route", "status"})
	metrics.MustRegister(requests)

	r := chi.NewRouter()
	r.Use(requestID, middleware.ClientIPFromRemoteAddr, record(side, log, requests), middleware.RequestSize(maxBody[side]), middleware.GetHead)
	r.NotFound(func(w http.ResponseWriter, _ *http.Request) {
		refuse(w, http.StatusNotFound, Error{Code: "not_found", Message: "there is nothing at this address"})
	})
	r.MethodNotAllowed(func(w http.ResponseWriter, _ *http.Request) {
		refuse(w, http.StatusMethodNotAllowed, Error{Code: "method_not_allowed", Message: "this address does not take that method"})
	})
	return r
}

// requestID gives every request an id of ours, on its log lines and in the answer, so that a caller can name it. chi's own
// takes whatever the caller sends as X-Request-Id: any text of any length, or another request's id.
func requestID(next http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		id := rand.Text()
		w.Header().Set(middleware.RequestIDHeader, id)
		next.ServeHTTP(w, r.WithContext(context.WithValue(r.Context(), middleware.RequestIDKey, id)))
	})
}

// record gives each request its span, its log line and its place in the metrics, and turns a panic into an answer in the
// shape callers know. It stands in for ready-made middlewares (decision 0016, "What M0 found" and "What M0b found"): each
// of them does one of these things, and all of them need the route, which is known only after the request.
func record(side Side, log *slog.Logger, requests *prometheus.HistogramVec) func(http.Handler) http.Handler {
	return func(next http.Handler) http.Handler {
		return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			start := time.Now()
			ctx, span := begin(side, r)
			ww := middleware.NewWrapResponseWriter(w, r.ProtoMajor)
			defer func() {
				defer func() { span.End() }() // deferred directly, End would write a panic's text into the span
				about := []slog.Attr{slog.String("request", middleware.GetReqID(ctx)), slog.String("method", r.Method),
					slog.String("path", r.URL.Path), slog.String("from", middleware.GetClientIP(ctx))}
				v, begun := recover(), ww.Status() != 0
				if v != nil {
					if err, ok := v.(error); ok && errors.Is(err, http.ErrAbortHandler) {
						panic(v) // a handler's way of dropping the connection: no answer, so nothing to log or count
					}
					log.LogAttrs(ctx, slog.LevelError, "panic", append(about,
						slog.String("error", fmt.Sprint(v)), slog.String("stack", string(debug.Stack())))...)
					if !begun {
						refuse(ww, http.StatusInternalServerError, Error{Code: "internal", Message: "something went wrong on our side", Retryable: true})
					}
				}
				status, route := ww.Status(), cmp.Or(chi.RouteContext(ctx).RoutePattern(), "unmatched")
				if status == 0 {
					status = http.StatusOK // the handler wrote nothing
				}
				log.LogAttrs(ctx, level(r.URL.Path, status), "request", append(about,
					slog.String("route", route), // groups lines that differ only in an id
					slog.Int("status", status), slog.Int("bytes", ww.BytesWritten()), slog.Int64("took", logging.Since(start)))...)
				if ww.Header().Get("Content-Type") != "text/event-stream" { // a stream lasts for as long as somebody listens
					requests.WithLabelValues(known(r.Method), route, strconv.Itoa(status)).Observe(time.Since(start).Seconds())
				}
				span.SetName(known(r.Method) + " " + route)
				span.SetAttributes(semconv.HTTPRoute(route), semconv.HTTPResponseStatusCode(status))
				if status >= 500 || v != nil {
					span.SetStatus(codes.Error, "")
				}
				if v != nil && begun {
					panic(http.ErrAbortHandler) // half an answer went out: drop the connection, so that it does not look whole
				}
			}()
			next.ServeHTTP(ww, r.WithContext(ctx))
		})
	}
}

// begin opens the span of a request. Our own workers go on with the trace they are in. A stranger's header may not choose
// our trace ids, nor what is recorded: on the public side a request begins a trace of its own, linked to the caller's.
// Probes come every few seconds and are not traced.
//
// Nothing a caller sent goes into a span, not even the path: spans are kept in memory until they are sent, and sent
// together, so a long one costs memory and a malformed one costs its neighbours. The log line has the path and the trace.
func begin(side Side, r *http.Request) (context.Context, trace.Span) {
	ctx := r.Context()
	if probe(r.URL.Path) {
		return ctx, trace.SpanFromContext(ctx)
	}
	theirs := tracing.Continue(ctx, r.Header.Get("traceparent"))
	options := []trace.SpanStartOption{trace.WithSpanKind(trace.SpanKindServer), trace.WithAttributes(
		semconv.HTTPRequestMethodKey.String(known(r.Method)), attribute.String("request", middleware.GetReqID(ctx)))}
	if side == Internal {
		ctx = theirs
	} else if caller := trace.LinkFromContext(theirs); caller.SpanContext.IsValid() {
		options = append(options, trace.WithLinks(caller))
	}
	return otel.Tracer("projectq/backend/internal/httpapi").Start(ctx, known(r.Method), options...)
}

func probe(path string) bool { return path == "/healthz" || path == "/readyz" || path == "/metrics" }

var methods = []string{http.MethodGet, http.MethodHead, http.MethodPost, http.MethodPut, http.MethodPatch, http.MethodDelete, http.MethodOptions}

// known keeps labels and span names few: a caller can invent methods. It returns our own word, not the caller's, which
// would keep the whole request in memory.
func known(method string) string {
	if i := slices.Index(methods, method); i >= 0 {
		return methods[i]
	}
	return "other"
}

func level(path string, status int) slog.Level {
	switch {
	case probe(path): // package health logs what changes
		return slog.LevelDebug
	case status >= 500:
		return slog.LevelError
	}
	return slog.LevelInfo
}

func refuse(w http.ResponseWriter, status int, e Error) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(ErrorAnswer{Error: e})
}
