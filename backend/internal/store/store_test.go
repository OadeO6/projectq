package store

import (
	"context"
	"maps"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/aws/aws-sdk-go-v2/aws"
	"github.com/aws/aws-sdk-go-v2/service/s3/types"

	"projectq/backend/internal/config"
)

// bucket answers like R2 to a HEAD of the bucket: 200 to the key that counts now, 403 to any other.
func bucket(t *testing.T, key *string) *httptest.Server {
	s := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		switch {
		case r.Method != http.MethodHead || !strings.HasPrefix(r.URL.Path, "/dev"):
			w.WriteHeader(http.StatusNotFound)
		case !strings.Contains(r.Header.Get("Authorization"), "Credential="+*key+"/"):
			w.WriteHeader(http.StatusForbidden)
		}
	}))
	t.Cleanup(s.Close)
	return s
}

func answering(t *testing.T, status int) string {
	s := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) { w.WriteHeader(status) }))
	t.Cleanup(s.Close)
	return s.URL
}

func credentialsFile(endpoint, key string) []byte {
	return []byte("# comment = ignored\nR2_ENDPOINT=\"" + endpoint + "\"\nexport R2_ACCESS_KEY_ID=" + key + "\nR2_SECRET_ACCESS_KEY='the-secret'\nOTHER=x\n")
}

// The owner rotates the credentials (R33). Their file may be written in place or replaced by a new one; both count at
// the next use.
func TestCheckFollowsARotation(t *testing.T) {
	now := "key-1"
	srv := bucket(t, &now)
	path := filepath.Join(t.TempDir(), "r2")
	s := New(config.Storage{CredentialsFile: path, Bucket: "dev"})

	rotate := map[string]func(b []byte) error{
		"written in place": func(b []byte) error { return os.WriteFile(path, b, 0o600) },
		"replaced, with the same size and time": func(b []byte) error {
			was, err := os.Stat(path)
			if err != nil {
				return err
			}
			if err := os.WriteFile(path+".new", b, 0o600); err != nil {
				return err
			}
			if err := os.Chtimes(path+".new", was.ModTime(), was.ModTime()); err != nil {
				return err
			}
			return os.Rename(path+".new", path)
		},
	}
	if err := s.Check(context.Background()); err == nil || !strings.Contains(err.Error(), "no such file") {
		t.Errorf("without a file: %v", err)
	}
	if err := os.WriteFile(path, credentialsFile(srv.URL, "key-1"), 0o600); err != nil {
		t.Fatal(err)
	}
	if err := s.Check(context.Background()); err != nil {
		t.Fatal(err)
	}
	for name, write := range rotate {
		t.Run(name, func(t *testing.T) {
			old := now
			now = "key-" + string(rune(old[4]+1)) // same length: only the content differs
			err := s.Check(context.Background())
			if err == nil || !strings.Contains(err.Error(), "refuses the key") || strings.Contains(err.Error(), old) || strings.Contains(err.Error(), "the-secret") {
				t.Errorf("with the old key: %v", err)
			}
			time.Sleep(10 * time.Millisecond)                                            // a file's time has the clock's tick
			if err := write([]byte("R2_ENDPOINT=" + srv.URL + "\nR2_ACC")); err != nil { // caught while it is being written
				t.Fatal(err)
			}
			if err := s.Check(context.Background()); err == nil {
				t.Error("half a file passed")
			}
			if err := write(credentialsFile(srv.URL, now)); err != nil {
				t.Fatal(err)
			}
			if err := s.Check(context.Background()); err != nil {
				t.Errorf("with the new key: %v", err)
			}
		})
	}
}

func TestCheckSaysWhatIsWrong(t *testing.T) {
	key := "key-1"
	srv := bucket(t, &key)
	path := filepath.Join(t.TempDir(), "r2")
	for _, c := range []struct{ name, bucket, file, want string }{
		{"no such bucket", "other", string(credentialsFile(srv.URL, key)), "no bucket other"},
		{"half a file", "dev", "R2_ENDPOINT=" + srv.URL + "\nR2_ACCESS_KEY_ID=key-1\n", "has no R2_SECRET_ACCESS_KEY"},
		{"nobody there", "dev", string(credentialsFile("http://127.0.0.1:1", key)), "connection refused"},
		{"a key it does not know", "dev", string(credentialsFile(answering(t, 401), key)), "refuses the key"},
		{"a key of the wrong form", "dev", string(credentialsFile(answering(t, 400), key)), "refuses the key"},
		{"trouble at R2", "dev", string(credentialsFile(answering(t, 503), key)), "503"},
		{"a secret on the wrong line", "dev", string(credentialsFile("0123456789abcdef", key)), "is not an address"},
	} {
		t.Run(c.name, func(t *testing.T) {
			if err := os.WriteFile(path, []byte(c.file), 0o600); err != nil {
				t.Fatal(err)
			}
			err := New(config.Storage{CredentialsFile: path, Bucket: c.bucket}).Check(context.Background())
			if err == nil || !strings.Contains(err.Error(), c.want) || strings.Contains(err.Error(), "0123456789abcdef") {
				t.Errorf("got %v, want %q", err, c.want)
			}
		})
	}
}

