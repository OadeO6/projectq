package httpapi

import (
	"context"
	"crypto/sha256"
	"encoding/base64"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/jackc/pgx/v5/pgxpool"
	"github.com/prometheus/client_golang/prometheus"

	"projectq/backend/internal/config"
	"projectq/backend/internal/dbtest"
	"projectq/backend/internal/keys"
	"projectq/backend/internal/logging"
	"projectq/backend/internal/processing"
	"projectq/backend/internal/store"
	"projectq/backend/internal/store/storetest"
)

// The calls themselves are tested with the whole program: cmd/server/calls_test.go. Here is what needs a hand inside.

func service(t *testing.T) (*processing.Service, *pgxpool.Pool) {
	t.Helper()
	pool := dbtest.New(t)
	token := filepath.Join(t.TempDir(), "token")
	claims := base64.RawURLEncoding.EncodeToString([]byte(`{"sub":"707d0855-80ab-4e1f-a156-f1c4546cbf52","server_url":"http://127.0.0.1:1","grpc_broadcast_address":"127.0.0.1:1","exp":4102444800}`))
	if err := os.WriteFile(token, []byte("e30."+claims+".c2ln"), 0o600); err != nil {
		t.Fatal(err)
	}
	s, err := processing.New(pool, store.New(storetest.New(t).Settings), config.Processing{Longest: time.Hour, Largest: 100},
		config.Hatchet{Token: config.SecretFile(token)}, io.Discard, logging.Discard(), prometheus.NewRegistry())
	if err != nil {
		t.Fatal(err)
	}
	return s, pool
}

// While nothing happens a stream gives a sign of life, and it does not count as a slow request. A question to the database
// that fails does not end it either: every client would connect again at once.
func TestAStreamGivesSignsOfLife(t *testing.T) {
	was := silence
	silence = 50 * time.Millisecond
	defer func() { silence = was }()
	list := filepath.Join(t.TempDir(), "keys")
	if err := os.WriteFile(list, fmt.Appendf(nil, "app %x\n", sha256.Sum256([]byte("k"))), 0o600); err != nil {
		t.Fatal(err)
	}
	svc, pool := service(t)
	registry := prometheus.NewRegistry()
	r := NewRouter(Public, logging.Discard(), registry)
	if err := MountProcessing(r, svc, keys.List(list), logging.Discard(), context.Background()); err != nil {
		t.Fatal(err)
	}
	server := httptest.NewServer(r)
	defer server.Close()
	job, _, err := svc.Create(t.Context(), processing.Request{Product: "app", IdempotencyKey: "1", Mode: "cpu", Priority: processing.Normal, File: &processing.File{Bytes: 1, Type: "audio/mp4"}})
	if err != nil {
		t.Fatal(err)
	}
	ctx, leave := context.WithTimeout(t.Context(), 5*time.Minute)
	defer leave()
	q, err := http.NewRequestWithContext(ctx, "GET", server.URL+"/v1/jobs/"+job.ID.String()+"/events", nil)
	if err != nil {
		t.Fatal(err)
	}
	q.Header.Set("Authorization", "Bearer k")
	a, err := http.DefaultClient.Do(q)
	if err != nil {
		t.Fatal(err)
	}
	var said strings.Builder
	until := func(what string, times int) {
		t.Helper()
		for b := make([]byte, 4096); strings.Count(said.String(), what) < times; {
			n, err := a.Body.Read(b)
			said.Write(b[:n])
			if err != nil && strings.Count(said.String(), what) < times { // the last of it may come together with the end
				all := said.String()
				t.Fatalf("%v while waiting for %q; it ended with %q", err, what, all[max(0, len(all)-400):])
			}
		}
	}
	const sign = ": waiting\n\n"
	until(sign, 3)
	if !strings.HasPrefix(said.String(), "event: job\ndata: {") || strings.Count(said.String(), "event: job") != 1 {
		t.Errorf("%q", said.String())
	}
	run := func(sql string) {
		t.Helper()
		if _, err := pool.Exec(t.Context(), sql); err != nil {
			t.Fatal(err)
		}
	}
	run(`alter table processing.jobs rename to away`) // every question fails now
	until(sign, strings.Count(said.String(), sign)+4)
	run(`alter table processing.away rename to jobs`)
	if _, err := svc.Cancel(t.Context(), "app", job.ID); err != nil {
		t.Fatal(err)
	}
	until(`"state":"cancelled"`, 2) // the job's and its output's: it goes on where it was
	leave()
	_ = a.Body.Close()
	server.Close() // waits until the handler has noticed that nobody listens
	families, err := registry.Gather()
	if err != nil {
		t.Fatal(err)
	}
	for _, f := range families {
		for _, m := range f.GetMetric() {
			t.Errorf("the stream is counted: %v", m)
		}
	}
}

