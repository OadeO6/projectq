package main

import (
	"bufio"
	"compress/gzip"
	"context"
	"encoding/json"
	"fmt"
	"io"
	"net"
	"net/http"
	"net/url"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"testing"
	"time"

	"github.com/getkin/kin-openapi/openapi3"
	"github.com/google/go-cmp/cmp"
	"github.com/google/uuid"
	"github.com/jackc/pgx/v5/pgxpool"

	"projectq/backend/internal/contract"
	"projectq/backend/internal/dbtest"
	"projectq/backend/internal/store/storetest"
	"projectq/contracts"
)

// The whole program, with a real database and a bucket in memory. The test is the caller and the workers, over HTTP.
// Hatchet is away: what it would hand out is read from the database.
type stage struct {
	*testing.T
	p        *program
	pool     *pgxpool.Pool
	bucket   *storetest.Bucket
	contract *openapi3.T
}

func newStage(t *testing.T) *stage {
	t.Helper()
	pool, bucket := dbtest.New(t), storetest.New(t)
	c := pool.Config().ConnConfig
	environ := settings(t, fmt.Sprintf("%s:%d", c.Host, c.Port), c.Database, c.User, dbtest.Password(t))
	for i, v := range environ {
		if strings.HasPrefix(v, "STORAGE_CREDENTIALS_FILE=") {
			environ[i] = "STORAGE_CREDENTIALS_FILE=" + bucket.Settings.CredentialsFile
		}
	}
	doc, err := openapi3.NewLoader().LoadFromData(contracts.API)
	if err != nil {
		t.Fatal(err)
	}
	return &stage{T: t, p: start(t, environ), pool: pool, bucket: bucket, contract: doc}
}

var noRedirect = &http.Client{CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}

// send says something again while the answer is that it is our fault and worth another try, as callers and workers do: on a
// starved machine a time limit of ours fires with nothing broken. What stays so for a minute is a fault.
func (s *stage) send(method, url, key string, body any, header http.Header) (code int, b []byte, h http.Header) {
	s.Helper()
	for end := time.Now().Add(time.Minute); ; time.Sleep(100 * time.Millisecond) {
		code, b, h = s.once(method, url, key, body, header)
		if code < 500 || !strings.Contains(string(b), `"retryable":true`) || time.Now().After(end) {
			return code, b, h
		}
		s.Logf("SLOW: %s %s: %d, and said again", method, strings.SplitN(url, "?", 2)[0], code)
	}
}

func (s *stage) once(method, url, key string, body any, header http.Header) (int, []byte, http.Header) {
	s.Helper()
	var text string
	switch b := body.(type) {
	case nil:
	case string:
		text = b
	default:
		j, err := json.Marshal(b)
		if err != nil {
			s.Fatal(err)
		}
		text = string(j)
	}
	r, err := http.NewRequestWithContext(s.Context(), method, url, strings.NewReader(text))
	if err != nil {
		s.Fatal(err)
	}
	for name, values := range header {
		r.Header[name] = values
	}
	if key != "" {
		r.Header.Set("Authorization", "Bearer "+key)
	}
	if body != nil && r.Header.Get("Content-Type") == "" {
		r.Header.Set("Content-Type", "application/json")
	}
	a, err := noRedirect.Do(r)
	if err != nil {
		s.Fatal(err)
	}
	defer func() { _ = a.Body.Close() }()
	b, err := io.ReadAll(a.Body)
	if err != nil {
		s.Fatal(err)
	}
	return a.StatusCode, b, a.Header
}

// job asks something that is answered with a job, and holds the answer to the contract.
func (s *stage) job(want int, method, path string, body any, header http.Header) (job map[string]any) {
	s.Helper()
	code, b, _ := s.once(method, "http://"+s.p.internal+path, "app-key", body, header)
	if code >= 500 { // it may have been done all the same: then the job is not new to who says it again
		if code, b, _ = s.send(method, "http://"+s.p.internal+path, "app-key", body, header); code == 200 {
			want = 200
		}
	}
	if code != want {
		s.Fatalf("%s %s: %d %s, want %d", method, path, code, b, want)
	}
	if err := json.Unmarshal(b, &job); err != nil {
		s.Fatal(err)
	}
	if err := s.contract.Components.Schemas["Job"].Value.VisitJSON(job); err != nil {
		s.Errorf("%s %s breaks the contract: %v", method, path, err)
	}
	return job
}

