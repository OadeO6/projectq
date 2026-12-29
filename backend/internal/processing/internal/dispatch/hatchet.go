// Package dispatch is the only code that talks to Hatchet (record 0003). The sender starts a run for each Dispatch, and
// the reconciler looks after those that were started (docs/data-model.md, "Sending, and what gets lost on the way"). Read
// docs/research/orchestrator.md first: Hatchet's defaults lose jobs.
package dispatch

import (
	"context"
	"crypto/tls"
	"encoding/base64"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"strings"
	"sync"
	"sync/atomic"
	"time"

	"github.com/google/uuid"
	v0 "github.com/hatchet-dev/hatchet/pkg/client" //nolint:staticcheck // deprecated, but a refused key comes as an error of this package only
	"github.com/hatchet-dev/hatchet/pkg/client/rest"
	"github.com/hatchet-dev/hatchet/pkg/enums"
	hatchet "github.com/hatchet-dev/hatchet/sdks/go"
	"github.com/hatchet-dev/hatchet/sdks/go/features"
	"github.com/rs/zerolog"
	"google.golang.org/grpc"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/connectivity"
	"google.golang.org/grpc/credentials"
	"google.golang.org/grpc/credentials/insecure"
	"google.golang.org/grpc/status"

	"projectq/backend/internal/config"
	"projectq/backend/internal/logging"
)

var ourForm sync.Once // zerolog, which the SDK logs with, keeps its form in globals

// Client is our side of Hatchet.
//
// After an outage it replaces the SDK's client, once. The SDK's connection waits longer and longer before it looks again,
// up to 2 minutes, and nothing can hurry it. Nor can the SDK close a client: each one left behind connects again and
// stays. So a new one is made only when a connection of our own has first failed and then succeeded.
type Client struct {
	make  func() (*sdk, error)
	reach func(context.Context) error // opens a connection to Hatchet's engine, and closes it
	now   atomic.Pointer[sdk]

	checking sync.Mutex
	lost     bool // reach has failed since now was made
	replaced int  // how often
}

// sdk is the SDK's client. It makes its parts at their first use, without a lock: they are taken once and shared from
// then on.
type sdk struct {
	client *hatchet.Client
	runs   *features.RunsClient
}

// Connect prepares a client. It does not connect yet: the backend also starts while Hatchet is away.
// The SDK's own warnings go to w in the form of our logging.
func Connect(s config.Hatchet, w io.Writer) (*Client, error) { return connect(s, w) }

// connect takes more options of the SDK, for the tests: another address, a namespace.
func connect(s config.Hatchet, w io.Writer, more ...hatchet.ClientOpt) (*Client, error) {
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
	secure := credentials.NewTLS(&tls.Config{MinVersion: tls.VersionTLS12})
	if !s.TLS {
		opts = append(opts, hatchet.WithTLSConfig(nil))
		secure = insecure.NewCredentials()
	}
	opts = append(opts, more...)
	c := &Client{make: func() (*sdk, error) { return newSDK(opts) }}
	first, err := c.make()
	if err != nil {
		return nil, fmt.Errorf("hatchet: the token in %s: %w", string(s.Token), err)
	}
	c.now.Store(first)
	address, err := engineAddress(token)
	if err != nil {
		return nil, fmt.Errorf("hatchet: the token in %s: %w", string(s.Token), err)
	}
	c.reach = func(ctx context.Context) error { return reach(ctx, address, secure) }
	return c, nil
}

// newSDK makes an error of the SDK's panic on a token it cannot read. One that has expired is taken: Hatchet refuses it,
// and /readyz says so.
func newSDK(opts []hatchet.ClientOpt) (made *sdk, err error) {
	defer func() {
		if v := recover(); v != nil {
			made, err = nil, fmt.Errorf("%v", v)
		}
	}()
	c, err := hatchet.NewClient(opts...)
	if err != nil {
		return nil, err
	}
	return &sdk{client: c, runs: c.Runs()}, nil
}

// engineAddress is where Hatchet's engine is: written in the token when it was made.
func engineAddress(token string) (string, error) {
	var claims struct {
		Address string `json:"grpc_broadcast_address"`
	}
	parts := strings.Split(token, ".")
	if len(parts) != 3 {
		return "", errors.New("not a token")
	}
	b, err := base64.RawURLEncoding.DecodeString(parts[1])
	if err != nil {
		return "", errors.New("not a token")
	}
	if err := json.Unmarshal(b, &claims); err != nil || claims.Address == "" {
		return "", errors.New("it names no address of Hatchet's engine")
	}
	return claims.Address, nil
}

// reach opens a gRPC connection and closes it. An open port alone says little: in front of a container that is still
// starting, Docker's proxy takes connections already.
func reach(ctx context.Context, address string, secure credentials.TransportCredentials) error {
	conn, err := grpc.NewClient(address, grpc.WithTransportCredentials(secure))
	if err != nil {
		return err
	}
	defer func() { _ = conn.Close() }()
	conn.Connect()
	for state := conn.GetState(); state != connectivity.Ready; state = conn.GetState() {
		if state == connectivity.TransientFailure || !conn.WaitForStateChange(ctx, state) {
			return fmt.Errorf("hatchet's engine cannot be reached at %s", address)
		}
	}
	return nil
}