// A stream does not go on for ever without knowing anything: neither when every question fails, nor when none is answered.
func TestAStreamEndsWhenNobodyKnowsHowTheJobIs(t *testing.T) {
	wasSilence, wasUnanswered := silence, unanswered
	silence, unanswered = 50*time.Millisecond, 500*time.Millisecond
	defer func() { silence, unanswered = wasSilence, wasUnanswered }()
	svc, pool := service(t)
	for name, hinder := range map[string]string{"every question fails": `alter table processing.jobs rename to away`,
		"no question is answered": `lock table processing.jobs in access exclusive mode`} {
		t.Run(name, func(t *testing.T) {
			made, _, err := svc.Create(t.Context(), processing.Request{Product: "app", IdempotencyKey: name, Mode: "cpu", Priority: processing.Normal, File: &processing.File{Bytes: 1, Type: "audio/mp4"}})
			if err != nil {
				t.Fatal(err)
			}
			tx, err := pool.Begin(t.Context())
			if err != nil {
				t.Fatal(err)
			}
			defer func() { _ = tx.Rollback(context.WithoutCancel(t.Context())) }()
			if _, err := tx.Exec(t.Context(), hinder); err != nil {
				t.Fatal(err)
			}
			if strings.HasPrefix(hinder, "alter") { // others see it once it is committed
				if err := tx.Commit(t.Context()); err != nil {
					t.Fatal(err)
				}
				defer func() {
					if _, err := pool.Exec(context.WithoutCancel(t.Context()), `alter table processing.away rename to jobs`); err != nil {
						t.Error(err)
					}
				}()
			}
			ctx, enough := context.WithTimeout(t.Context(), 2*time.Minute)
			defer enough()
			w := httptest.NewRecorder()
			if err := (stream{api{service: svc, log: logging.Discard()}, context.WithValue(ctx, callerKey{}, caller{product: "app"}), made}).VisitFollowJobResponse(w); err != nil {
				t.Error(err)
			}
			if ctx.Err() != nil || strings.Count(w.Body.String(), ": waiting") < 2 {
				t.Errorf("it went on, or ended at once: %q", w.Body)
			}
		})
	}
}

// Every way in which the module refuses has an answer of its own, and what is ours says nothing of our insides.
func TestRefuse(t *testing.T) {
	a := api{log: logging.Discard()}
	for _, x := range why {
		w := httptest.NewRecorder()
		a.refuse(w, httptest.NewRequest("GET", "/", nil), fmt.Errorf("more: %w", x.err))
		if w.Code != x.status || !strings.Contains(w.Body.String(), `"`+x.said.Code+`"`) || strings.Contains(w.Body.String(), "more:") {
			t.Errorf("%v: %d %s", x.err, w.Code, w.Body)
		}
	}
	w := httptest.NewRecorder()
	a.refuse(w, httptest.NewRequest("GET", "/", nil), errors.New("password=hunter2"))
	if w.Code != 500 || strings.Contains(w.Body.String(), "hunter2") || !strings.Contains(w.Body.String(), `"retryable":true`) {
		t.Errorf("%d %s", w.Code, w.Body)
	}
}
