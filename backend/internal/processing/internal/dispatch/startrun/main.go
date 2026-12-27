// Startrun starts one run the way the backend does, for tests/test_traces.py: a request begins, what it wants done is
// written down with its trace, and later a sender that knows nothing of the request starts the run. It takes the
// backend's settings, and prints the trace and the run.
//
//	startrun TASK INPUT
package main

import (
	"context"
	"encoding/json"
	"fmt"
	"os"
	"time"

	"go.opentelemetry.io/otel"

	"projectq/backend/internal/config"
	"projectq/backend/internal/logging"
	"projectq/backend/internal/processing/internal/dispatch"
	"projectq/backend/internal/tracing"
)

func main() {
	if err := run(os.Args[1], os.Args[2]); err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
}

func run(task, input string) error {
	ctx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
	defer cancel()
	s, err := config.Load(os.Environ())
	if err != nil {
		return err
	}
	log := logging.New(os.Stderr, "startrun")
	stop, err := tracing.Setup(ctx, "projectq-startrun", s.Build, s.Traces.Endpoint, log)
	if err != nil {
		return err
	}
	hatchet, err := dispatch.Connect(s.Hatchet, os.Stderr)
	if err != nil {
		return err
	}
	request, span := otel.Tracer("startrun").Start(ctx, "a request")
	written := tracing.Carry(request)
	span.End()

	id, err := hatchet.Start(tracing.Continue(ctx, written), task, json.RawMessage(input), 2)
	if err != nil {
		return err
	}
	fmt.Println(span.SpanContext().TraceID(), id)
	return stop(ctx)
}