func anyKey() http.Header { return http.Header{"Idempotency-Key": {uuid.NewString()}} }

// at reads a place in a document: "outputs.captions.state".
func at(doc any, path string) any {
	for _, name := range strings.Split(path, ".") {
		m, ok := doc.(map[string]any)
		if !ok {
			return nil
		}
		doc = m[name]
	}
	return doc
}

func (s *stage) report(want int, node, path string, body any) []byte {
	s.Helper()
	code, b, _ := s.send("POST", "http://"+s.p.internal+"/node/v1"+path, node+"-key", body, nil)
	if code != want {
		s.Fatalf("%s from %s: %d %s, want %d", path, node, code, b, want)
	}
	return b
}

func (s *stage) says(want, node, attempt string, result any) {
	s.Helper()
	r, err := contract.Read[contract.Receipt](s.report(200, node, "/attempts/"+attempt+"/result", result))
	if err != nil || r.Outcome != want {
		s.Fatalf("%+v, %v, want %s", r, err, want)
	}
}

// dispatch is the one that is to be done for a job now.
func (s *stage) dispatch(job any) (id string) {
	s.Helper()
	if err := s.pool.QueryRow(s.Context(), `select d.id::text from processing.dispatches d, processing.job_outputs o
		left join processing.renderings r on r.recognition = o.recognition and r.source = any(o.sources) and r.state = 'open'
		where o.job = $1::text::uuid and d.stopped is null and (d.job = o.job or d.work = o.work or d.rendering = r.id)`, job).Scan(&id); err != nil {
		s.Fatalf("nothing is to be done for the job: %v", err)
	}
	return id
}

func order[T contract.Message](s *stage, node, dispatch, build string) T {
	s.Helper()
	o, err := contract.Read[T](s.report(200, node, "/start", contract.Start{Dispatch: dispatch, Key: uuid.NewString(), Node: node, Build: build}))
	if err != nil {
		s.Fatal(err)
	}
	return o
}

func (s *stage) example(path string) []byte {
	s.Helper()
	b, err := os.ReadFile(filepath.Join("../../../packages/contracts/examples", path))
	if err != nil {
		s.Fatal(err)
	}
	return b
}

func now() string { return time.Now().UTC().Format("2006-01-02T15:04:05.000Z") }

// sending are the headers that belong to an address.
func sending(a contract.Address) http.Header {
	h := http.Header{}
	for name, value := range a.Headers {
		h.Set(name, value)
	}
	return h
}

// put writes a file as an address says.
func (s *stage) put(a contract.Address, body string) {
	s.Helper()
	if code, b, _ := s.send("PUT", a.URL, "", body, sending(a)); code != 200 {
		s.Fatalf("storage answers %d %s", code, b)
	}
}

const upload = "ten bytes."

func request(more map[string]any) map[string]any {
	r := map[string]any{"mode": "cpu", "file": map[string]any{"bytes": len(upload), "type": "audio/mp4"}, "outputs": map[string]any{"captions": map[string]any{}}}
	for name, value := range more {
		r[name] = value
	}
	return r
}

// uploaded is a new job whose file is there.
func (s *stage) uploaded(more map[string]any) (id string) {
	s.Helper()
	job := s.job(201, "POST", "/v1/jobs", request(more), anyKey())
	headers := map[string]string{}
	for name, value := range at(job, "upload.headers").(map[string]any) {
		headers[name] = value.(string)
	}
	s.put(contract.Address{URL: at(job, "upload.url").(string), Headers: headers}, upload)
	id = job["id"].(string)
	if job = s.job(200, "POST", "/v1/jobs/"+id+"/uploaded", nil, nil); job["state"] != "checking" || job["upload"] != nil {
		s.Fatalf("%v", job)
	}
	return id
}

const heard = "recognition/good/repeated-verse.json"

func (s *stage) prepared(id, sound string) {
	s.Helper()
	o := order[contract.PrepareOrder](s, "light-1", s.dispatch(id), "b1")
	if o.Longest != 3_600_000 || o.WriteSound.Headers["content-type"] != "audio/flac" || o.WriteTrack.Headers["content-type"] != "" {
		s.Errorf("%+v", o)
	}
	if code, b, _ := s.send("GET", o.Read.URL, "", nil, sending(o.Read)); code != 200 || string(b) != upload {
		s.Errorf("the upload: %d %q", code, b)
	}
	s.put(o.WriteSound, "fLaC of "+sound)
	s.says("accepted", "light-1", o.Attempt, contract.PrepareResult{At: now(), SoundHash: strings.Repeat(sound, 64), Duration: 22860, Decoder: "ffmpeg", Warnings: []string{}})
}

