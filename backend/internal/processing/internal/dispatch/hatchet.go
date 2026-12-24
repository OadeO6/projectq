// Package dispatch is the only code that talks to Hatchet (record 0003). For now it connects and checks; the sender and
// the reconciler are M1. Read docs/research/orchestrator.md first: Hatchet's defaults lose jobs.
package dispatch

import (
	"context"
	"errors"
	"fmt"
	"io"
	"os"
	"strings"
	"sync"
	"time"

	"github.com/google/uuid"
	"github.com/hatchet-dev/hatchet/pkg/client/rest"
	hatchet "github.com/hatchet-dev/hatchet/sdks/go"
	"github.com/hatchet-dev/hatchet/sdks/go/features"
	"github.com/rs/zerolog"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/status"

	"projectq/backend/internal/config"
	"projectq/backend/internal/logging"
)

var ourForm sync.Once // zerolog, which the SDK logs with, keeps its form in globals

// Client is our side of Hatchet. The SDK makes the parts of its client at their first use, without a lock: they are taken
// once, here, and shared from then on.
type Client struct {
	client *hatchet.Client
	runs   *features.RunsClient
}

// Connect prepares a client. It does not connect yet: the backend also starts while Hatchet is away.
// The SDK's own warnings go to w in the form of our logging.
func Connect(s config.Hatchet, w io.Writer) (*Client, error) {
	ourForm.Do(func() {
		zerolog.TimestampFieldName, zerolog.MessageFieldName, zerolog.TimeFieldFormat = "time", "msg", logging.TimeFormat
		zerolog.TimestampFunc = func() time.Time { return time.Now().UTC() }
		zerolog.LevelFieldMarshalFunc = func(l zerolog.Level) string { return strings.ToUpper(l.String()) }
	})
	l := zerolog.New(w).Level(zerolog.WarnLevel).With().Timestamp().Str("part", "hatchet-sdk").Logger()

	if _, err := os.Stat("client.yaml"); err == nil {
		return nil, errors.New("hatchet: its SDK would read client.yaml in this folder and follow it past our settings: remove it")
	}
	token, err := s.Token.Read()
	if err != nil {
		return nil, fmt.Errorf("hatchet: %w", err)
	}
	opts := []hatchet.ClientOpt{hatchet.WithToken(token), hatchet.WithClientLogger(&l)}
	if !s.TLS {
		opts = append(opts, hatchet.WithTLSConfig(nil))
	}
	c, err := newClient(opts)
	if err != nil {
		return nil, fmt.Errorf("hatchet: the token in %s: %w", string(s.Token), err)
	}
	return &Client{client: c, runs: c.Runs()}, nil
}

// newClient makes an error of the SDK's panic on a token it cannot read. One that has expired is taken: Hatchet refuses it,
// and /readyz says so.
func newClient(opts []hatchet.ClientOpt) (c *hatchet.Client, err error) {
	defer func() {
		if v := recover(); v != nil {
			c, err = nil, fmt.Errorf("%v", v)
		}
	}()
	return hatchet.NewClient(opts...)
}

// Start starts a run and returns its id. The SDK writes the trace of ctx into the run's metadata, where the worker finds it.
//
// An error does not mean that no run was started, nor that none will be. The SDK does not listen to ctx: when ctx ends we
// return, and it goes on trying behind our back, for up to minutes while Hatchet is away. So whoever sends again must
// make sure that a run which came twice, or late, does nothing the second time, and must not pile up calls.
func (c *Client) Start(ctx context.Context, task string, input any) (run string, err error) {
	type answer struct {
		run string
		err error
	}
	done := make(chan answer, 1)
	go func() {
		ref, err := c.client.RunNoWait(ctx, task, input)
		if err != nil {
			done <- answer{err: err}
			return
		}
		done <- answer{run: ref.RunId}
	}()
	select {
	case a := <-done:
		run, err = a.run, a.err
	case <-ctx.Done():
		err = ctx.Err()
	}
	if err != nil {
		return "", fmt.Errorf("starting %s: %w", task, err)
	}
	return run, nil
}

// CheckEngine asks Hatchet's engine (gRPC), through which runs are started, whether it takes our token.
func (c *Client) CheckEngine(ctx context.Context) error {
	_, err := c.runs.GetDetails(ctx, uuid.New()) // a run that does not exist: "not found" is the good answer
	if status.Code(err) == codes.NotFound {
		return nil
	}
	return err
}

// CheckAPI asks Hatchet's API (REST), through which runs are looked up and cancelled. It is another program than the
// engine, and can be away alone.
func (c *Client) CheckAPI(ctx context.Context) error {
	one := int64(1)
	_, err := c.runs.List(ctx, rest.V1WorkflowRunListParams{Limit: &one, Since: time.Now().Add(-time.Minute)})
	return err
}
