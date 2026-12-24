// Package httpapi is the public HTTP side of the backend. It translates requests into calls of the modules' services and
// holds no rules of its own (decision 0015). api.gen.go is generated from packages/contracts/openapi/api.json.
package httpapi

import (
	"context"
	"crypto/rand"
	"encoding/json"
	"errors"
	"fmt"
	"log/slog"
	"net/http"
	"runtime/debug"
	"time"

	"github.com/go-chi/chi/v5"
	"github.com/go-chi/chi/v5/middleware"

	"projectq/backend/internal/logging"
)

// maxBody is far above any request we take: files go straight to storage, never through the API.
const maxBody = 1 << 20

// NewRouter is an empty router with what every route needs: a request id, the caller's address, one log line per
// request, an answer when a handler panics, and a limit on the body. The workers' side starts from it as well.
//
// The caller's address is the connection's. When Caddy stands in front (M4), this becomes ClientIPFromXFF with Caddy's
// address: chi's older RealIP believes whatever a client writes into a header.
func NewRouter(log *slog.Logger) *chi.Mux {
	r := chi.NewRouter()
	r.Use(requestID, middleware.ClientIPFromRemoteAddr, record(log), middleware.RequestSize(maxBody), middleware.GetHead)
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

// record writes one line per request, and turns a panic into a line and an answer in the shape callers know.
//
// It stands in for two ready-made middlewares. go-chi/httplog always writes the whole address, and the address a caller
// hands to its client for following one job carries that job's key in the query (docs/api.md): here only the path is
// written. chi's Recoverer answers with an empty body.
func record(log *slog.Logger) func(http.Handler) http.Handler {
	return func(next http.Handler) http.Handler {
		return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			ctx, start := r.Context(), time.Now()
			ww := middleware.NewWrapResponseWriter(w, r.ProtoMajor)
			defer func() {
				about := []slog.Attr{slog.String("request", middleware.GetReqID(ctx)), slog.String("method", r.Method),
					slog.String("path", r.URL.Path), slog.String("from", middleware.GetClientIP(ctx))}
				v, begun := recover(), ww.Status() != 0
				if v != nil {
					if err, ok := v.(error); ok && errors.Is(err, http.ErrAbortHandler) { // a handler's way of dropping the connection
						panic(v)
					}
					log.LogAttrs(ctx, slog.LevelError, "panic", append(about,
						slog.String("error", fmt.Sprint(v)), slog.String("stack", string(debug.Stack())))...)
					if !begun {
						refuse(ww, http.StatusInternalServerError, Error{Code: "internal", Message: "something went wrong on our side", Retryable: true})
					}
				}
				status := ww.Status()
				if status == 0 {
					status = http.StatusOK // the handler wrote nothing
				}
				log.LogAttrs(ctx, level(r.URL.Path, status), "request", append(about,
					slog.String("route", chi.RouteContext(ctx).RoutePattern()), // groups lines that differ only in an id
					slog.Int("status", status), slog.Int("bytes", ww.BytesWritten()), slog.Int64("took", logging.Since(start)))...)
				if v != nil && begun {
					panic(http.ErrAbortHandler) // half an answer went out: drop the connection, so that it does not look whole
				}
			}()
			next.ServeHTTP(ww, r)
		})
	}
}

func level(path string, status int) slog.Level {
	switch {
	case path == "/healthz" || path == "/readyz": // probed every few seconds; package health logs what changes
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
