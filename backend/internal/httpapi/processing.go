package httpapi

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"log/slog"
	"net/http"
	"time"

	"github.com/go-chi/chi/v5"
	"github.com/google/uuid"

	"projectq/backend/internal/keys"
	"projectq/backend/internal/logging"
	"projectq/backend/internal/processing"
)

// The calls of the processing module: docs/api.md, packages/contracts/openapi/api.json. They translate, and nothing more.

type api struct {
	service  *processing.Service
	log      *slog.Logger
	stopping <-chan struct{}
}

// MountProcessing adds the calls to the public side. A live stream ends when stopping does: the program would otherwise
// wait for it, and whoever follows connects again, to another copy or the next build.
//
// Each call has a line of its own here, and the docs page shows it from then on (docs/api.md, "Reading and trying it").
func MountProcessing(r chi.Router, service *processing.Service, callers keys.List, log *slog.Logger, stopping context.Context) error { //nolint:revive // it is no request's
	check, err := checked()
	if err != nil {
		return err
	}
	a := api{service, log, stopping.Done()}
	calls := ServerInterfaceWrapper{
		Handler: NewStrictHandlerWithOptions(a, nil, StrictHTTPServerOptions{RequestErrorHandlerFunc: badRequest, ResponseErrorHandlerFunc: a.refuse}),
		// The contract's own check comes first; this is what it would let through. Without it, a request without a required
		// header panics.
		ErrorHandlerFunc: badRequest,
	}
	r.Group(func(r chi.Router) {
		r.Use(a.known(callers), check)
		r.Post("/v1/jobs", calls.CreateJob)
		r.Get("/v1/jobs/{id}", calls.GetJob)
		r.Get("/v1/jobs/{id}/events", calls.FollowJob)
		r.Post("/v1/jobs/{id}/uploaded", calls.ConfirmUpload)
		r.Post("/v1/jobs/{id}/cancel", calls.CancelJob)
		r.Get("/v1/recognitions/{id}/captions", calls.GetCaptions)
		r.Get("/v1/sources", calls.ListSources)
		r.Get("/v1/capacity", calls.GetCapacity)
		r.Get("/v1/events", calls.ListEvents)
	})
	return nil
}

// caller is who asks, and whether they want the answer's body.
type caller struct {
	product string
	head    bool
}

type callerKey struct{}

func from(ctx context.Context) caller {
	c, _ := ctx.Value(callerKey{}).(caller)
	return c
}

// known lets in whoever shows a key of ours.
func (a api) known(callers keys.List) func(http.Handler) http.Handler {
	return func(next http.Handler) http.Handler {
		return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			w.Header().Set("Cache-Control", "no-store") // a job has addresses in it
			product, err := callers.Who(r)
			if errors.Is(err, keys.ErrUnknown) {
				w.Header().Set("WWW-Authenticate", "Bearer")
				refuse(w, http.StatusUnauthorized, Error{Code: "unauthorized", Message: "the API key is missing or not known"})
				return
			}
			if err != nil {
				a.refuse(w, r, err)
				return
			}
			ctx := context.WithValue(r.Context(), callerKey{}, caller{product, r.Method == http.MethodHead})
			if id := chi.URLParam(r, "id"); id != "" && chi.RouteContext(ctx).RoutePattern() != "/v1/recognitions/{id}/captions" {
				if job, err := uuid.Parse(id); err == nil {
					ctx = logging.With(ctx, logging.About{Job: job.String()})
				}
			}
			next.ServeHTTP(w, r.WithContext(ctx))
		})
	}
}

// why a call is refused, for callers. Everything else is our fault.
var why = []struct {
	err    error
	status int
	said   Error
}{
	{processing.ErrUnknown, http.StatusNotFound, Error{Code: "not_found", Message: "there is nothing with this id"}},
	{processing.ErrConflict, http.StatusConflict, Error{Code: "idempotency_conflict", Message: "this Idempotency-Key made another job: use a new one for a new request"}},
	{processing.ErrSource, http.StatusBadRequest, Error{Code: "source_not_enabled", Message: "this Source is not enabled: see GET /v1/sources"}},
	{processing.ErrMode, http.StatusBadRequest, Error{Code: "mode_unavailable", Message: "nothing serves this mode now: see GET /v1/capacity, or allow_other_mode"}},
	{processing.ErrTooBig, http.StatusRequestEntityTooLarge, Error{Code: "too_big", Message: "the file is larger than what is accepted: see GET /v1/capacity"}},
	{processing.ErrText, http.StatusBadRequest, Error{Code: "bad_request", Message: "a text has a character that cannot be stored: a NUL, or bytes that are not UTF-8"}},
	{processing.ErrPlace, http.StatusBadRequest, Error{Code: "bad_request", Message: "after: not the next of a page of ours"}},
	{processing.ErrMissing, http.StatusConflict, Error{Code: "upload_missing", Message: "the file is not in storage yet: put it at the job's upload address first", Retryable: true}},
	{processing.ErrOther, http.StatusConflict, Error{Code: "upload_mismatch", Message: "the file in storage has another size or type than the job says"}},
	{processing.ErrRender, http.StatusInternalServerError, Error{Code: "processing_failed", Message: "the caption file could not be made: ask again in a minute", Retryable: true}},
}

