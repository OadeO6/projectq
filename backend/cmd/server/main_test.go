package main

import (
	"bufio"
	"cmp"
	"context"
	"crypto/sha256"
	"encoding/base64"
	"encoding/json"
	"fmt"
	"io"
	"net"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"regexp"
	"slices"
	"strings"
	"sync"
	"testing"
	"time"

	"github.com/getkin/kin-openapi/openapi3"
	"github.com/go-chi/chi/v5"
	"github.com/prometheus/client_golang/prometheus"

	"projectq/backend/internal/db"
	"projectq/backend/internal/dbtest"
	"projectq/backend/internal/health"
	"projectq/backend/internal/httpapi"
	"projectq/backend/internal/logging"
)

// settings are complete; Hatchet and R2 are away.
func settings(t *testing.T, address, name, user, password string) []string {
	t.Helper()
	dir := t.TempDir()
	file := func(name, content string) string {
		p := filepath.Join(dir, name)
		if err := os.WriteFile(p, []byte(content), 0o600); err != nil {
			t.Fatal(err)
		}
		return p
	}
	var callers, nodes string // the key of "app" is "app-key"
	for _, name := range []string{"app", "other"} {
		callers += fmt.Sprintf("%s %x\n", name, sha256.Sum256([]byte(name+"-key")))
	}
	for _, name := range []string{"light-1", "cpu-1"} {
		nodes += fmt.Sprintf("%s %x\n", name, sha256.Sum256([]byte(name+"-key")))
	}
	claims := fmt.Sprintf(`{"sub":"707d0855-80ab-4e1f-a156-f1c4546cbf52","server_url":"http://127.0.0.1:2","grpc_broadcast_address":"127.0.0.1:2","exp":%d}`, time.Now().Add(time.Hour).Unix())
	return []string{
		"BUILD=1262c40", "LISTEN_PUBLIC=127.0.0.1:0", "LISTEN_INTERNAL=127.0.0.1:0",
		"DATABASE_ADDRESS=" + address, "DATABASE_NAME=" + name, "DATABASE_USER=" + user, "DATABASE_PASSWORD_FILE=" + file("pw", password),
		"HATCHET_TOKEN_FILE=" + file("token", "e30."+base64.RawURLEncoding.EncodeToString([]byte(claims))+".c2ln"), "HATCHET_TLS=false",
		"STORAGE_CREDENTIALS_FILE=" + file("r2", "R2_ENDPOINT=http://127.0.0.1:3\nR2_ACCESS_KEY_ID=k\nR2_SECRET_ACCESS_KEY=r2-secret\n"), "STORAGE_BUCKET=b",
		"KEYS_CALLERS_FILE=" + file("callers", callers), "KEYS_NODES_FILE=" + file("nodes", nodes),
	}
}

