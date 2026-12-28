package processing

import (
	"context"
	_ "embed"
	"encoding/json"
	"errors"
	"fmt"
	"slices"
	"strings"
	"time"
	"unicode/utf8"

	"github.com/google/uuid"

	"projectq/backend/internal/logging"
	"projectq/backend/internal/processing/internal/jobs"
	"projectq/backend/internal/processing/internal/uploads"
	"projectq/backend/internal/store"
)

// What callers ask of the module: docs/api.md. A product sees its own jobs only.

// The words of the module that others need.
type (
	Request  = jobs.Request
	File     = jobs.File
	Priority = jobs.Priority
	View     = jobs.View
	End      = jobs.End
)

// The three priorities of docs/api.md.
const (
	Background = jobs.Background
	Normal     = jobs.Normal
	Waiting    = jobs.Waiting
)

// Why a call is refused. Any other error is ours.
var (
	ErrUnknown  = jobs.ErrUnknown
	ErrConflict = jobs.ErrConflict
	ErrMode     = jobs.ErrMode
	ErrPlace    = jobs.ErrPlace
	ErrMissing  = uploads.ErrMissing
	ErrOther    = uploads.ErrOther
	ErrRender   = jobs.ErrRender
	ErrSource   = errors.New("this Source is not enabled")
	ErrTooBig   = errors.New("the file is larger than what is accepted")
	ErrText     = errors.New("a text has a character that cannot be stored")
)

// Job is a job as its caller sees it, with the addresses it needs now. They are secrets while they last: never log one.
type Job struct {
	View
	Upload *store.Address    // where its file goes, while it waits for it
	Files  map[string]string // the address of each caption file, by Source, once it is completed
}

// Source is a published translation, as a reader must see it named.
type Source struct {
	ID         string `json:"id"`
	Language   string `json:"language"`
	Direction  string `json:"direction"`
	Translator string `json:"translator"`
	Credit     string `json:"credit"`
}

// The Sources that are enabled. Before one is added: docs/licences.md, "Translations". The renderer writes the same names
// and credits into every caption file.
//
//go:embed sources.json
var sourcesFile []byte

var sources = func() (s struct {
	Main    string   `json:"main"`
	Sources []Source `json:"sources"`
}) {
	if err := json.Unmarshal(sourcesFile, &s); err != nil {
		panic(err) // it is part of the program, and a test reads it
	}
	return s
}()

func enabled(id string) bool {
	return slices.ContainsFunc(sources.Sources, func(s Source) bool { return s.ID == id })
}

// Sources are the enabled ones, and which is used when a request names none.
func (s *Service) Sources() (main string, all []Source) { return sources.Main, sources.Sources }

// Capacity is what is accepted, and which modes serve.
type Capacity struct {
	GPU     bool
	Longest time.Duration
	Largest int64
}

// Capacity says it as it is now.
func (s *Service) Capacity() Capacity {
	return Capacity{GPU: s.accepts.GPU, Longest: s.accepts.Longest, Largest: s.accepts.Largest}
}

// Create makes a job, or finds the one this idempotency key made before.
func (s *Service) Create(ctx context.Context, r Request) (job Job, made bool, err error) {
	if len(r.Sources) == 0 {
		r.Sources = []string{sources.Main}
	}
	if !storable(r) {
		return Job{}, false, ErrText
	}
	c, err := s.jobs.Find(ctx, r) // first: a request that is repeated gets its job, whatever is accepted by now
	if errors.Is(err, ErrUnknown) {
		if err = s.accepted(r); err == nil {
			c, err = s.jobs.Create(ctx, r)
		}
	}
	if err != nil {
		return Job{}, false, err
	}
	job, err = s.Job(logging.With(ctx, logging.About{Job: c.Job.String()}), r.Product, c.Job)
	return job, c.New, err
}

func (s *Service) accepted(r Request) error {
	for _, id := range r.Sources {
		if !enabled(id) {
			return fmt.Errorf("%w: %s", ErrSource, id)
		}
	}
	if r.File != nil && r.File.Bytes > s.accepts.Largest {
		return ErrTooBig
	}
	return nil
}