// recognition is the example, made by a node of ours.
func (s *stage) recognition() (doc map[string]any, build string) {
	s.Helper()
	if err := json.Unmarshal(s.example(heard), &doc); err != nil {
		s.Fatal(err)
	}
	doc["made_by"].(map[string]any)["mode"] = "cpu"
	doc["a_field_of_a_newer_engine"] = "kept"
	return doc, at(doc, "made_by.build").(string)
}

func (s *stage) rendered(id, source string) {
	s.Helper()
	o := order[contract.RenderOrder](s, "light-1", s.dispatch(id), "0")
	if o.Source != source {
		s.Fatalf("%s is rendered, and %s was asked for", o.Source, source)
	}
	if o.Write.Headers["cache-control"] != "public, max-age=31536000, immutable" {
		s.Errorf("%v", o.Write.Headers)
	}
	_, packed, _ := s.send("GET", o.Read.URL, "", nil, nil)
	z, err := gzip.NewReader(strings.NewReader(string(packed)))
	if err != nil {
		s.Fatal(err)
	}
	b, err := io.ReadAll(z) // to its very end: a file that was cut short is an error here
	if err != nil {
		s.Fatal(err)
	}
	var is map[string]any
	if err := json.Unmarshal(b, &is); err != nil {
		s.Fatal(err)
	}
	if want, _ := s.recognition(); cmp.Diff(want, is) != "" {
		s.Errorf("the Recognition that is kept: %s", cmp.Diff(want, is))
	}
	s.put(o.Write, "captions in "+source)
	s.says("accepted", "light-1", o.Attempt, contract.RenderResult{At: now(), Bytes: 9, SHA256: strings.Repeat("ab", 32), RecitationPercent: 85.3,
		Surahs: []contract.Surah{{Surah: 26, Name: "Ash-Shu'ara", Ayahs: [2]int{217, 219}}}, Review: contract.Review{Reasons: []string{}}})
}

