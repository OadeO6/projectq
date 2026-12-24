package processing

import (
	"bytes"
	"context"
	"encoding/base64"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"projectq/backend/internal/config"
)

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
	s, err := New(config.Hatchet{Token: config.SecretFile(file)}, os.Stderr)
	if err != nil {
		t.Fatal(err)
	}
	ctx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
	defer cancel()
	if err := s.CheckHatchet(ctx); err != nil {
		t.Error(err)
	}

	// The same addresses with a signature that is not Hatchet's: both of its servers must say so.
	b, err := os.ReadFile(file)
	if err != nil {
		t.Fatal(err)
	}
	parts := strings.Split(strings.TrimSpace(string(b)), ".")
	parts[2] = strings.Repeat("A", len(parts[2]))
	s, err = New(config.Hatchet{Token: secret(t, strings.Join(parts, "."))}, os.Stderr)
	if err != nil {
		t.Fatal(err)
	}
	err = s.CheckHatchet(ctx)
	if err == nil || !strings.Contains(err.Error(), "the engine (gRPC)") || !strings.Contains(err.Error(), "the API (REST)") {
		t.Errorf("with a forged token: %v", err)
	}
	if err != nil && strings.Contains(err.Error(), parts[1]) {
		t.Error("the error holds the token")
	}
}

func TestCheckHatchetWhenItIsAway(t *testing.T) {
	var log bytes.Buffer
	claims := fmt.Sprintf(`{"sub":"707d0855-80ab-4e1f-a156-f1c4546cbf52","server_url":"http://127.0.0.1:1","grpc_broadcast_address":"127.0.0.1:1","exp":%d}`, time.Now().Add(time.Hour).Unix())
	token := "e30." + base64.RawURLEncoding.EncodeToString([]byte(claims)) + ".c2ln"
	s, err := New(config.Hatchet{Token: secret(t, token)}, &log) // starting must work without Hatchet
	if err != nil {
		t.Fatal(err)
	}
	ctx, cancel := context.WithTimeout(context.Background(), time.Second)
	defer cancel()
	if err := s.CheckHatchet(ctx); err == nil {
		t.Error("nobody is there, and the check passed")
	}
}

func TestNewRefusesWhatIsNoToken(t *testing.T) {
	for _, value := range []string{"", "hello", "a.b.c"} {
		if _, err := New(config.Hatchet{Token: secret(t, value)}, os.Stderr); err == nil {
			t.Errorf("%q was taken", value)
		}
	}
}
