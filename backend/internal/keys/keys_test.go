package keys

import (
	"crypto/sha256"
	"errors"
	"fmt"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func line(name, key string) string { return fmt.Sprintf("%s %x\n", name, sha256.Sum256([]byte(key))) }

func TestWho(t *testing.T) {
	path := filepath.Join(t.TempDir(), "keys")
	list := List(path)
	write := func(s string) {
		t.Helper()
		if err := os.WriteFile(path, []byte(s), 0o600); err != nil {
			t.Fatal(err)
		}
	}
	who := func(header string) (string, error) {
		r := httptest.NewRequest("GET", "/", nil)
		if header != "" {
			r.Header.Set("Authorization", header)
		}
		return list.Who(r)
	}
	if _, err := who("Bearer one"); err == nil || errors.Is(err, ErrUnknown) || list.Check() == nil {
		t.Errorf("without a list: %v", err) // our fault, not the caller's
	}
	write("# who may call\n\n" + line("app", "one") + "  " + line("app", "two") + line("other", "three"))
	if err := list.Check(); err != nil {
		t.Error(err)
	}
	for header, want := range map[string]string{"Bearer one": "app", "bearer two": "app", "Bearer three": "other", // two keys while one is replaced
		"": "", "Bearer": "", "Bearer ": "", "Bearer four": "", "Bearer One": "", "Bearer one ": "", "Basic one": "", "one": "",
		"Bearer " + strings.Fields(line("app", "one"))[1]: ""} { // the hash is no key
		if got, err := who(header); got != want || (want == "") != errors.Is(err, ErrUnknown) {
			t.Errorf("%q: %q, %v", header, got, err)
		}
	}
	write(line("other", "three"))
	if got, err := who("Bearer one"); !errors.Is(err, ErrUnknown) {
		t.Errorf("a key that was taken out: %q, %v", got, err)
	}
	for _, wrong := range []string{"", "app pq_live_a-key-by-mistake\n", line("a pp", "x"), "app\n", "app 00ff\n"} {
		write(wrong)
		if err := list.Check(); err == nil || strings.Contains(err.Error(), "by-mistake") {
			t.Errorf("%q: %v", wrong, err)
		}
		// Our fault, and never "unknown": a worker that hears that gives back the runs it is handed, and tries are few.
		if _, err := who("Bearer one"); err == nil || errors.Is(err, ErrUnknown) {
			t.Errorf("%q: %v", wrong, err)
		}
	}
}