// M1's "Done when", with the workers played: a recording goes in and its caption file comes out; the same sound is reused;
// another Source is only rendered.
func TestARecordingGoesInAndItsCaptionsComeOut(t *testing.T) {
	s := newStage(t)
	id := s.uploaded(map[string]any{"reference": "post_8812"})
	s.prepared(id, "a")

	doc, build := s.recognition()
	o := order[contract.RecognizeOrder](s, "cpu-1", s.dispatch(id), build)
	if _, b, _ := s.send("GET", o.Read.URL, "", nil, nil); string(b) != "fLaC of a" || o.Duration != 22860 || o.Mode != "cpu" {
		s.Errorf("%q, %+v", b, o)
	}
	if job := s.job(200, "GET", "/v1/jobs/"+id, nil, nil); job["state"] != "recognising" {
		t.Errorf("%v", job)
	}
	result := map[string]any{"at": now(), "recognition": doc}
	// Storage is away when an hour of work is delivered. The worker hears a 5xx and says it again: nothing is lost.
	s.bucket.Away(true)
	if code, b, _ := s.once("POST", "http://"+s.p.internal+"/node/v1/attempts/"+o.Attempt+"/result", "cpu-1-key", result, nil); code != 503 {
		t.Errorf("while storage is away: %d %s", code, b)
	}
	s.bucket.Away(false)
	s.says("accepted", "cpu-1", o.Attempt, result)
	s.says("accepted", "cpu-1", o.Attempt, result) // the answer was lost
	if n := len(s.bucket.Keys("recognitions/")); n != 1 {
		t.Errorf("%d Recognitions are stored", n)
	}
	s.rendered(id, "yusuf_ali")

	job := s.job(200, "GET", "/v1/jobs/"+id, nil, nil)
	if job["state"] != "completed" || at(job, "outputs.captions.made_by.reused") != false || at(job, "outputs.captions.made_by.build") != build || job["reference"] != "post_8812" {
		t.Errorf("%v", job)
	}
	file := at(job, "outputs.captions.files.yusuf_ali").(string)
	if _, b, _ := s.send("GET", file, "", nil, nil); string(b) != "captions in yusuf_ali" || !strings.Contains(file, "X-Amz-Expires=86400&") {
		t.Errorf("the caption file, for a day: %q at %s", b, file)
	}

	same := s.uploaded(nil)
	s.prepared(same, "a")
	if job = s.job(200, "GET", "/v1/jobs/"+same, nil, nil); job["state"] != "completed" || at(job, "outputs.captions.made_by.reused") != true {
		t.Errorf("the same sound again: %v", job)
	}

	captions := "http://" + s.p.internal + "/v1/recognitions/" + at(job, "outputs.captions.recognition").(string) + "/captions?source=pickthall"
	code, _, header := s.send("GET", captions, "app-key", nil, nil)
	if code != 202 || header.Get("Retry-After") != "1" {
		t.Errorf("another Source: %d %v", code, header)
	}
	third := s.job(201, "POST", "/v1/jobs", map[string]any{"mode": "cpu", "audio": job["audio"], "outputs": map[string]any{"captions": map[string]any{"sources": []string{"pickthall"}}}}, anyKey())
	if third["state"] != "finishing" {
		t.Errorf("%v", third)
	}
	s.rendered(third["id"].(string), "pickthall")
	code, _, header = s.send("GET", captions, "app-key", nil, nil)
	if _, b, _ := s.send("GET", header.Get("Location"), "", nil, nil); code != 302 || string(b) != "captions in pickthall" {
		t.Errorf("%d, and the file is %q", code, b)
	}
	var works int
	if err := s.pool.QueryRow(t.Context(), `select count(*) from processing.works`).Scan(&works); err != nil || works != 1 {
		t.Errorf("listened to %d times (%v)", works, err)
	}

	// An end is shown once every transaction that is older is over, those of the tests beside this one included.
	var b []byte
	var page map[string]any
	for end := time.Now().Add(2 * time.Minute); ; time.Sleep(100 * time.Millisecond) {
		_, b, _ = s.send("GET", "http://"+s.p.internal+"/v1/events", "app-key", nil, nil)
		page = nil
		if err := json.Unmarshal(b, &page); err != nil {
			t.Fatal(err)
		}
		if events, _ := page["events"].([]any); len(events) >= 3 || time.Now().After(end) {
			break
		}
	}
	if err := s.contract.Components.Schemas["EventPage"].Value.VisitJSON(page); err != nil {
		t.Error(err)
	}
	s.noSecretsInTheLog()
	if events := page["events"].([]any); len(events) != 3 || at(events[0], "job") != id || at(events[0], "type") != "job.completed" || at(events[0], "reference") != "post_8812" {
		t.Errorf("%s", b)
	}
}

