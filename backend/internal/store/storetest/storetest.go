// Package storetest is a bucket in memory, for tests: it stores and gives back over HTTP, and can be away. It does not
// verify signatures, sizes or types: what R2 itself does with an address of ours is asked of R2 (store.TestR2).
package storetest

import (
	"crypto/sha256"
	"fmt"
	"io"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"sync"
	"testing"

	"projectq/backend/internal/config"
)

// Bucket is what is stored.
type Bucket struct {
	Settings config.Storage

	mu    sync.Mutex
	files map[string]File
	away  bool
	hangs chan struct{}
}

// File is one file, as it was written.
type File struct {
	Body   string
	Header http.Header
}

// New is an empty bucket.
func New(t *testing.T) *Bucket {
	t.Helper()
	b := &Bucket{files: map[string]File{}}
	s := httptest.NewServer(b)
	t.Cleanup(s.Close)
	path := filepath.Join(t.TempDir(), "r2")
	if err := os.WriteFile(path, []byte("R2_ENDPOINT="+s.URL+"\nR2_ACCESS_KEY_ID=k\nR2_SECRET_ACCESS_KEY=r2-secret\n"), 0o600); err != nil {
		t.Fatal(err)
	}
	b.Settings = config.Storage{CredentialsFile: path, Bucket: "b"}
	return b
}

// Away makes it answer nothing but 503, or stops that.
func (b *Bucket) Away(away bool) {
	b.mu.Lock()
	defer b.mu.Unlock()
	b.away = away
}

// Hang makes it take requests and never answer, until the returned function is called.
func (b *Bucket) Hang() (stop func()) {
	b.mu.Lock()
	defer b.mu.Unlock()
	b.hangs = make(chan struct{})
	return sync.OnceFunc(func() {
		b.mu.Lock()
		defer b.mu.Unlock()
		close(b.hangs)
		b.hangs = nil
	})
}

// Put stores a file.
func (b *Bucket) Put(key, kind, body string) {
	b.mu.Lock()
	defer b.mu.Unlock()
	b.files[key] = File{body, http.Header{"Content-Type": {kind}}}
}

// Keys are those that begin so.
func (b *Bucket) Keys(prefix string) (keys []string) {
	b.mu.Lock()
	defer b.mu.Unlock()
	for k := range b.files {
		if strings.HasPrefix(k, prefix) {
			keys = append(keys, k)
		}
	}
	return keys
}

// File is what is stored under a key.
func (b *Bucket) File(key string) File {
	b.mu.Lock()
	defer b.mu.Unlock()
	return b.files[key]
}

func tag(body string) string { return fmt.Sprintf(`"%x"`, sha256.Sum256([]byte(body))) }

func (b *Bucket) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	b.mu.Lock()
	hangs := b.hangs
	b.mu.Unlock()
	if hangs != nil {
		<-hangs
	}
	b.mu.Lock()
	defer b.mu.Unlock()
	key, ok := strings.CutPrefix(r.URL.Path, "/b/")
	signed := r.Header.Get("Authorization") != "" || r.URL.Query().Get("X-Amz-Signature") != ""
	switch {
	case b.away:
		w.WriteHeader(http.StatusServiceUnavailable)
	case !signed:
		w.WriteHeader(http.StatusForbidden)
	case !ok: // the bucket itself
	case r.Method == http.MethodPut:
		body, err := io.ReadAll(r.Body)
		if err != nil {
			return
		}
		b.files[key] = File{string(body), r.Header.Clone()}
	default:
		f, there := b.files[key]
		if !there {
			w.WriteHeader(http.StatusNotFound)
			return
		}
		if want := r.Header.Get("If-Match"); want != "" && want != tag(f.Body) {
			w.WriteHeader(http.StatusPreconditionFailed)
			return
		}
		w.Header().Set("ETag", tag(f.Body))
		for _, name := range []string{"Content-Type", "Cache-Control"} {
			if v := f.Header.Get(name); v != "" {
				w.Header().Set(name, v)
			}
		}
		w.Header().Set("Content-Length", strconv.Itoa(len(f.Body)))
		_, _ = io.WriteString(w, f.Body)
	}
}
