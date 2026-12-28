package store

import (
	"context"
	"flag"
	"io"
	"net/http"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/aws/aws-sdk-go-v2/service/s3"
	"github.com/aws/aws-sdk-go-v2/service/s3/types"
	"github.com/google/uuid"

	"projectq/backend/internal/config"
)

var r2 = flag.Bool("r2", false, "ask the real bucket projectq-dev, with the owner's credentials: a few requests, no cost worth naming")

// What we build on, asked of R2 itself: go test ./internal/store -run TestR2 -r2 -v
func TestR2(t *testing.T) {
	if !*r2 {
		t.Skip("asks the real R2: -r2")
	}
	home, err := os.UserHomeDir()
	if err != nil {
		t.Fatal(err)
	}
	s := New(config.Storage{CredentialsFile: filepath.Join(home, ".env.r2"), Bucket: "projectq-dev"})
	ctx, key := t.Context(), "work/test-"+uuid.NewString() // work/ is emptied by the bucket's own rule
	address := func(a Address, err error) Address {
		t.Helper()
		if err != nil {
			t.Fatal(err)
		}
		return a
	}
	if none, err := s.Look(ctx, key); err != nil || none != nil {
		t.Fatalf("before anything is written: %+v, %v", none, err)
	}

	exact := address(s.Writing(ctx, key, About{Type: "audio/mp4", Bytes: 10}, time.Minute))
	for _, c := range []struct {
		name, kind, body string
		want             int
	}{
		{"another type", "audio/mpeg", "0123456789", 403},
		{"no type", "", "0123456789", 403},
		{"more", "audio/mp4", "0123456789a", 403},
		{"less", "audio/mp4", "012345678", 403},
		{"what was signed", "audio/mp4", "0123456789", 200},
		{"once more", "audio/mp4", "9876543210", 200}, // an answer that was lost must not become an error
	} {
		if got := send(t, "PUT", exact.URL, c.body, map[string]string{"content-type": c.kind}); got.status != c.want {
			t.Errorf("%s: %d %s, want %d", c.name, got.status, got.body, c.want)
		}
	}
	if there, err := s.Look(ctx, key); err != nil || there == nil || there.Bytes != 10 || there.Type != "audio/mp4" {
		t.Errorf("stored: %+v, %v", there, err)
	}
	if got := send(t, "GET", exact.URL, "", nil); got.status != 403 {
		t.Errorf("an address for writing reads: %d", got.status)
	}

	read := address(s.Reading(ctx, key, "", time.Minute))
	if got := send(t, "GET", read.URL, "", nil); got.status != 200 || got.body != "9876543210" {
		t.Errorf("reading: %d %q", got.status, got.body)
	}
	if got := send(t, "PUT", read.URL, "x", nil); got.status != 403 {
		t.Errorf("an address for reading writes: %d", got.status)
	}
	if got := send(t, "GET", strings.Replace(read.URL, key, key+"x", 1), "", nil); got.status != 403 {
		t.Errorf("another file at the same signature: %d", got.status)
	}

	// The content we were told of, and no other: an upload may be written again within its hour.
	there, err := s.Look(ctx, key)
	if err != nil || there == nil || there.Tag == "" {
		t.Fatalf("%+v, %v", there, err)
	}
	same := address(s.Reading(ctx, key, there.Tag, time.Minute))
	if got := send(t, "GET", same.URL, "", same.Headers); got.status != 200 || got.body != "9876543210" {
		t.Errorf("the same content: %d %q", got.status, got.body)
	}
	if got := send(t, "GET", same.URL, "", nil); got.status != 403 {
		t.Errorf("without saying which content: %d", got.status)
	}
	if got := send(t, "PUT", exact.URL, "9876543210", map[string]string{"content-type": "audio/mp4"}); got.status != 200 {
		t.Errorf("the same file once more: %d", got.status)
	}
	if got := send(t, "GET", same.URL, "", same.Headers); got.status != 200 {
		t.Errorf("sent twice, the same content has another tag: %d", got.status)
	}
	if got := send(t, "PUT", exact.URL, "0000000000", map[string]string{"content-type": "audio/mp4"}); got.status != 200 {
		t.Errorf("another content of the same size: %d", got.status)
	}
	if got := send(t, "GET", same.URL, "", same.Headers); got.status != 412 {
		t.Errorf("a file that was replaced is read: %d %q", got.status, got.body)
	}

	open := address(s.Writing(ctx, key+"-open", About{}, time.Minute)) // a video's own sound: its type is known later
	if got := send(t, "PUT", open.URL, "any length", map[string]string{"content-type": "audio/ogg"}); got.status != 200 {
		t.Errorf("a type that was not signed: %d %s", got.status, got.body)
	}
	if there, err := s.Look(ctx, key+"-open"); err != nil || there == nil || there.Type != "audio/ogg" {
		t.Errorf("stored: %+v, %v", there, err)
	}

	captions := address(s.Writing(ctx, key+"-captions", About{Type: "application/json", Cache: "public, max-age=60"}, time.Minute))
	if got := send(t, "PUT", captions.URL, "{}", map[string]string{"content-type": "application/json"}); got.status != 403 {
		t.Errorf("without the Cache-Control that was signed: %d", got.status)
	}
	if got := send(t, "PUT", captions.URL, "{}", captions.Headers); got.status != 200 {
		t.Errorf("with exactly the headers given: %d %s", got.status, got.body)
	}
	if there, err := s.Look(ctx, key+"-captions"); err != nil || there == nil || there.Cache != "public, max-age=60" {
		t.Errorf("stored: %+v, %v", there, err)
	}

	if err := s.Put(ctx, key+"-own", About{Type: "application/gzip"}, []byte("ours")); err != nil {
		t.Error(err)
	}
	if there, err := s.Look(ctx, key+"-own"); err != nil || there == nil || there.Bytes != 4 || there.Type != "application/gzip" {
		t.Errorf("stored: %+v, %v", there, err)
	}

	// The bucket takes rules as we say them. It gets its own back: `server bucket` sets them, and they are not known here.
	c, err := s.s3()
	if err != nil {
		t.Fatal(err)
	}
	has := func() []types.LifecycleRule {
		t.Helper()
		set, err := c.GetBucketLifecycleConfiguration(ctx, &s3.GetBucketLifecycleConfigurationInput{Bucket: &s.bucket})
		if err != nil {
			t.Fatal(err)
		}
		return set.Rules
	}
	before := has()
	defer func() {
		if _, err := c.PutBucketLifecycleConfiguration(context.WithoutCancel(ctx), &s3.PutBucketLifecycleConfigurationInput{Bucket: &s.bucket,
			LifecycleConfiguration: &types.BucketLifecycleConfiguration{Rules: before}}); err != nil {
			t.Errorf("the bucket has the rules of a test now: server bucket. %v", err)
		}
	}()
	if err := s.SetRules(ctx, []Rule{{Prefix: "test-rules/a/", Removed: 3}, {Prefix: "test-rules/b/", Cheaper: 40}}); err != nil {
		t.Fatal(err)
	}
	removed, cheaper := map[string]int32{}, map[string]int32{}
	for _, r := range has() {
		if r.Expiration != nil && r.Expiration.Days != nil {
			removed[*r.Filter.Prefix] = *r.Expiration.Days
		}
		for _, to := range r.Transitions {
			cheaper[*r.Filter.Prefix] = *to.Days
		}
	}
	if len(removed) != 1 || removed["test-rules/a/"] != 3 || len(cheaper) != 1 || cheaper["test-rules/b/"] != 40 {
		t.Errorf("removed after %v, cheaper after %v", removed, cheaper)
	}

	short := address(s.Reading(ctx, key, "", time.Second))
	time.Sleep(3 * time.Second)
	if got := send(t, "GET", short.URL, "", nil); got.status != 403 {
		t.Errorf("after its time: %d", got.status)
	}
}

type answer struct {
	status int
	body   string
}

func send(t *testing.T, method, url, body string, headers map[string]string) answer {
	t.Helper()
	r, err := http.NewRequestWithContext(t.Context(), method, url, strings.NewReader(body))
	if err != nil {
		t.Fatal(err)
	}
	for name, value := range headers {
		if value != "" && !strings.EqualFold(name, "content-length") {
			r.Header.Set(name, value)
		}
	}
	a, err := http.DefaultClient.Do(r)
	if err != nil {
		t.Fatalf("%s: no answer", method) // not the error: it has the address in it
	}
	defer func() { _ = a.Body.Close() }()
	b, _ := io.ReadAll(a.Body)
	return answer{a.StatusCode, string(b)}
}