func TestWhatIsRefused(t *testing.T) {
	s := newStage(t)
	public := "http://" + s.p.internal
	first := s.job(201, "POST", "/v1/jobs", request(nil), http.Header{"Idempotency-Key": {"one"}})
	mine := "/v1/jobs/" + first["id"].(string)
	if again := s.job(200, "POST", "/v1/jobs", request(nil), http.Header{"Idempotency-Key": {"one"}}); again["id"] != first["id"] {
		t.Errorf("the same request made another job: %v", again)
	}
	big, gpu := request(nil), request(map[string]any{"mode": "gpu"})
	big["file"] = map[string]any{"bytes": 1_000_000_001, "type": "video/mp4"}
	nobody := "/v1/jobs/019b4a10-7c00-7a14-8000-000000000014"
	for _, c := range []struct {
		name, key, method, path string
		body                    any
		header                  http.Header
		status                  int
		code, says              string
	}{
		{"no key", "", "GET", mine, nil, nil, 401, "unauthorized", ""},
		{"a node's key", "cpu-1-key", "GET", mine, nil, nil, 401, "unauthorized", ""},
		{"another product's job", "other-key", "GET", mine, nil, nil, 404, "not_found", ""},
		{"cancelling it", "other-key", "POST", mine + "/cancel", nil, nil, 404, "not_found", ""},
		{"its upload", "other-key", "POST", mine + "/uploaded", nil, nil, 404, "not_found", ""},
		{"following it", "other-key", "GET", mine + "/events", nil, nil, 404, "not_found", ""},
		{"no such job", "app-key", "GET", nobody, nil, nil, 404, "not_found", ""},
		{"no id", "app-key", "GET", "/v1/jobs/7", nil, nil, 400, "bad_request", "id: "},
		{"nothing uploaded", "app-key", "POST", mine + "/uploaded", nil, nil, 409, "upload_missing", ""},
		{"no Idempotency-Key", "app-key", "POST", "/v1/jobs", request(nil), nil, 400, "bad_request", "Idempotency-Key: "},
		{"the same one for something else", "app-key", "POST", "/v1/jobs", request(map[string]any{"reference": "x"}), http.Header{"Idempotency-Key": {"one"}}, 409, "idempotency_conflict", ""},
		{"a misspelled field", "app-key", "POST", "/v1/jobs", request(map[string]any{"priorty": "waiting"}), anyKey(), 400, "bad_request", `"priorty"`},
		{"another case", "app-key", "POST", "/v1/jobs", request(map[string]any{"Mode": "gpu"}), anyKey(), 400, "bad_request", `"Mode"`},
		{"a mode that is none", "app-key", "POST", "/v1/jobs", request(map[string]any{"mode": "tpu"}), anyKey(), 400, "bad_request", "mode: "},
		{"file and audio", "app-key", "POST", "/v1/jobs", request(map[string]any{"audio": first["id"]}), anyKey(), 400, "bad_request", `"not"`},
		{"neither", "app-key", "POST", "/v1/jobs", request(map[string]any{"file": nil}), anyKey(), 400, "bad_request", "file"},
		{"neither, not even null", "app-key", "POST", "/v1/jobs", map[string]any{"mode": "cpu", "outputs": map[string]any{"captions": map[string]any{}}}, anyKey(), 400, "bad_request", "neither"},
		{"an Audio we do not have", "app-key", "POST", "/v1/jobs", map[string]any{"mode": "cpu", "audio": first["id"], "outputs": map[string]any{"captions": map[string]any{}}}, anyKey(), 404, "not_found", ""},
		{"a Source that is not enabled", "app-key", "POST", "/v1/jobs", request(map[string]any{"outputs": map[string]any{"captions": map[string]any{"sources": []string{"sahih"}}}}), anyKey(), 400, "source_not_enabled", ""},
		{"too large a file", "app-key", "POST", "/v1/jobs", big, anyKey(), 413, "too_big", ""},
		{"a mode that nobody serves", "app-key", "POST", "/v1/jobs", gpu, anyKey(), 400, "mode_unavailable", ""},
		{"no JSON", "app-key", "POST", "/v1/jobs", "{", anyKey(), 400, "bad_request", ""},
		{"a NUL", "app-key", "POST", "/v1/jobs", request(map[string]any{"reference": "a\x00b"}), anyKey(), 400, "bad_request", "cannot be stored"},
		{"a key that is no text", "app-key", "POST", "/v1/jobs", request(nil), http.Header{"Idempotency-Key": {"\xff"}}, 400, "bad_request", "cannot be stored"},
		{"far too much", "app-key", "POST", "/v1/jobs", `{"x":"` + strings.Repeat("x", 2<<20) + `"}`, anyKey(), 413, "too_big", ""},
		{"no Recognition", "app-key", "GET", "/v1/recognitions/019b4a10-7c00-7a14-8000-000000000014/captions", nil, nil, 404, "not_found", ""},
		{"captions in a Source that is not enabled", "app-key", "GET", "/v1/recognitions/019b4a10-7c00-7a14-8000-000000000014/captions?source=sahih", nil, nil, 400, "source_not_enabled", ""},
		{"a place that is none", "app-key", "GET", "/v1/events?after=x", nil, nil, 400, "bad_request", "after"},
		{"too long a page", "app-key", "GET", "/v1/events?limit=501", nil, nil, 400, "bad_request", "limit: "},
	} {
		t.Run(c.name, func(t *testing.T) {
			code, b, header := s.send(c.method, public+c.path, c.key, c.body, c.header)
			var e struct {
				Error struct{ Code, Message string }
			}
			if err := json.Unmarshal(b, &e); err != nil || code != c.status || e.Error.Code != c.code || !strings.Contains(e.Error.Message, c.says) || e.Error.Message == "" {
				t.Errorf("%d %s", code, b)
			}
			if header.Get("Cache-Control") != "no-store" || len(e.Error.Message) > 300 {
				t.Errorf("%v %s", header, b)
			}
		})
	}
	var jobs int
	if err := s.pool.QueryRow(t.Context(), `select count(*) from processing.jobs`).Scan(&jobs); err != nil || jobs != 1 {
		t.Errorf("%d jobs were made (%v)", jobs, err)
	}
	if job := s.job(200, "POST", mine+"/cancel", nil, nil); job["state"] != "cancelled" {
		t.Errorf("%v", job)
	}
	if job := s.job(200, "POST", mine+"/uploaded", nil, nil); job["state"] != "cancelled" { // it stays as it is
		t.Errorf("%v", job)
	}
	s.noSecretsInTheLog()
}

