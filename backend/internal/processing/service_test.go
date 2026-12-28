package processing

import (
	"bytes"
	"context"
	"encoding/base64"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/prometheus/client_golang/prometheus"

	"projectq/backend/internal/config"
	"projectq/backend/internal/db"
	"projectq/backend/internal/dbtest"
	"projectq/backend/internal/logging"
	"projectq/backend/internal/processing/internal/jobs"
	"projectq/backend/internal/store"
	"projectq/backend/internal/store/storetest"
)

// connect makes a Service on a database that is away: these tests are about Hatchet.
func connect(t *testing.T, h config.Hatchet, sdkLog io.Writer) (*Service, error) {
	t.Helper()
	pool, err := db.Open(t.Context(), "postgres://u@127.0.0.1:1/x", func() (string, error) { return "", nil }, db.Limits{})
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(pool.Close)
	return New(pool, store.New(config.Storage{}), config.Processing{}, h, sdkLog, logging.Discard(), prometheus.NewRegistry())
}

func secret(t *testing.T, value string) config.SecretFile {
	t.Helper()
	p := filepath.Join(t.TempDir(), "secret")
	if err := os.WriteFile(p, []byte(value), 0o600); err != nil {
		t.Fatal(err)
	}
	return config.SecretFile(p)
}

// Against the dev Hatchet, with the token the dev setup made for the backend.
func TestCheckHatchet(t *testing.T) {
	file := os.Getenv("TEST_HATCHET_TOKEN_FILE")
	if file == "" {
		t.Fatal("this test needs the local setup: run `make up`, then `make check`")
	}
	s, err := connect(t, config.Hatchet{Token: config.SecretFile(file)}, os.Stderr)
	if err != nil {
		t.Fatal(err)
	}
	ctx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
	defer cancel()
	checks := map[string]func(*Service, context.Context) error{"the engine": (*Service).CheckHatchetEngine, "the API": (*Service).CheckHatchetAPI}
	for name, check := range checks {
		if err := check(s, ctx); err != nil {
			t.Errorf("%s: %v", name, err)
		}
	}

	// The same addresses with a signature that is not Hatchet's: both of its servers must refuse it.
	b, err := os.ReadFile(file)
	if err != nil {
		t.Fatal(err)
	}
	parts := strings.Split(strings.TrimSpace(string(b)), ".")
	parts[2] = strings.Repeat("A", len(parts[2]))
	s, err = connect(t, config.Hatchet{Token: secret(t, strings.Join(parts, "."))}, os.Stderr)
	if err != nil {
		t.Fatal(err)
	}
	for name, check := range checks {
		if err := check(s, ctx); err == nil || strings.Contains(err.Error(), parts[1]) {
			t.Errorf("%s with a forged token: %v", name, err)
		}
	}
}

func TestCheckHatchetWhenItIsAway(t *testing.T) {
	var log bytes.Buffer
	s, err := connect(t, config.Hatchet{Token: token(t, "127.0.0.1:1", "127.0.0.1:1", time.Now().Add(time.Hour))}, &log) // starting must work without Hatchet
	if err != nil {
		t.Fatal(err)
	}
	for name, check := range map[string]func(context.Context) error{"the engine": s.CheckHatchetEngine, "the API": s.CheckHatchetAPI} {
		ctx, cancel := context.WithTimeout(t.Context(), time.Second)
		if check(ctx) == nil {
			t.Errorf("%s is not there, and its check passed", name)
		}
		cancel()
	}
}

// token is one that nobody signed, for a Hatchet at these addresses.
func token(t *testing.T, grpc, rest string, expires time.Time) config.SecretFile {
	claims := fmt.Sprintf(`{"sub":"707d0855-80ab-4e1f-a156-f1c4546cbf52","server_url":"http://%s","grpc_broadcast_address":"%s","exp":%d}`, rest, grpc, expires.Unix())
	return secret(t, "e30."+base64.RawURLEncoding.EncodeToString([]byte(claims))+".c2ln")
}

// The token goes over the connection to Hatchet: with TLS on, nothing may be sent in the clear.
func TestTLSIsUsedWhenItIsOn(t *testing.T) {
	for _, tls := range []bool{true, false} {
		l, err := new(net.ListenConfig).Listen(t.Context(), "tcp", "127.0.0.1:0")
		if err != nil {
			t.Fatal(err)
		}
		first := make(chan byte, 1)
		go func() {
			c, err := l.Accept()
			if err != nil {
				return
			}
			b := make([]byte, 1)
			_, _ = c.Read(b)
			first <- b[0]
			_ = c.Close()
		}()
		s, err := connect(t, config.Hatchet{Token: token(t, l.Addr().String(), "127.0.0.1:1", time.Now().Add(time.Hour)), TLS: tls}, io.Discard)
		if err != nil {
			t.Fatal(err)
		}
		ctx, cancel := context.WithTimeout(t.Context(), time.Second)
		_ = s.CheckHatchetEngine(ctx)
		cancel()
		if b := <-first; (b == 0x16) != tls { // 0x16 begins a TLS handshake
			t.Errorf("TLS %v: the first byte is %#x", tls, b)
		}
		_ = l.Close()
	}
}