func (a api) refuse(w http.ResponseWriter, r *http.Request, err error) {
	for _, x := range why {
		if errors.Is(err, x.err) {
			refuse(w, x.status, x.said)
			return
		}
	}
	if r.Context().Err() != nil { // the caller has left, and whatever broke broke for that
		return
	}
	a.log.ErrorContext(r.Context(), "a call failed", "error", err)
	refuse(w, http.StatusInternalServerError, Error{Code: "internal", Message: "something went wrong on our side", Retryable: true})
}

var priorities = map[Priority]processing.Priority{Background: processing.Background, Normal: processing.Normal, Waiting: processing.Waiting}

// What we take where a caller says nothing. The contract says it too, and the library that checks a request does not fill
// it in (checked.go).
const (
	defaultLimit          = 100
	defaultPriority       = Normal
	defaultAllowOtherMode = false
	defaultForce          = false
)

func (a api) CreateJob(ctx context.Context, q CreateJobRequestObject) (CreateJobResponseObject, error) {
	b := q.Body
	r := processing.Request{Product: from(ctx).product, IdempotencyKey: q.Params.IdempotencyKey, Reference: or(b.Reference, ""), OnBehalfOf: or(b.User, ""),
		Mode: string(b.Mode), AllowOtherMode: or(b.AllowOtherMode, defaultAllowOtherMode), Priority: priorities[or(b.Priority, defaultPriority)], Force: or(b.Force, defaultForce),
		Sources: or(b.Outputs.Captions.Sources, nil)}
	switch {
	case b.File != nil:
		r.File = &processing.File{Bytes: b.File.Bytes, Type: b.File.Type, Name: or(b.File.Name, "")}
	case b.Audio != nil:
		id, err := uuid.Parse(*b.Audio)
		if err != nil {
			return nil, err
		}
		r.Audio = &id
	default: // the contract cannot say it (decision 0016, "What M0 found")
		return CreateJobdefaultJSONResponse{ErrorAnswer{Error{Code: "bad_request", Message: "neither file nor audio is given"}}, http.StatusBadRequest}, nil
	}
	job, made, err := a.service.Create(ctx, r)
	if err != nil {
		return nil, err
	}
	if !made {
		return CreateJob200JSONResponse(shown(job)), nil
	}
	a.log.InfoContext(logging.With(ctx, logging.About{Job: job.ID.String()}), "job created", "product", r.Product, "mode", r.Mode)
	return CreateJob201JSONResponse(shown(job)), nil
}

func (a api) GetJob(ctx context.Context, q GetJobRequestObject) (GetJobResponseObject, error) {
	job, err := one(ctx, q.Id, a.service.Job)
	return GetJob200JSONResponse(job), err
}

func (a api) ConfirmUpload(ctx context.Context, q ConfirmUploadRequestObject) (ConfirmUploadResponseObject, error) {
	job, err := one(ctx, q.Id, a.service.Uploaded)
	return ConfirmUpload200JSONResponse(job), err
}

func (a api) CancelJob(ctx context.Context, q CancelJobRequestObject) (CancelJobResponseObject, error) {
	job, err := one(ctx, q.Id, a.service.Cancel)
	return CancelJob200JSONResponse(job), err
}

func one(ctx context.Context, id string, do func(context.Context, string, uuid.UUID) (processing.Job, error)) (Job, error) {
	job, err := uuid.Parse(id)
	if err != nil {
		return Job{}, err
	}
	found, err := do(ctx, from(ctx).product, job)
	if err != nil {
		return Job{}, err
	}
	return shown(found), nil
}

func (a api) ListSources(context.Context, ListSourcesRequestObject) (ListSourcesResponseObject, error) {
	main, all := a.service.Sources()
	list := ListSources200JSONResponse{Main: main, Sources: make([]Source, len(all))}
	for i, s := range all {
		list.Sources[i] = Source{Id: s.ID, Language: s.Language, Direction: SourceDirection(s.Direction), Translator: s.Translator, Credit: s.Credit}
	}
	return list, nil
}

func (a api) GetCapacity(context.Context, GetCapacityRequestObject) (GetCapacityResponseObject, error) {
	c := a.service.Capacity()
	mode := func(serves bool) ModeCapacity {
		return ModeCapacity{Available: serves, Longest: c.Longest.Milliseconds(), Largest: c.Largest}
	}
	return GetCapacity200JSONResponse{Cpu: mode(true), Gpu: mode(c.GPU)}, nil
}