// noSecretsInTheLog: every address in an answer or an order is a secret while it lasts, and so is a key.
func (s *stage) noSecretsInTheLog() {
	s.Helper()
	s.p.mu.Lock()
	defer s.p.mu.Unlock()
	all := fmt.Sprint(s.p.log)
	for _, secret := range []string{"X-Amz-Signature", "app-key", "light-1-key", "cpu-1-key"} {
		if strings.Contains(all, secret) {
			s.Errorf("%s is in the log", secret)
		}
	}
	if !strings.Contains(all, "request") {
		s.Error("nothing was logged: this proves nothing")
	}
}

// An upload's address may be written again within the hour. What was replaced after we were told of it is not read: the job
// would show the captions of another recording (R4).
func TestAnUploadThatWasReplacedIsNotRead(t *testing.T) {
	s := newStage(t)
	id := s.uploaded(nil)
	s.bucket.Put(s.bucket.Keys("uploads/")[0], "audio/mp4", "ten other.")
	o := order[contract.PrepareOrder](s, "light-1", s.dispatch(id), "b1")
	if code, b, _ := s.send("GET", o.Read.URL, "", nil, sending(o.Read)); code != 412 {
		t.Errorf("%d %q", code, b)
	}
}

// The address of an upload ends with its hour, however often the job is read: a file must not come after its job expired.
func TestHowLongAddressesLive(t *testing.T) {
	s := newStage(t)
	id := s.job(201, "POST", "/v1/jobs", request(nil), anyKey())["id"].(string)
	life := func(address any) int {
		t.Helper()
		u, err := url.Parse(address.(string))
		if err != nil {
			t.Fatal(err)
		}
		n, err := strconv.Atoi(u.Query().Get("X-Amz-Expires"))
		if err != nil {
			t.Fatal(err)
		}
		return n
	}
	aged := func(age string) map[string]any {
		t.Helper()
		if _, err := s.pool.Exec(t.Context(), `update processing.jobs set created = clock_timestamp() - $1::text::interval where id = $2::text::uuid`, age, id); err != nil {
			t.Fatal(err)
		}
		return s.job(200, "GET", "/v1/jobs/"+id, nil, nil)
	}
	if n := life(at(aged("0"), "upload.url")); n > 3600 || n < 3500 {
		t.Errorf("a new one lives %d s", n)
	}
	if n := life(at(aged("50 minutes"), "upload.url")); n > 600 || n < 500 {
		t.Errorf("after 50 minutes it lives %d s more", n)
	}
	if job := aged("61 minutes"); job["upload"] != nil || job["state"] != "waiting_for_upload" {
		t.Errorf("after its hour: %v", job)
	}
	id = s.uploaded(nil)
	o := order[contract.PrepareOrder](s, "light-1", s.dispatch(id), "b1")
	for _, a := range []contract.Address{o.Read, o.WriteSound, o.WriteTrack} {
		if n := life(a.URL); n != 1800 {
			t.Errorf("a worker's address lives %d s", n)
		}
	}
}

