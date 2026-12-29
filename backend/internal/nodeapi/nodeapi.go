// Package nodeapi is where our workers report: docs/system-design.md, "Tasks and reports". It is on the internal side only.
// It finds out which node is speaking and translates; what a message means is decided by the processing module.
package nodeapi

import (
	"context"
	"encoding/json"
	"errors"
	"io"
	"log/slog"
	"net/http"

	"github.com/go-chi/chi/v5"
	"github.com/google/uuid"

	"projectq/backend/internal/contract"
	"projectq/backend/internal/keys"
	"projectq/backend/internal/logging"
	"projectq/backend/internal/processing"
)

type api struct {
	service *processing.Service
	nodes   keys.List
	log     *slog.Logger
}

// Mount adds the workers' calls to the internal side.
func Mount(r chi.Router, service *processing.Service, nodes keys.List, log *slog.Logger) {
	a := api{service, nodes, log}
	r.Post("/node/v1/start", a.taken("unknown_dispatch", func(ctx context.Context, node string, _ uuid.UUID, body []byte) (any, error) {
		return service.Start(ctx, node, body)
	}))
	r.Post("/node/v1/attempts/{id}/progress", a.taken("unknown_attempt", func(ctx context.Context, node string, attempt uuid.UUID, body []byte) (any, error) {
		return service.Progress(ctx, node, attempt, body)
	}))
	r.Post("/node/v1/attempts/{id}/result", a.taken("unknown_attempt", func(ctx context.Context, node string, attempt uuid.UUID, body []byte) (any, error) {
		return service.Result(ctx, node, attempt, body)
	}))
	r.Post("/node/v1/attempts/{id}/failure", a.taken("unknown_attempt", func(ctx context.Context, node string, attempt uuid.UUID, body []byte) (any, error) {
		return service.Failure(ctx, node, attempt, body)
	}))
}

type call func(ctx context.Context, node string, attempt uuid.UUID, body []byte) (any, error)

// taken answers one call. unknown is the code for something we do not know.
func (a api) taken(unknown string, do call) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		ctx := r.Context()
		node, err := a.nodes.Who(r)
		var attempt uuid.UUID
		if id := chi.URLParam(r, "id"); id != "" && err == nil {
			if attempt, err = uuid.Parse(id); err != nil {
				err = processing.ErrUnknown
			}
			ctx = logging.With(ctx, logging.About{Attempt: attempt.String()})
		}
		var body []byte
		if err == nil {
			body, err = io.ReadAll(r.Body)
		}
		var said any
		if err == nil {
			said, err = do(ctx, node, attempt, body)
		}
		if err != nil {
			a.refuse(ctx, w, err, unknown)
			return
		}
		answer(w, http.StatusOK, said)
	}
}

// refuse says why a message is not taken. With a status from 500 on the worker keeps it and says it again: so everything
// that is not the message's own fault gets one, and no finished work is lost to a trouble of ours.
func (a api) refuse(ctx context.Context, w http.ResponseWriter, err error, unknown string) {
	var breaks *contract.Refused
	var large *http.MaxBytesError
	status, e := http.StatusServiceUnavailable, contract.Error{Code: "internal", Message: "something went wrong on our side", Retryable: true}
	switch {
	case errors.Is(err, keys.ErrUnknown):
		status, e = http.StatusUnauthorized, contract.Error{Code: "unauthorized", Message: err.Error()}
	case errors.Is(err, processing.ErrNode):
		status, e = http.StatusForbidden, contract.Error{Code: "forbidden", Message: err.Error()}
	case errors.Is(err, processing.ErrUnknown):
		status, e = http.StatusNotFound, contract.Error{Code: unknown, Message: "we do not know it, or it is another node's"}
	case errors.Is(err, processing.ErrEnded):
		status, e = http.StatusConflict, contract.Error{Code: "ended", Message: err.Error()}
	case errors.Is(err, processing.ErrOrdered):
		status, e = http.StatusUnprocessableEntity, contract.Error{Code: "not_ordered", Message: err.Error()}
	case errors.As(err, &breaks):
		status, e = http.StatusBadRequest, contract.Error{Code: "bad_request", Message: err.Error()}
	case errors.As(err, &large):
		status, e = http.StatusRequestEntityTooLarge, contract.Error{Code: "too_big", Message: err.Error()}
	}
	if status >= 500 {
		if r := ctx.Err(); r == nil { // otherwise the worker left, and says it again
			a.log.ErrorContext(ctx, "a worker's message failed", "error", err)
		}
	} else {
		a.log.WarnContext(ctx, "a worker's message is refused", "code", e.Code, "error", err)
	}
	answer(w, status, contract.Refusal{Error: e})
}

func answer(w http.ResponseWriter, status int, said any) {
	w.Header().Set("Content-Type", "application/json")
	w.Header().Set("Cache-Control", "no-store") // an order has addresses in it
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(said)
}
