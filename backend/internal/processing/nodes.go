package processing

import (
	"bytes"
	"compress/gzip"
	"context"
	"errors"
	"time"

	"github.com/google/uuid"

	"projectq/backend/internal/contract"
	"projectq/backend/internal/fault"
	"projectq/backend/internal/logging"
	"projectq/backend/internal/processing/internal/jobs"
	"projectq/backend/internal/store"
)

// What our workers say: docs/system-design.md, "Tasks and reports". Each message is held against the contract first. node
// is who the worker proved to be: it may speak for itself only.

// Why a message is not taken. Any other error is ours, and the worker says it again later. A *contract.Refused is a
// message that breaks the contract.
var (
	ErrOrdered = jobs.ErrMismatch
	ErrEnded   = jobs.ErrEnded
	ErrNode    = errors.New("this node may not speak for another one")
)

const (
	// fileLife is how long a worker's addresses work. Longer than nearly every prepare and render takes; when it was too
	// short, the worker asks for new ones by itself.
	fileLife = 30 * time.Minute
	// putLimit: the worker waits 30 s for our answer, and then says it again.
	putLimit = 20 * time.Second
	// forGood: a caption file never changes under its address.
	forGood = "public, max-age=31536000, immutable"
)

// Start is a worker beginning a Dispatch: it gets its order, or hears that nobody wants it.
func (s *Service) Start(ctx context.Context, node string, body []byte) (any, error) {
	m, err := contract.Read[contract.Start](body)
	if err != nil {
		return nil, err
	}
	if m.Node != node {
		return nil, ErrNode
	}
	o, err := s.jobs.Start(ctx, m)
	if err != nil {
		return nil, err
	}
	if o.Step == "none" {
		return contract.Unwanted{Step: o.Step}, nil
	}
	ctx = logging.With(ctx, logging.About{Attempt: o.Attempt.String()})
	s.log.InfoContext(ctx, "started", "step", o.Step, "node", node, "build", m.Build)

	attempt, sign := o.Attempt.String(), signer{ctx: ctx, files: s.files}
	switch o.Step {
	case "prepare":
		return contract.PrepareOrder{Step: o.Step, Attempt: attempt, Longest: s.accepts.Longest.Milliseconds(), Read: sign.read(o.Read, o.Tag),
			WriteSound: sign.write(o.Write, store.About{Type: "audio/flac"}), WriteTrack: sign.write(o.Track, store.About{})}, sign.err
	case "recognize":
		return contract.RecognizeOrder{Step: o.Step, Attempt: attempt, Mode: o.Mode, Duration: o.Duration, Read: sign.read(o.Read, "")}, sign.err
	}
	return contract.RenderOrder{Step: o.Step, Attempt: attempt, Recognition: o.Recognition.String(), Source: o.Source, Read: sign.read(o.Read, ""),
		Write: sign.write(o.Write, store.About{Type: "application/json", Cache: forGood})}, sign.err
}

// signer makes the addresses of an order and keeps the first error.
type signer struct {
	ctx   context.Context //nolint:containedctx // it lives for one order
	files *store.Store
	err   error
}

func (s *signer) read(key, tag string) contract.Address {
	return s.made(s.files.Reading(s.ctx, key, tag, fileLife))
}

func (s *signer) write(key string, a store.About) contract.Address {
	return s.made(s.files.Writing(s.ctx, key, a, fileLife))
}

func (s *signer) made(a store.Address, err error) contract.Address {
	if s.err == nil {
		s.err = err
	}
	return contract.Address{URL: a.URL, Expires: a.Expires.UTC().Format(logging.TimeFormat), Headers: a.Headers}
}

// Progress notes where an Attempt is. The answer says whether anybody still wants it.
func (s *Service) Progress(ctx context.Context, node string, attempt uuid.UUID, body []byte) (contract.Standing, error) {
	m, err := contract.Read[contract.Progress](body)
	if err != nil {
		return contract.Standing{}, err
	}
	if _, err := s.jobs.Whose(ctx, attempt, node); err != nil {
		return contract.Standing{}, err
	}
	wanted, err := s.jobs.Progress(ctx, attempt, m)
	return contract.Standing{Wanted: wanted}, err
}

// Result ends an Attempt with what it was for.
func (s *Service) Result(ctx context.Context, node string, attempt uuid.UUID, body []byte) (contract.Receipt, error) {
	about, err := s.jobs.Whose(ctx, attempt, node)
	if err != nil {
		return contract.Receipt{}, err
	}
	var outcome string
	switch about.Step {
	case "prepare":
		var m contract.PrepareResult
		if m, err = contract.Read[contract.PrepareResult](body); err == nil {
			outcome, err = s.jobs.Prepared(ctx, attempt, m)
		}
	case "recognize":
		outcome, err = s.recognized(ctx, attempt, about.Over, body)
	default:
		var m contract.RenderResult
		if m, err = contract.Read[contract.RenderResult](body); err == nil {
			outcome, err = s.jobs.Rendered(ctx, attempt, m)
		}
	}
	if err != nil {
		return contract.Receipt{}, err
	}
	s.log.InfoContext(ctx, "result", "step", about.Step, "node", node, "outcome", outcome)
	return contract.Receipt{Outcome: outcome}, nil
}

// recognized stores the file first and then its row, so that a row always has its file. A file whose result then turns out
// to be late stays behind: a few kB that nobody reads. over: this Attempt has its answer already, and gets it again.
func (s *Service) recognized(ctx context.Context, attempt uuid.UUID, over bool, body []byte) (string, error) {
	m, err := contract.Read[contract.RecognizeResult](body)
	if err != nil {
		return "", err
	}
	r, err := contract.Read[contract.Recognition](m.Recognition)
	if err != nil {
		return "", err
	}
	id, err := s.jobs.NewID(ctx)
	if err != nil {
		return "", err
	}
	if !over {
		packed, err := pack(m.Recognition)
		if err != nil {
			return "", err
		}
		limited, cancel := context.WithTimeout(ctx, putLimit)
		defer cancel()
		if err := s.files.Put(limited, jobs.RecognitionKey(id), store.About{Type: "application/gzip"}, packed); err != nil {
			return "", fault.New(ctx, "store_recognition", "storage_failed", true, err)
		}
	}
	return s.jobs.Recognized(ctx, attempt, id, m.At, r)
}

func pack(b []byte) ([]byte, error) {
	var out bytes.Buffer
	z := gzip.NewWriter(&out)
	_, err := z.Write(b)
	if err = errors.Join(err, z.Close()); err != nil { // the end of the file is written here: only then is it whole
		return nil, err
	}
	return out.Bytes(), nil
}

// Failure ends an Attempt without a result.
func (s *Service) Failure(ctx context.Context, node string, attempt uuid.UUID, body []byte) (contract.Receipt, error) {
	m, err := contract.Read[contract.Failure](body)
	if err != nil {
		return contract.Receipt{}, err
	}
	about, err := s.jobs.Whose(ctx, attempt, node)
	if err != nil {
		return contract.Receipt{}, err
	}
	outcome, err := s.jobs.Failed(ctx, attempt, m)
	if err != nil {
		return contract.Receipt{}, err
	}
	s.log.WarnContext(ctx, "failure", "step", about.Step, "node", node, "code", m.Code, "retryable", m.Retryable, "in", m.Stage, "detail", m.Detail)
	return contract.Receipt{Outcome: outcome}, nil
}
