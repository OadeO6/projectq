package dispatch

import (
	"context"
	"encoding/base64"
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"testing"
	"time"

	"projectq/backend/internal/config"
)

func TestStartKeepsToItsContext(t *testing.T) {
	claims := fmt.Sprintf(`{"sub":"707d0855-80ab-4e1f-a156-f1c4546cbf52","server_url":"http://127.0.0.1:1","grpc_broadcast_address":"127.0.0.1:1","exp":%d}`, time.Now().Add(time.Hour).Unix())
	file := filepath.Join(t.TempDir(), "token")
	if err := os.WriteFile(file, []byte("e30."+base64.RawURLEncoding.EncodeToString([]byte(claims))+".c2ln"), 0o600); err != nil {
		t.Fatal(err)
	}
	c, err := Connect(config.Hatchet{Token: config.SecretFile(file)}, io.Discard)
	if err != nil {
		t.Fatal(err)
	}
	ctx, cancel := context.WithTimeout(t.Context(), 200*time.Millisecond)
	defer cancel()
	start := time.Now()
	if _, err := c.Start(ctx, "x", map[string]string{}, 2); !errors.Is(err, context.DeadlineExceeded) || time.Since(start) > 2*time.Second {
		t.Errorf("%v after %v", err, time.Since(start))
	}
}