// Start starts the run of a Dispatch and returns its id. The SDK writes the trace of ctx into the run's metadata, where
// the worker finds it.
//
// One Dispatch is one run: every task is declared with the Dispatch's id as its idempotency key. Hatchet refuses a second
// start and names the run there is, and that is as good an answer. So sending again is always safe.
//
// An error does not mean that no run was started, nor that none will be. The SDK does not listen to ctx: when ctx ends we
// return, and it goes on trying behind our back, for up to minutes while Hatchet is away. The key makes that harmless,
// but whoever calls must not pile up calls.
func (c *Client) Start(ctx context.Context, task string, input any, priority int16) (run string, err error) {
	type answer struct {
		run string
		err error
	}
	client := c.now.Load().client
	done := make(chan answer, 1)
	go func() {
		ref, err := client.RunNoWait(ctx, task, input, hatchet.WithRunPriority(features.RunPriority(priority)))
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
	var there *v0.IdempotencyViolationErr // the documented helper, IsIdempotencyCollisionError, does not know this one
	if errors.As(err, &there) {
		return there.ExistingRunExternalId, nil
	}
	if err != nil {
		return "", fmt.Errorf("starting %s: %w", task, err)
	}
	return run, nil
}

// state is what Hatchet says of a run.
type state int

const (
	underWay state = iota // waiting for a node, or running
	failed                // for good: as often as the task allows
	over                  // it ended, or was cancelled, and Hatchet does nothing more
	unknown               // Hatchet does not know it
)

// alive says which of these Dispatches Hatchet still has under way, in one call. since: when the oldest was sent. The
// answer comes from a copy of Hatchet's that lags: only what it says is alive is to be believed, and state asks for the
// others.
func (c *Client) alive(ctx context.Context, dispatches []uuid.UUID, since time.Time) (map[uuid.UUID]bool, error) {
	keys := make([]string, len(dispatches))
	for i, d := range dispatches {
		keys[i] = d.String()
	}
	limit, payloads := int64(len(keys)), false
	list, err := c.now.Load().runs.List(ctx, rest.V1WorkflowRunListParams{IdempotencyKeys: &keys, Limit: &limit, OnlyTasks: true,
		IncludePayloads: &payloads, Since: since.Add(-time.Hour), // their clock is not ours
		Statuses: &[]enums.V1TaskStatus{enums.V1TaskStatusQUEUED, enums.V1TaskStatusRUNNING}})
	if err != nil {
		return nil, err
	}
	out := make(map[uuid.UUID]bool, len(list.Rows))
	for _, r := range list.Rows {
		if r.IdempotencyKey == nil {
			continue
		}
		if id, err := uuid.Parse(*r.IdempotencyKey); err == nil {
			out[id] = true
		}
	}
	return out, nil
}

// state asks Hatchet's engine about one run.
func (c *Client) state(ctx context.Context, run string) (state, error) {
	id, err := uuid.Parse(run)
	if err != nil {
		return unknown, err
	}
	d, err := c.now.Load().runs.GetDetails(ctx, id)
	switch {
	case status.Code(err) == codes.NotFound:
		return unknown, nil
	case err != nil:
		return unknown, err
	case !d.Done:
		return underWay, nil
	case d.Status == enums.V1TaskStatusFAILED:
		return failed, nil
	}
	return over, nil
}

// cancel stops runs. One that has ended, or that Hatchet does not know, is no error.
func (c *Client) cancel(ctx context.Context, runs []uuid.UUID) error {
	_, err := c.now.Load().runs.Cancel(ctx, rest.V1CancelTaskRequest{ExternalIds: &runs})
	return err
}

// CheckEngine asks Hatchet's engine (gRPC), through which runs are started, whether it takes our token. It is also where
// the client finds its way back after an outage.
func (c *Client) CheckEngine(ctx context.Context) error {
	c.checking.Lock()
	defer c.checking.Unlock()
	if !c.lost {
		first, cancel := part(ctx)
		defer cancel()
		err := c.now.Load().check(first)
		if away(err) && ctx.Err() == nil { // no time left, perhaps from waiting for the lock: that says nothing about Hatchet
			c.lost = c.reach(ctx) != nil // where a connection of our own gets through, the SDK's will by itself
		}
		return err
	}
	if err := c.reach(ctx); err != nil {
		return err
	}
	fresh, err := c.make()
	if err != nil {
		return err
	}
	c.now.Store(fresh)
	c.lost = false
	c.replaced++
	return fresh.check(ctx)
}

// away: nobody answered. Any other error is an answer.
func away(err error) bool {
	code := status.Code(err)
	return code == codes.Unavailable || code == codes.DeadlineExceeded || errors.Is(err, context.DeadlineExceeded)
}

// part leaves some of the time for a second question.
func part(ctx context.Context) (context.Context, context.CancelFunc) {
	end, ok := ctx.Deadline()
	if !ok {
		return context.WithTimeout(ctx, 2*time.Second)
	}
	return context.WithTimeout(ctx, time.Until(end)*3/4)
}

func (s *sdk) check(ctx context.Context) error {
	_, err := s.runs.GetDetails(ctx, uuid.New()) // a run that does not exist: "not found" is the good answer
	if status.Code(err) == codes.NotFound {
		return nil
	}
	return err
}

// CheckAPI asks Hatchet's API (REST), through which runs are looked up and cancelled. It is another program than the
// engine, and can be away alone.
func (c *Client) CheckAPI(ctx context.Context) error {
	one := int64(1)
	_, err := c.now.Load().runs.List(ctx, rest.V1WorkflowRunListParams{Limit: &one, Since: time.Now().Add(-time.Minute)})
	return err
}
