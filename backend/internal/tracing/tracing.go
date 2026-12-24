// Package tracing sets up OpenTelemetry for the program, once (docs/operations.md, "Traces and metrics"). Spans are made
// with the standard API, otel.Tracer: nothing else of ours wraps it.
package tracing

import (
	"context"
	"fmt"
	"log/slog"
	"net/url"
	"sync"
	"time"

	"go.opentelemetry.io/otel"
	"go.opentelemetry.io/otel/attribute"
	"go.opentelemetry.io/otel/exporters/otlp/otlptrace/otlptracehttp"
	"go.opentelemetry.io/otel/propagation"
	"go.opentelemetry.io/otel/sdk/resource"
	"go.opentelemetry.io/otel/sdk/trace"
)

// Setup sends traces to endpoint, the whole address of an OTLP receiver (http://127.0.0.1:4318/v1/traces).
//
// Without one nothing is recorded and nothing leaves the program. The ids still exist and still travel, so that the log
// lines of one request can be found in every part. The returned function sends what is waiting, and ends tracing.
func Setup(ctx context.Context, name, build, endpoint string, log *slog.Logger) (stop func(context.Context) error, err error) {
	otel.SetTextMapPropagator(format)
	otel.SetErrorHandler(&errorLog{log: log})
	options := []trace.TracerProviderOption{trace.WithResource(resource.NewSchemaless(
		attribute.String("service.name", name), attribute.String("service.version", build)))}
	if endpoint == "" {
		options = append(options, trace.WithSampler(trace.NeverSample()))
	} else {
		if u, err := url.Parse(endpoint); err != nil || u.Host == "" || u.Scheme != "http" && u.Scheme != "https" {
			return nil, fmt.Errorf("tracing: %q is not the address of a receiver", endpoint)
		}
		to, err := otlptracehttp.New(ctx, otlptracehttp.WithEndpointURL(endpoint), otlptracehttp.WithTimeout(5*time.Second))
		if err != nil {
			return nil, fmt.Errorf("tracing: %w", err)
		}
		options = append(options, trace.WithBatcher(to, trace.WithBatchTimeout(time.Second)),
			trace.WithSampler(trace.ParentBased(trace.AlwaysSample())))
	}
	p := trace.NewTracerProvider(options...)
	otel.SetTracerProvider(p) // global on purpose: Hatchet's SDK makes its spans, and passes the trace on, through it
	return p.Shutdown, nil
}

// format is W3C's traceparent. Baggage, the standard's other half, is left out: whatever a caller put there would travel
// on into every part.
var format = propagation.TraceContext{}

// Carry writes down the trace of ctx, to be kept in a row or a message until the work goes on. "" when there is none.
func Carry(ctx context.Context) string {
	c := propagation.MapCarrier{}
	format.Inject(ctx, c)
	return c.Get("traceparent")
}

// Continue returns a ctx in the trace that Carry wrote down.
func Continue(ctx context.Context, carried string) context.Context {
	return format.Extract(ctx, propagation.MapCarrier{"traceparent": carried})
}

// errorLog writes what goes wrong while sending, at most once a minute: a receiver that is away must not fill the log.
type errorLog struct {
	log *slog.Logger

	mu   sync.Mutex
	next time.Time
}

func (e *errorLog) Handle(err error) {
	e.mu.Lock()
	defer e.mu.Unlock()
	if now := time.Now(); now.After(e.next) {
		e.next = now.Add(time.Minute)
		e.log.Warn("traces are not arriving", "error", err)
	}
}