// The whole program with everything it depends on away: it starts, says so, and stops cleanly when told to.
func TestServeWithoutItsDependencies(t *testing.T) {
	environ := settings(t, "127.0.0.1:1", "x", "x", "db-secret")
	ctx, stop := context.WithCancel(context.Background())
	defer stop()
	r, w := io.Pipe()
	ended := make(chan error, 1)
	go func() { ended <- run(ctx, nil, environ, logging.New(w, "backend"), w); _ = w.Close() }()

	lines := bufio.NewScanner(r)
	var log strings.Builder
	at := map[string]string{}
	for len(at) < 2 && lines.Scan() {
		log.WriteString(lines.Text() + "\n")
		var l struct{ Msg, Side, Address string }
		if json.Unmarshal(lines.Bytes(), &l) == nil && l.Msg == "listening" {
			at[l.Side] = l.Address
		}
	}
	rest := make(chan string)
	go func() { b, _ := io.ReadAll(r); rest <- string(b) }()

	if code, body := get(t, at["public"]+"/healthz"); code != 200 {
		t.Errorf("/healthz: %d %s", code, body)
	}
	if code, body := get(t, at["public"]+"/readyz"); code != 404 {
		t.Errorf("/readyz is reachable on the public side: %d %s", code, body)
	}
	if code, body := get(t, at["public"]+"/metrics"); code != 404 {
		t.Errorf("/metrics is reachable on the public side: %d %s", code, body)
	}
	if code, body := get(t, at["internal"]+"/v1/x"); code != 404 { // the public side's answer, and counted there
		t.Errorf("/v1/x: %d %s", code, body)
	}
	if code, body := get(t, at["internal"]+"/metrics"); code != 200 {
		t.Errorf("/metrics: %d %s", code, body)
	} else {
		for _, want := range []string{`dependency_up{dependency="database"} 0`, `http_request_duration_seconds_count{method="GET",route="unmatched",side="public",status="404"} 3`,
			"db_pool_connections_max", "go_goroutines", "process_resident_memory_bytes", `build_info{build="1262c40"} 1`} {
			if !strings.Contains(body, want) {
				t.Errorf("/metrics does not have %s", want)
			}
		}
	}
	if code, body := get(t, at["public"]+"/docs/"); code != 404 {
		t.Errorf("/docs/ is reachable on the public side: %d %s", code, body)
	}
	shown(t, at["internal"])
	code, body := get(t, at["internal"]+"/readyz")
	var rep health.Report
	if err := json.Unmarshal([]byte(body), &rep); err != nil || code != 503 || len(rep.Checks) != 4 {
		t.Errorf("/readyz: %d %s (%v)", code, body, err)
	}
	for i, want := range []struct{ name, says string }{{"database", "127.0.0.1:1"}, {"hatchet-engine", "run details"}, {"hatchet-api", "workflow runs"}, {"storage", "127.0.0.1:3"}} {
		if c := rep.Checks[i]; c.OK || c.Name != want.name || !strings.Contains(c.Error, want.says) {
			t.Errorf("%+v, want %+v", c, want)
		}
	}

	stop()
	select {
	case err := <-ended:
		if err != nil {
			t.Error(err)
		}
	case <-time.After(10 * time.Second):
		t.Fatal("did not stop")
	}
	all := log.String() + body + <-rest
	if !strings.Contains(all, `"msg":"stopping"`) || strings.Contains(all, "secret") || strings.Contains(all, "cut off") {
		t.Errorf("no clean end, or a secret in it:\n%s", all)
	}
	for _, l := range strings.Split(strings.TrimSpace(all), "\n") {
		if !json.Valid([]byte(l)) {
			t.Errorf("not a JSON line: %s", l)
		}
	}
}

// shown holds the docs page to the running program: what it shows is answered, and in the form it says.
func shown(t *testing.T, internal string) {
	_, body := get(t, internal+"/docs/openapi.json")
	doc, err := openapi3.NewLoader().LoadFromData([]byte(body))
	if err != nil {
		t.Fatalf("%v in %.200s", err, body)
	}
	for path, item := range doc.Paths.Map() {
		if item.Get == nil || strings.Contains(path, "{") {
			continue
		}
		code, body := get(t, internal+path)
		answer := cmp.Or(item.Get.Responses.Status(code), item.Get.Responses.Default())
		if answer == nil {
			t.Errorf("%s answers %d, and the page does not say so", path, code)
			continue
		}
		if media := answer.Value.Content.Get("application/json"); media != nil {
			var v any
			if err := json.Unmarshal([]byte(body), &v); err != nil {
				t.Errorf("%s: %v", path, err)
			} else if err := media.Schema.Value.VisitJSON(v); err != nil {
				t.Errorf("%s does not answer as the page says: %v", path, err)
			}
		}
	}
	if doc.Paths.Len() == 0 || doc.Info.Version != "1262c40" {
		t.Errorf("%d calls of build %s", doc.Paths.Len(), doc.Info.Version)
	}
}

// The docs page tries the API from the internal side: it must meet the API itself, once, and nothing else may move there.
func TestTheInternalSideAnswersTheAPIAsThePublicSideDoes(t *testing.T) {
	registry := prometheus.NewRegistry()
	public := httpapi.NewRouter(httpapi.Public, logging.Discard(), registry)
	internal := httpapi.NewRouter(httpapi.Internal, logging.Discard(), registry)
	public.Get("/v1/jobs/{id}", func(w http.ResponseWriter, r *http.Request) {
		_, _ = fmt.Fprintf(w, "job %s for %s", chi.URLParam(r, "id"), r.Header.Get("Authorization"))
	})
	public.Get("/other", func(http.ResponseWriter, *http.Request) {})
	internal.Get("/node/v1/x", func(w http.ResponseWriter, _ *http.Request) { _, _ = io.WriteString(w, "a worker's") })
	both := withAPI(internal, public)
	for path, want := range map[string]string{"/v1/jobs/7": "200 job 7 for Bearer k", "/v1/nothing": "404", "/other": "404", "/v1x": "404", "/node/v1/x": "200 a worker's"} {
		w, r := httptest.NewRecorder(), httptest.NewRequest("GET", path, nil)
		r.Header.Set("Authorization", "Bearer k")
		both.ServeHTTP(w, r)
		if got := fmt.Sprintf("%d %s", w.Code, w.Body); !strings.HasPrefix(got, want) {
			t.Errorf("%s: %q", path, got)
		}
	}
	families, err := registry.Gather()
	if err != nil {
		t.Fatal(err)
	}
	var counted []string
	for _, m := range families[0].GetMetric() {
		l := m.GetLabel()
		counted = append(counted, fmt.Sprint(l[2].GetValue(), " ", l[1].GetValue(), " ", m.GetHistogram().GetSampleCount()))
	}
	slices.Sort(counted)
	if want := []string{"internal /node/v1/x 1", "internal unmatched 2", "public /v1/jobs/{id} 1", "public unmatched 1"}; !slices.Equal(counted, want) {
		t.Errorf("counted as %v", counted)
	}
}