func TestAddresses(t *testing.T) {
	path := filepath.Join(t.TempDir(), "r2")
	if err := os.WriteFile(path, credentialsFile("https://r2.example.com", "key-1"), 0o600); err != nil {
		t.Fatal(err)
	}
	s := New(config.Storage{CredentialsFile: path, Bucket: "dev"})
	in, err := s.Writing(t.Context(), "uploads/7", About{Type: "audio/mp4", Bytes: 10}, time.Hour)
	if err != nil {
		t.Fatal(err)
	}
	// Size and type are part of the signature, and nothing else is: a checksum of the empty body, which the SDK would add,
	// refuses every real file.
	if !strings.HasPrefix(in.URL, "https://r2.example.com/dev/uploads/7?") || !strings.Contains(in.URL, "X-Amz-SignedHeaders=content-length%3Bcontent-type%3Bhost") ||
		!strings.Contains(in.URL, "X-Amz-Expires=3600") || strings.Contains(strings.ToLower(in.URL), "checksum") || strings.Contains(in.URL, "the-secret") {
		t.Error(in.URL)
	}
	if len(in.Headers) != 1 || in.Headers["content-type"] != "audio/mp4" {
		t.Errorf("headers: %v", in.Headers)
	}
	if left := time.Until(in.Expires); left > time.Hour || left < 59*time.Minute {
		t.Errorf("expires in %v", left)
	}
	if at, err := s.Open(t.Context(), "captions/7.json", time.Minute); err != nil || !strings.Contains(at, "/dev/captions/7.json?") {
		t.Errorf("%s, %v", at, err)
	}
	same, err := s.Reading(t.Context(), "uploads/7", `"abc"`, time.Minute)
	if err != nil || same.Headers["if-match"] != `"abc"` || len(same.Headers) != 1 || !strings.Contains(same.URL, "X-Amz-SignedHeaders=host%3Bif-match") {
		t.Errorf("one content only: %+v, %v", same, err)
	}
	cdn := New(config.Storage{Public: "https://files.example.com/"})
	if at, err := cdn.Open(t.Context(), "captions/7.json", time.Minute); err != nil || at != "https://files.example.com/captions/7.json" {
		t.Errorf("behind a CDN: %s, %v", at, err)
	}
	if _, err := New(config.Storage{CredentialsFile: path + "x"}).Reading(t.Context(), "x", "", time.Minute); err == nil {
		t.Error("signed without credentials")
	}
}

// days are after how many days files are removed or moved to the cheaper class, by the prefix of their keys.
func days(rules []types.LifecycleRule) (removed, cheaper map[string]int32) {
	removed, cheaper = map[string]int32{}, map[string]int32{}
	for _, r := range rules {
		prefix := "" // every file
		if r.Filter != nil {
			prefix = aws.ToString(r.Filter.Prefix)
		}
		if r.Expiration != nil {
			removed[prefix] = aws.ToInt32(r.Expiration.Days)
		}
		for _, to := range r.Transitions {
			cheaper[prefix] = aws.ToInt32(to.Days)
		}
	}
	return removed, cheaper
}

var (
	someRules   = []Rule{{Prefix: "test-rules/a/", Removed: 3}, {Prefix: "test-rules/b/", Cheaper: 40}}
	someRemoved = map[string]int32{"test-rules/a/": 3}
	someCheaper = map[string]int32{"test-rules/b/": 40}
)

// A prefix that is lost on the way would have storage remove every file that we keep.
func TestARuleIsForItsPrefixOnly(t *testing.T) {
	if removed, cheaper := days(lifecycle(someRules)); !maps.Equal(removed, someRemoved) || !maps.Equal(cheaper, someCheaper) {
		t.Errorf("removed after %v, cheaper after %v", removed, cheaper)
	}
	if err := New(config.Storage{}).SetRules(t.Context(), []Rule{{Removed: 7}}); err == nil || !strings.Contains(err.Error(), "without a prefix") {
		t.Errorf("a rule for every file: %v", err)
	}
}