// An expired token does not stop the program: /readyz says that Hatchet refuses it.
func TestAnExpiredTokenIsTaken(t *testing.T) {
	if _, err := connect(t, config.Hatchet{Token: token(t, "127.0.0.1:1", "127.0.0.1:1", time.Now().Add(-time.Hour))}, io.Discard); err != nil {
		t.Error(err)
	}
}

func TestNewRefusesASettingsFileOfTheSDK(t *testing.T) {
	good := token(t, "127.0.0.1:1", "127.0.0.1:1", time.Now().Add(time.Hour))
	t.Chdir(t.TempDir())
	if err := os.WriteFile("client.yaml", []byte("hostPort: elsewhere:1\n"), 0o600); err != nil {
		t.Fatal(err)
	}
	if _, err := connect(t, config.Hatchet{Token: good}, io.Discard); err == nil || !strings.Contains(err.Error(), "client.yaml") {
		t.Errorf("beside a client.yaml: %v", err)
	}
}

func TestNewRefusesWhatIsNoToken(t *testing.T) {
	for _, value := range []string{"", "hello", "a.b.c"} {
		if _, err := connect(t, config.Hatchet{Token: secret(t, value)}, os.Stderr); err == nil {
			t.Errorf("%q was taken", value)
		}
	}
}

// Only what can be made again may be removed. Uploads, Recognitions and caption files are kept (R25).
func TestStorageRemovesOnlyTheNormalisedCopies(t *testing.T) {
	removed := map[string]int32{}
	for _, r := range StorageRules() {
		if r.Removed != 0 {
			removed[r.Prefix] = r.Removed
		}
	}
	if len(removed) != 1 || removed[jobs.Sounds] != jobs.SoundDays {
		t.Errorf("removed after so many days: %v", removed)
	}
}

// Creating twice is safe (docs/api.md, rule 1), also when what is accepted has changed in between: a request that is
// repeated gets its job, and not a refusal.
func TestARepeatedRequestGetsItsJobWhateverIsAcceptedByNow(t *testing.T) {
	pool, files := dbtest.New(t), store.New(storetest.New(t).Settings)
	accepting := func(largest int64) *Service {
		t.Helper()
		s, err := New(pool, files, config.Processing{Longest: time.Hour, Largest: largest},
			config.Hatchet{Token: token(t, "127.0.0.1:1", "127.0.0.1:1", time.Now().Add(time.Hour))}, io.Discard, logging.Discard(), prometheus.NewRegistry())
		if err != nil {
			t.Fatal(err)
		}
		return s
	}
	r := Request{Product: "app", IdempotencyKey: "1", Mode: "cpu", Priority: Normal, File: &File{Bytes: 100, Type: "audio/mp4"}}
	first, made, err := accepting(100).Create(t.Context(), r)
	if err != nil || !made {
		t.Fatal(made, err)
	}
	less := accepting(99)
	if again, made, err := less.Create(t.Context(), r); err != nil || made || again.ID != first.ID {
		t.Errorf("the same request: %v, %v, %v", again.ID, made, err)
	}
	r.IdempotencyKey = "2"
	if _, _, err := less.Create(t.Context(), r); !errors.Is(err, ErrTooBig) {
		t.Errorf("a new one: %v", err)
	}
}

// The renderer writes the same names and credits into every caption file: these examples come from it.
func TestTheSourcesAreNamedAsTheRendererNamesThem(t *testing.T) {
	if !enabled(sources.Main) {
		t.Errorf("the main Source %s is not enabled", sources.Main)
	}
	files, err := filepath.Glob("../../../packages/contracts/examples/captions/good/*.json")
	if err != nil || len(files) == 0 {
		t.Fatal(files, err)
	}
	compared := 0
	for _, f := range files {
		b, err := os.ReadFile(f)
		if err != nil {
			t.Fatal(err)
		}
		var file struct{ Source Source }
		if err := json.Unmarshal(b, &file); err != nil {
			t.Fatal(err)
		}
		for _, s := range sources.Sources {
			if s.ID == file.Source.ID {
				compared++
				if s != file.Source {
					t.Errorf("%s: %+v, and here %+v", f, file.Source, s)
				}
			}
		}
	}
	if compared == 0 {
		t.Error("no example has a Source of ours")
	}
}