// again is how many seconds a caller waits before it asks for captions that are being made. It takes about one.
const again = 1

func (a api) GetCaptions(ctx context.Context, q GetCaptionsRequestObject) (GetCaptionsResponseObject, error) {
	id, err := uuid.Parse(q.Id)
	if err != nil {
		return nil, err
	}
	at, err := a.service.Captions(ctx, id, or(q.Params.Source, ""))
	switch {
	case err != nil:
		return nil, err
	case at == "":
		return GetCaptions202Response{GetCaptions202ResponseHeaders{RetryAfter: again}}, nil
	}
	return GetCaptions302Response{GetCaptions302ResponseHeaders{Location: at}}, nil
}

func (a api) ListEvents(ctx context.Context, q ListEventsRequestObject) (ListEventsResponseObject, error) {
	ends, next, err := a.service.Ends(ctx, from(ctx).product, or(q.Params.After, ""), or(q.Params.Limit, defaultLimit))
	if err != nil {
		return nil, err
	}
	out := ListEvents200JSONResponse{Next: next, Events: make([]Event, len(ends))}
	for i, e := range ends {
		out.Events[i] = Event{Id: e.ID.String(), Type: EventType("job." + e.State), At: moment(e.At), Job: e.Job.String(), Reference: some(e.Reference)}
	}
	return out, nil
}

func (a api) FollowJob(ctx context.Context, q FollowJobRequestObject) (FollowJobResponseObject, error) {
	id, err := uuid.Parse(q.Id)
	if err != nil {
		return nil, err
	}
	job, err := a.service.Job(ctx, from(ctx).product, id)
	return stream{a, ctx, job}, err
}

// stream sends a job at every change until it has ended.
type stream struct {
	a   api
	ctx context.Context //nolint:containedctx // the generated interface has no place for it
	job processing.Job
}

// silence is the longest without a sign of life: what stands in between would take the connection for dead, and we notice
// here that nobody listens any more.
var silence = 15 * time.Second

// unanswered is for how long the database may fail to say how a job is, or say nothing, before a stream ends. One question
// that fails is ordinary on a busy machine, and every client would connect again at once, which asks more of it.
var unanswered = 30 * time.Second

func (s stream) VisitFollowJobResponse(w http.ResponseWriter) error {
	w.Header().Set("Content-Type", "text/event-stream")
	w.WriteHeader(http.StatusOK)
	if from(s.ctx).head {
		return nil
	}
	c := http.NewResponseController(w)
	ctx, stop := context.WithCancel(s.ctx)
	defer stop()
	go func() {
		select {
		case <-s.a.stopping:
			stop()
		case <-ctx.Done():
		}
	}()
	for {
		b, err := json.Marshal(shown(s.job))
		if err != nil {
			return s.broken(ctx, err)
		}
		if _, err := fmt.Fprintf(w, "event: job\ndata: %s\n\n", b); err != nil || c.Flush() != nil || s.job.Ended != nil {
			return nil //nolint:nilerr // nobody listens any more, or there is nothing more to say
		}
		for failing := (time.Time{}); ; {
			next, err := s.next(ctx)
			if ctx.Err() != nil {
				return nil
			}
			if next != nil {
				s.job = *next
				break
			}
			switch {
			case err == nil:
				failing = time.Time{}
			case failing.IsZero():
				failing = time.Now()
			case time.Since(failing) > unanswered:
				return s.broken(ctx, err)
			}
			if _, err := fmt.Fprint(w, ": waiting\n\n"); err != nil || c.Flush() != nil {
				return nil //nolint:nilerr // nobody listens any more
			}
			if err != nil { // not again and again at once
				select {
				case <-time.After(min(silence, time.Second)):
				case <-ctx.Done():
				}
			}
		}
	}
}

// next is the job once it has changed. nil: it has not, for as long as a stream may be silent.
func (s stream) next(ctx context.Context) (*processing.Job, error) {
	waiting, enough := context.WithTimeout(ctx, silence)
	defer enough()
	changed, err := s.a.service.Changed(waiting, s.job)
	if err != nil || !changed {
		return nil, err
	}
	job, err := s.a.service.Job(ctx, from(ctx).product, s.job.ID)
	if err != nil {
		return nil, err
	}
	return &job, nil
}

// broken ends the stream: whoever follows connects again, and has missed nothing.
func (s stream) broken(ctx context.Context, err error) error {
	if ctx.Err() == nil { // otherwise nobody listens any more, or the program stops: whatever broke broke for that
		s.a.log.ErrorContext(ctx, "a stream broke off", "error", err)
	}
	return nil
}
