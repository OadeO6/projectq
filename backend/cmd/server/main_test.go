package main

import (
	"bufio"
	"context"
	"encoding/base64"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"projectq/backend/internal/health"
	"projectq/backend/internal/logging"
)

// The whole program with everything it depends on away: it starts, says so, and stops cleanly when told to.
func TestServeWithoutItsDependencies(t *testing.T) {
	dir := t.TempDir()
	file := func(name, content string) string {
		p := filepath.Join(dir, name)
		if err := os.WriteFile(p, []byte(content), 0o600); err != nil {
			t.Fatal(err)
		}
		return p
	}
	claims := fmt.Sprintf(`{"sub":"707d0855-80ab-4e1f-a156-f1c4546cbf52","server_url":"http://127.0.0.1:1","grpc_broadcast_address":"127.0.0.1:1","exp":%d}`, time.Now().Add(time.Hour).Unix())
	environ := []string{
		"LISTEN_PUBLIC=127.0.0.1:0", "LISTEN_INTERNAL=127.0.0.1:0",
		"DATABASE_ADDRESS=127.0.0.1:1", "DATABASE_NAME=x", "DATABASE_USER=x", "DATABASE_PASSWORD_FILE=" + file("pw", "db-secret"),
		"HATCHET_TOKEN_FILE=" + file("token", "e30."+base64.RawURLEncoding.EncodeToString([]byte(claims))+".c2ln"), "HATCHET_TLS=false",
		"STORAGE_CREDENTIALS_FILE=" + file("r2", "R2_ENDPOINT=http://127.0.0.1:1\nR2_ACCESS_KEY_ID=k\nR2_SECRET_ACCESS_KEY=r2-secret\n"), "STORAGE_BUCKET=b",
	}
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
	code, body := get(t, at["internal"]+"/readyz")
	var rep health.Report
	if err := json.Unmarshal([]byte(body), &rep); err != nil || code != 503 || len(rep.Checks) != 3 {
		t.Errorf("/readyz: %d %s (%v)", code, body, err)
	}
	for _, c := range rep.Checks {
		if c.OK || c.Error == "" {
			t.Errorf("%+v", c)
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
	if !strings.Contains(all, `"msg":"stopped"`) || strings.Contains(all, "secret") {
		t.Errorf("no clean end, or a secret in it:\n%s", all)
	}
	for _, l := range strings.Split(strings.TrimSpace(all), "\n") {
		if !json.Valid([]byte(l)) {
			t.Errorf("not a JSON line: %s", l)
		}
	}
}

func TestRunRefuses(t *testing.T) {
	if err := run(context.Background(), nil, nil, logging.Discard(), io.Discard); err == nil || !strings.Contains(err.Error(), "LISTEN_PUBLIC") {
		t.Errorf("without settings: %v", err)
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