// storable: Postgres takes no NUL and nothing that is not UTF-8, and the contract cannot say so.
func storable(r Request) bool {
	texts := []string{r.IdempotencyKey, r.Reference, r.OnBehalfOf}
	if r.File != nil {
		texts = append(texts, r.File.Name)
	}
	return !slices.ContainsFunc(texts, func(s string) bool { return !utf8.ValidString(s) || strings.ContainsRune(s, 0) })
}

// captionLife is how long the address of a caption file works while no CDN stands in front of them.
const captionLife = 24 * time.Hour

// Job reads one.
func (s *Service) Job(ctx context.Context, product string, id uuid.UUID) (Job, error) {
	v, err := s.jobs.View(ctx, product, id)
	if err != nil {
		return Job{}, err
	}
	job := Job{View: v}
	if left := time.Until(v.Created.Add(uploads.AddressLife)); v.File != nil && left > time.Second {
		at, err := s.files.Writing(ctx, v.File.Key, store.About{Type: v.File.Type, Bytes: v.File.Bytes}, left)
		if err != nil {
			return Job{}, err
		}
		job.Upload = &at
	}
	if v.Captions.Files != nil {
		job.Files = make(map[string]string, len(v.Captions.Files))
		for source, key := range v.Captions.Files {
			if job.Files[source], err = s.files.Open(ctx, key, captionLife); err != nil {
				return Job{}, err
			}
		}
	}
	return job, nil
}

// look is how often a job that is followed is looked at. One small question each time: a hundred followers ask 200 a
// second. A signal from Postgres would cost every commit more (docs/data-model.md, "The commit wakes it").
const look = 500 * time.Millisecond

// Changed waits until a job is no longer as it was seen, or ctx ends: then it is false. An error: a question failed, or
// none was answered in all that time.
func (s *Service) Changed(ctx context.Context, seen Job) (bool, error) {
	again := time.NewTicker(look)
	defer again.Stop()
	for answered := false; ; {
		changed, err := s.jobs.Changed(ctx, seen.View)
		if changed || err != nil && ctx.Err() == nil {
			return changed, err
		}
		answered = answered || err == nil
		select {
		case <-again.C:
		case <-ctx.Done():
			if answered {
				err = nil
			}
			return false, err
		}
	}
}

// Uploaded says that the file of a job is in storage. We look for ourselves before anything starts.
func (s *Service) Uploaded(ctx context.Context, product string, id uuid.UUID) (Job, error) {
	v, err := s.jobs.View(ctx, product, id)
	if err != nil {
		return Job{}, err
	}
	if v.File != nil {
		if err := s.uploads.Arrived(ctx, id, *v.File); err != nil {
			return Job{}, err
		}
	}
	return s.Job(ctx, product, id)
}

// Cancel stops waiting for a job. Others that wait for the same sound are not touched.
func (s *Service) Cancel(ctx context.Context, product string, id uuid.UUID) (Job, error) {
	if _, err := s.jobs.View(ctx, product, id); err != nil { // is it theirs?
		return Job{}, err
	}
	if err := s.jobs.Cancel(ctx, id); err != nil {
		return Job{}, err
	}
	return s.Job(ctx, product, id)
}

// Captions is the address of a Recognition's caption file. "": it is being made. source may be "", for the main one.
func (s *Service) Captions(ctx context.Context, recognition uuid.UUID, source string) (string, error) {
	if source == "" {
		source = sources.Main
	}
	if !enabled(source) {
		return "", fmt.Errorf("%w: %s", ErrSource, source)
	}
	key, err := s.jobs.Captions(ctx, recognition, source)
	if err != nil || key == "" {
		return "", err
	}
	return s.files.Open(ctx, key, captionLife)
}

// Ends are the ends of a product's jobs after a place in the list, oldest first, and the place behind them.
func (s *Service) Ends(ctx context.Context, product, after string, most int) (ends []End, next string, err error) {
	return s.jobs.Ends(ctx, product, after, int32(most)) //nolint:gosec // the contract allows 500
}