func TestWhatAWorkerIsRefused(t *testing.T) {
	s := newStage(t)
	id := s.uploaded(nil)
	dispatch := s.dispatch(id)
	start := func(node, dispatch string) contract.Start {
		return contract.Start{Dispatch: dispatch, Key: uuid.NewString(), Node: node, Build: "b1"}
	}
	o := order[contract.PrepareOrder](s, "light-1", dispatch, "b1")
	of := "/attempts/" + o.Attempt
	progress := contract.Progress{N: 1, At: now(), Stage: "decode"}
	for _, c := range []struct {
		name, key, path string
		body            any
		status          int
		code            string
	}{
		{"no key", "", "/start", start("light-1", dispatch), 401, "unauthorized"},
		{"a caller's key", "app-key", "/start", start("light-1", dispatch), 401, "unauthorized"},
		{"in another's name", "cpu-1-key", "/start", start("light-1", dispatch), 403, "forbidden"},
		{"no such Dispatch", "light-1-key", "/start", start("light-1", uuid.NewString()), 400, "bad_request"}, // not a uuidv7
		{"no such Dispatch of ours", "light-1-key", "/start", start("light-1", "019b4a10-7c00-7a14-8000-000000000014"), 404, "unknown_dispatch"},
		{"another node's Attempt", "cpu-1-key", of + "/progress", progress, 404, "unknown_attempt"},
		{"its result", "cpu-1-key", of + "/result", map[string]any{}, 404, "unknown_attempt"},
		{"its failure", "cpu-1-key", of + "/failure", contract.Failure{At: now(), Code: "internal"}, 404, "unknown_attempt"},
		{"no id", "light-1-key", "/attempts/7/progress", progress, 404, "unknown_attempt"},
		{"a result that is none", "light-1-key", of + "/result", map[string]any{"at": now()}, 400, "bad_request"},
		{"no JSON", "light-1-key", of + "/progress", "{", 400, "bad_request"},
	} {
		code, b, _ := s.send("POST", "http://"+s.p.internal+"/node/v1"+c.path, c.key, c.body, nil)
		r, err := contract.Read[contract.Refusal](b)
		if err != nil || code != c.status || r.Error.Code != c.code || r.Error.Retryable {
			t.Errorf("%s: %d %s (%v)", c.name, code, b, err)
		}
	}
	wanted := func(want bool) {
		t.Helper()
		progress.N++
		if st, err := contract.Read[contract.Standing](s.report(200, "light-1", of+"/progress", progress)); err != nil || st.Wanted != want {
			t.Errorf("%+v, %v", st, err)
		}
	}
	wanted(true)
	s.job(200, "POST", "/v1/jobs/"+id+"/cancel", nil, nil)
	wanted(false)
	s.report(200, "light-1", of+"/failure", contract.Failure{At: now(), Code: "cancelled", Detail: "a\x00b"})
	s.report(409, "light-1", of+"/result", contract.PrepareResult{At: now(), SoundHash: strings.Repeat("a", 64), Duration: 1, Decoder: "x", Warnings: []string{}})
	if u := order[contract.Unwanted](s, "light-1", dispatch, "b1"); u.Step != "none" {
		t.Errorf("%+v", u)
	}
	if code, _, _ := s.send("POST", "http://"+s.p.public+"/node/v1/start", "light-1-key", start("light-1", dispatch), nil); code != 404 {
		t.Errorf("the public side answers workers: %d", code)
	}
}

// follow reads a stream until it ends, and says the states it brought.
func (s *stage) follow(ctx context.Context, id string) <-chan string {
	s.Helper()
	r, err := http.NewRequestWithContext(ctx, "GET", "http://"+s.p.internal+"/v1/jobs/"+id+"/events", nil)
	if err != nil {
		s.Fatal(err)
	}
	r.Header.Set("Authorization", "Bearer app-key")
	a, err := http.DefaultClient.Do(r) //nolint:bodyclose // closed below, when the stream has ended
	if err != nil || a.StatusCode != 200 || a.Header.Get("Content-Type") != "text/event-stream" {
		s.Fatalf("%+v, %v", a, err)
	}
	states := make(chan string, 20)
	go func() {
		defer close(states)
		defer func() { _ = a.Body.Close() }()
		for lines := bufio.NewScanner(a.Body); lines.Scan(); {
			if data, ok := strings.CutPrefix(lines.Text(), "data: "); ok {
				var job map[string]any
				if json.Unmarshal([]byte(data), &job) != nil || s.contract.Components.Schemas["Job"].Value.VisitJSON(job) != nil {
					states <- "breaks the contract: " + data
					continue
				}
				states <- job["state"].(string)
			}
		}
	}()
	return states
}

