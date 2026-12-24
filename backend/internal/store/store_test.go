package store

import (
	"context"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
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
	s := New(path, "dev")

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
			err := New(path, c.bucket).Check(context.Background())
			if err == nil || !strings.Contains(err.Error(), c.want) || strings.Contains(err.Error(), "0123456789abcdef") {
				t.Errorf("got %v, want %q", err, c.want)
			}
		})
	}
}
