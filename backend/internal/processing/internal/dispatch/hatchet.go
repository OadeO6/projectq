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
	"github.com/rs/zerolog"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/status"

	"projectq/backend/internal/config"
	"projectq/backend/internal/logging"
)

var ourForm sync.Once // zerolog, which the SDK logs with, keeps its form in globals

// Connect prepares a client. It does not connect yet: the backend also starts while Hatchet is away.
// The SDK's own warnings go to w in the form of our logging.
func Connect(s config.Hatchet, w io.Writer) (*hatchet.Client, error) {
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
	return c, nil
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

// Check asks both of Hatchet's servers something, with our token. They are two programs: runs are started through the
// engine (gRPC), and looked up and cancelled through the API (REST). With one of them gone we cannot do our work.
func Check(ctx context.Context, c *hatchet.Client) error {
	runs := c.Runs() // once: the SDK makes it at the first call, without a lock
	engine := make(chan error, 1)
	go func() {
		_, err := runs.GetDetails(ctx, uuid.New()) // a run that does not exist: "not found" is the good answer
		if status.Code(err) == codes.NotFound {
			err = nil
		}
		engine <- err
	}()
	one := int64(1)
	_, err := runs.List(ctx, rest.V1WorkflowRunListParams{Limit: &one, Since: time.Now().Add(-time.Minute)})
	if err != nil {
		err = fmt.Errorf("the API (REST): %w", err)
	}
	if e := <-engine; e != nil {
		err = errors.Join(fmt.Errorf("the engine (gRPC): %w", e), err)
	}
	return err
}