// The body of a request does not come, because the line or a machine is slow. Nothing is wrong with the request: a caller
// that heard bad_request, not retryable, would give up a good job.
func TestARequestThatDoesNotArriveWhole(t *testing.T) {
	was := reading
	reading = 500 * time.Millisecond
	defer func() { reading = was }()
	s := newStage(t)
	for _, ends := range []bool{false, true} { // it only stops coming; or the line is closed in the middle
		c, err := new(net.Dialer).DialContext(t.Context(), "tcp", s.p.public)
		if err != nil {
			t.Fatal(err)
		}
		if _, err := io.WriteString(c, "POST /v1/jobs HTTP/1.1\r\nHost: x\r\nAuthorization: Bearer app-key\r\nIdempotency-Key: 1\r\n"+
			"Content-Type: application/json\r\nContent-Length: 100\r\n\r\n{\"mode\":"); err != nil {
			t.Fatal(err)
		}
		if ends {
			if err := c.(*net.TCPConn).CloseWrite(); err != nil {
				t.Fatal(err)
			}
		}
		a, err := http.ReadResponse(bufio.NewReader(c), nil)
		if err != nil {
			t.Fatalf("no answer: %v", err)
		}
		b, _ := io.ReadAll(a.Body)
		_, _ = a.Body.Close(), c.Close()
		if a.StatusCode != 408 || !strings.Contains(string(b), `"request_incomplete"`) || !strings.Contains(string(b), `"retryable":true`) {
			t.Errorf("closed %v: %d %s", ends, a.StatusCode, b)
		}
	}
	s.job(201, "POST", "/v1/jobs", request(nil), http.Header{"Idempotency-Key": {"1"}}) // and sent again it is taken

	// Wrongly sent is another thing: the same again would be refused for ever.
	c, err := new(net.Dialer).DialContext(t.Context(), "tcp", s.p.public)
	if err != nil {
		t.Fatal(err)
	}
	defer func() { _ = c.Close() }()
	if _, err := io.WriteString(c, "POST /v1/jobs HTTP/1.1\r\nHost: x\r\nAuthorization: Bearer app-key\r\nIdempotency-Key: 2\r\n"+
		"Content-Type: application/json\r\nTransfer-Encoding: chunked\r\n\r\nno length\r\n"); err != nil {
		t.Fatal(err)
	}
	a, err := http.ReadResponse(bufio.NewReader(c), nil)
	if err != nil {
		t.Fatal(err)
	}
	defer func() { _ = a.Body.Close() }()
	if b, _ := io.ReadAll(a.Body); a.StatusCode != 400 || !strings.Contains(string(b), `"retryable":false`) {
		t.Errorf("a broken encoding: %d %s", a.StatusCode, b)
	}
}

func TestFollowingAJob(t *testing.T) {
	was := reading
	reading = time.Second
	defer func() { reading = was }()
	s := newStage(t)
	id := s.job(201, "POST", "/v1/jobs", request(nil), anyKey())["id"].(string)
	states := s.follow(t.Context(), id)
	next := func(want string) {
		t.Helper()
		select {
		case got, open := <-states:
			if got != want || open != (want != "") {
				t.Fatalf("%q, want %q", got, want)
			}
		case <-time.After(2 * time.Minute):
			t.Fatalf("%q did not come", want)
		}
	}
	next("waiting_for_upload")
	time.Sleep(2 * reading) // Go's server lifts its limit for reading a request once it is read: a stream may outlast it
	s.job(200, "POST", "/v1/jobs/"+id+"/cancel", nil, nil)
	next("cancelled")
	next("") // it ends by itself

	begin := time.Now()
	if code, b, _ := s.send("HEAD", "http://"+s.p.internal+"/v1/jobs/"+id+"/events", "app-key", nil, nil); code != 200 || len(b) != 0 {
		t.Errorf("only the head: %d %s", code, b)
	}
	open := s.job(201, "POST", "/v1/jobs", request(nil), anyKey())["id"].(string)
	if code, _, _ := s.send("HEAD", "http://"+s.p.internal+"/v1/jobs/"+open+"/events", "app-key", nil, nil); code != 200 || time.Since(begin) > time.Minute {
		t.Errorf("only the head of one that goes on: %d after %v", code, time.Since(begin))
	}

	states = s.follow(t.Context(), open)
	next("waiting_for_upload")
	begin = time.Now()
	s.p.stop()
	next("") // it does not keep the program from ending
	if took := time.Since(begin); took > 4*time.Second {
		t.Logf("SLOW: stopping took %v, usually under 4 s", took) // that no request was cut off is judged below
	}
	s.p.mu.Lock()
	defer s.p.mu.Unlock()
	for _, l := range s.p.log {
		if l["msg"] == "requests cut off: they did not finish in time" {
			t.Error("the stream was cut off")
		}
	}
}