// The last second of requests is what one wants to see after a stop: their spans are sent on the way out. But a receiver
// that hangs does not keep the program from ending.
func TestStoppingSendsTheLastSpans(t *testing.T) {
	for _, hangs := range []bool{false, true} {
		t.Run(fmt.Sprintf("the receiver hangs: %v", hangs), func(t *testing.T) {
			got, release := make(chan string, 10), make(chan struct{})
			receiver := httptest.NewServer(http.HandlerFunc(func(_ http.ResponseWriter, r *http.Request) {
				b, _ := io.ReadAll(r.Body)
				got <- string(b)
				if hangs {
					<-release
				}
			}))
			defer receiver.Close()
			defer close(release)
			ctx, stop := context.WithCancel(t.Context())
			defer stop()
			r, w := io.Pipe()
			ended := make(chan error, 1)
			environ := append(settings(t, "127.0.0.1:1", "x", "x", "x"), "TRACES_ENDPOINT="+receiver.URL+"/v1/traces")
			go func() { ended <- run(ctx, nil, environ, logging.New(w, "backend"), w); _ = w.Close() }()
			at := make(chan string, 1)
			go func() {
				for lines := bufio.NewScanner(r); lines.Scan(); {
					var l struct{ Msg, Side, Address string }
					if json.Unmarshal(lines.Bytes(), &l) == nil && l.Msg == "listening" && l.Side == "public" {
						at <- l.Address
					}
				}
			}()
			get(t, <-at+"/v1/x")
			start := time.Now()
			stop()
			if err := <-ended; err != nil || time.Since(start) > 3*time.Second {
				t.Errorf("%v after %v", err, time.Since(start))
			}
			select {
			case b := <-got:
				if !strings.Contains(b, "GET unmatched") || !strings.Contains(b, "projectq-backend") {
					t.Errorf("%q", b)
				}
			default:
				t.Error("the last span was never sent")
			}
		})
	}
}

// program is a whole backend, and what it logged.
type program struct {
	public, internal string // where it answers
	stop             func()

	mu  sync.Mutex
	log []map[string]any
}

func (p *program) leads(loop string) bool {
	p.mu.Lock()
	defer p.mu.Unlock()
	return slices.ContainsFunc(p.log, func(l map[string]any) bool { return l["msg"] == "leading" && l["loop"] == loop })
}

// wentWell: the tests say again what is answered with "our fault, try again", as callers do. So a fault that is gone the
// second time would hide there: here every one must be a dependency's that did not answer, and a panic never is.
func (p *program) wentWell(t *testing.T) {
	t.Helper()
	p.mu.Lock()
	defer p.mu.Unlock()
	for _, l := range p.log {
		msg, why := fmt.Sprint(l["msg"]), fmt.Sprint(l["error"])
		failed := msg == "a call failed" || msg == "a worker's message failed" || msg == "a stream broke off"
		if msg == "panic" || failed && (!noAnswer.MatchString(why) || refused.MatchString(why)) {
			t.Errorf("%s: %s", msg, why)
		}
	}
}

// noAnswer: Postgres cut us off (25P04), or could not be reached in time; storage was away, as some tests want it.
var noAnswer = regexp.MustCompile(`SQLSTATE 25P04|failed to connect|deadline exceeded|StatusCode: 503`)

// refused: Postgres did answer. The password is wrong (28), or it has no connection left for us (53).
var refused = regexp.MustCompile(`SQLSTATE (28|53)`)

