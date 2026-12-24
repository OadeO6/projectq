package httpapi

import (
	"bytes"
	"encoding/json"
	"errors"
	"io"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"

	"projectq/backend/internal/logging"
)

func TestRouter(t *testing.T) {
	var log bytes.Buffer
	r := NewRouter(logging.New(&log, "test"))
	r.Get("/v1/jobs/{id}", func(w http.ResponseWriter, _ *http.Request) { w.WriteHeader(http.StatusNoContent) })
	r.Get("/broken", func(http.ResponseWriter, *http.Request) { panic("a bug") })
	r.Get("/late", func(w http.ResponseWriter, _ *http.Request) { w.WriteHeader(http.StatusAccepted); panic("a late bug") })
	r.Get("/healthz", func(http.ResponseWriter, *http.Request) {})
	r.Post("/body", func(w http.ResponseWriter, r *http.Request) {
		var tooBig *http.MaxBytesError
		if _, err := io.Copy(io.Discard, r.Body); errors.As(err, &tooBig) {
			w.WriteHeader(http.StatusRequestEntityTooLarge)
		}
	})

	for _, c := range []struct {
		name, method, address string
		body                  int
		status                int
		code                  string // of the error answered
		lines                 []string
	}{
		{"a route", "GET", "/v1/jobs/7?key=a-secret", 0, 204, "", []string{"INFO"}},
		{"no such address", "GET", "/nowhere", 0, 404, "not_found", []string{"INFO"}},
		{"another method", "DELETE", "/v1/jobs/7", 0, 405, "method_not_allowed", []string{"INFO"}},
		{"a panic", "GET", "/broken", 0, 500, "internal", []string{"ERROR", "ERROR"}},
		{"a panic after the answer began", "GET", "/late", 0, 202, "", []string{"ERROR", "INFO"}},
		{"a probe", "GET", "/healthz", 0, 200, "", nil},
		{"a body within the limit", "POST", "/body", maxBody, 200, "", []string{"INFO"}},
		{"a body over the limit", "POST", "/body", maxBody + 1, 413, "", []string{"INFO"}},
	} {
		t.Run(c.name, func(t *testing.T) {
			log.Reset()
			req := httptest.NewRequest(c.method, c.address, strings.NewReader(strings.Repeat("x", c.body)))
			req.Header.Set("X-Forwarded-For", "6.6.6.6")
			res := httptest.NewRecorder()
			r.ServeHTTP(res, req)
			if res.Code != c.status {
				t.Errorf("answered %d, want %d", res.Code, c.status)
			}
			if c.code != "" {
				var a ErrorAnswer
				if err := json.Unmarshal(res.Body.Bytes(), &a); err != nil || a.Error.Code != c.code || a.Error.Message == "" {
					t.Errorf("answered %q (%v), want the code %s", res.Body, err, c.code)
				}
			}
			if s := log.String(); strings.Contains(s, "secret") || strings.Contains(s, "6.6.6.6") {
				t.Errorf("the log holds the query, or believes a client's header:\n%s", s)
			}
			var levels []string
			for dec := json.NewDecoder(&log); ; {
				var line struct{ Level, Request, From string }
				if err := dec.Decode(&line); err == io.EOF {
					break
				} else if err != nil {
					t.Fatal(err)
				}
				levels = append(levels, line.Level)
				if line.Request == "" || line.From != "192.0.2.1" {
					t.Errorf("line without its request id or address: %+v", line)
				}
			}
			if strings.Join(levels, " ") != strings.Join(c.lines, " ") {
				t.Errorf("logged %v, want %v", levels, c.lines)
			}
		})
	}
}