func start(t *testing.T, environ []string) *program {
	t.Helper()
	ctx, stop := context.WithCancel(t.Context())
	r, w := io.Pipe()
	p, at, ended := &program{}, make(chan [2]string, 2), make(chan error, 1)
	go func() { ended <- run(ctx, nil, environ, logging.New(w, "backend"), w); _ = w.Close() }()
	go func() {
		for lines := bufio.NewScanner(r); lines.Scan(); {
			var l map[string]any
			if json.Unmarshal(lines.Bytes(), &l) != nil {
				continue
			}
			p.mu.Lock()
			p.log = append(p.log, l)
			p.mu.Unlock()
			if l["msg"] == "listening" {
				at <- [2]string{l["side"].(string), l["address"].(string)}
			}
		}
	}()
	p.stop = sync.OnceFunc(func() {
		stop()
		if err := <-ended; err != nil {
			t.Error(err)
		}
	})
	t.Cleanup(func() { p.stop(); p.wentWell(t) })
	for range 2 {
		if a := <-at; a[0] == "public" {
			p.public = a[1]
		} else {
			p.internal = a[1]
		}
	}
	return p
}

// Two copies of the backend beside each other: one of them sends, whichever stored the job, and when it stops the other
// goes on. Nothing calls the module yet, so the job is stored as it would store it.
func TestTwoCopiesOfTheProgram(t *testing.T) {
	token := os.Getenv("TEST_HATCHET_TOKEN_FILE")
	if token == "" {
		t.Fatal("this test needs the local setup: run `make up`, then `make check`")
	}
	pool := dbtest.New(t)
	c := pool.Config().ConnConfig
	environ := settings(t, fmt.Sprintf("%s:%d", c.Host, c.Port), c.Database, c.User, dbtest.Password(t))
	for i, v := range environ {
		if strings.HasPrefix(v, "HATCHET_TOKEN_FILE=") {
			environ[i] = "HATCHET_TOKEN_FILE=" + token
		}
	}
	copies := []*program{start(t, environ), start(t, environ)}
	// How long it took is said and not judged, as in internal/db/lead_test.go.
	soon := func(within time.Duration, what string, is func() bool) {
		t.Helper()
		start := time.Now()
		for !is() {
			if time.Since(start) > 5*time.Minute { // 39 s were seen for a sending that usually takes one, at a load of 180
				t.Fatalf("not within 5 minutes: %s", what)
			}
			time.Sleep(20 * time.Millisecond)
		}
		if took := time.Since(start); took > within {
			t.Logf("SLOW: %s after %v, usually within %v", what, took.Round(time.Millisecond), within)
		}
	}
	const sender = "processing.sender"
	soon(10*time.Second, "one copy leads each loop", func() bool {
		for _, loop := range []string{sender, "processing.reconciler", "processing.checker", "processing.uploads"} {
			if !copies[0].leads(loop) && !copies[1].leads(loop) {
				return false
			}
		}
		return true
	})
	sent := func() bool {
		var waiting int
		if err := pool.QueryRow(t.Context(), `select count(*) from processing.dispatches where run is null`).Scan(&waiting); err != nil {
			t.Fatal(err)
		}
		return waiting == 0
	}
	store := func() {
		t.Helper()
		if _, err := pool.Exec(t.Context(), `with u as (insert into processing.uploads (key, bytes, type) values (gen_random_uuid(), 1, 'audio/mp4') returning id),
			j as (insert into processing.jobs (product, idempotency_key, mode, allow_other_mode, priority, force, upload, state)
				select 'app', gen_random_uuid(), 'cpu', false, 2, false, id, 'checking' from u returning id),
			d as (insert into processing.dispatches (job, priority) select id, 2 from j returning id)
			select pg_notify('processing_dispatches', '') from d`); err != nil {
			t.Fatal(err)
		}
	}
	store()
	soon(2*time.Second, "it was sent", sent)
	for _, p := range copies { // both show the same, whichever leads
		var body string
		// When the database takes longer than 2 s these lines are left out (docs/operations.md). A wrong one never is right.
		soon(2*time.Second, "/metrics had its answer from the database", func() bool {
			_, body = get(t, p.internal+"/metrics")
			return strings.Contains(body, "\njobs_open{") && strings.Contains(body, "\ndispatch_oldest_due_seconds ")
		})
		if !strings.Contains(body, `jobs_open{state="checking"} 1`) || !strings.Contains(body, "\ndispatch_oldest_due_seconds 0\n") {
			t.Errorf("/metrics does not show the job: %s", regexp.MustCompile(`(?m)^(jobs_open|dispatch_oldest).*$`).FindAllString(body, -1))
		}
	}
	first, second := copies[0], copies[1]
	if second.leads(sender) {
		first, second = second, first
	}
	if second.leads(sender) {
		t.Fatal("both send")
	}
	first.stop()
	store()
	soon(10*time.Second, "the other copy has sent it", sent)
	if !second.leads(sender) {
		t.Error("sent by a copy that does not lead")
	}
}

func TestRunRefuses(t *testing.T) {
	if err := run(context.Background(), nil, nil, logging.Discard(), io.Discard); err == nil || !strings.Contains(err.Error(), "LISTEN_PUBLIC") {
		t.Errorf("without settings: %v", err)
	}
	environ := settings(t, "127.0.0.1:1", "x", "x", "x")
	if err := run(context.Background(), nil, append(environ, "KEYS_NODES_FILE=/nowhere"), logging.Discard(), io.Discard); err == nil || !strings.Contains(err.Error(), "/nowhere") {
		t.Errorf("without the nodes' keys: %v", err)
	}
	if err := run(context.Background(), []string{"migarte"}, settings(t, "127.0.0.1:1", "x", "x", "x"), logging.Discard(), io.Discard); err == nil || !strings.Contains(err.Error(), "migarte") {
		t.Errorf("a misspelled command: %v", err)
	}
	taken, err := new(net.ListenConfig).Listen(t.Context(), "tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	defer func() { _ = taken.Close() }()
	if err := listen(t.Context(), logging.Discard(), side{"public", taken.Addr().String(), nil}); err == nil {
		t.Error("the address is taken, and nobody said so")
	}
}

func TestMigrateCommand(t *testing.T) {
	pool := dbtest.Empty(t)
	c := pool.Config().ConnConfig
	environ := settings(t, fmt.Sprintf("%s:%d", c.Host, c.Port), c.Database, c.User, dbtest.Password(t))
	if err := run(t.Context(), []string{"migrate"}, environ, logging.Discard(), io.Discard); err != nil {
		t.Fatal(err)
	}
	if err := db.Check(t.Context(), pool); err != nil {
		t.Error(err)
	}
}

// A connection that never comes back must not keep the program from ending.
func TestClosePoolDoesNotWaitForEver(t *testing.T) {
	pool := dbtest.Empty(t)
	held, err := pool.Acquire(t.Context())
	if err != nil {
		t.Fatal(err)
	}
	defer held.Release()
	start := time.Now()
	closePool(pool, logging.Discard())
	if took := time.Since(start); took < time.Second || took > 2*time.Second {
		t.Errorf("took %v, want about a second", took)
	}
}

// Stopping lets a request finish, and does not wait for ever for one that does not.
func TestStopping(t *testing.T) {
	was := grace
	grace = time.Second
	defer func() { grace = was }()
	for _, c := range []struct {
		name  string
		takes time.Duration
		whole bool
	}{{"finishes in time", 300 * time.Millisecond, true}, {"does not", time.Minute, false}} {
		t.Run(c.name, func(t *testing.T) {
			ctx, stop := context.WithCancel(t.Context())
			inside, left := make(chan struct{}), make(chan struct{})
			h := http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
				defer close(left)
				close(inside)
				select {
				case <-time.After(c.takes):
					_, _ = io.WriteString(w, "whole")
				case <-r.Context().Done():
				}
			})
			r, w := io.Pipe()
			ended := make(chan error, 1)
			go func() {
				ended <- listen(ctx, logging.New(w, "backend"), side{"public", "127.0.0.1:0", h})
				_ = w.Close()
			}()
			lines := bufio.NewScanner(r)
			lines.Scan()
			var l struct{ Address string }
			if err := json.Unmarshal(lines.Bytes(), &l); err != nil {
				t.Fatal(err)
			}
			go func() { _, _ = io.Copy(io.Discard, r) }()
			answer := make(chan string, 1)
			go func() {
				res, err := http.Get("http://" + l.Address)
				if err != nil {
					answer <- ""
					return
				}
				defer func() { _ = res.Body.Close() }()
				b, _ := io.ReadAll(res.Body)
				answer <- string(b)
			}()
			<-inside
			start := time.Now()
			stop()
			if err := <-ended; err != nil {
				t.Errorf("a stop is not a failure: %v", err)
			}
			if took := time.Since(start); took > grace+500*time.Millisecond {
				t.Errorf("took %v", took)
			}
			if got := <-answer == "whole"; got != c.whole {
				t.Errorf("answered in whole: %v, want %v", got, c.whole)
			}
			<-left // its context has ended
		})
	}
}

func get(t *testing.T, address string) (int, string) {
	t.Helper()
	res, err := http.Get("http://" + address)
	if err != nil {
		t.Fatal(err)
	}
	defer func() { _ = res.Body.Close() }()
	b, err := io.ReadAll(res.Body)
	if err != nil {
		t.Fatal(err)
	}
	return res.StatusCode, string(b)
}
