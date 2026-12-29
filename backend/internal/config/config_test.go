package config

import (
	"os"
	"path/filepath"
	"slices"
	"strings"
	"testing"
	"time"

	"github.com/google/go-cmp/cmp"
)

var full = []string{
	"LISTEN_PUBLIC=127.0.0.1:1", "LISTEN_INTERNAL=127.0.0.1:2",
	"DATABASE_ADDRESS=127.0.0.1:3", "DATABASE_NAME=n", "DATABASE_USER=u ser", "DATABASE_PASSWORD_FILE=/run/pw",
	"HATCHET_TOKEN_FILE=/run/token", "STORAGE_CREDENTIALS_FILE=/run/r2", "STORAGE_BUCKET=b",
	"KEYS_CALLERS_FILE=/run/callers", "KEYS_NODES_FILE=/run/nodes", "SOMETHING_ELSE=x", "PG_PORT=our own, no library reads it",
}

func TestLoad(t *testing.T) {
	got, err := Load(full)
	if err != nil {
		t.Fatal(err)
	}
	want := Settings{
		Build:    "unknown",
		Listen:   Listen{Public: "127.0.0.1:1", Internal: "127.0.0.1:2"},
		Database: Database{Address: "127.0.0.1:3", Name: "n", User: "u ser", Password: "/run/pw", Connections: 20},
		Hatchet:  Hatchet{Token: "/run/token", TLS: true}, // on unless somebody says otherwise
		Storage:  Storage{CredentialsFile: "/run/r2", Bucket: "b"},

		Processing: Processing{Longest: time.Hour, Largest: 1_000_000_000},
		Keys:       Keys{Callers: "/run/callers", Nodes: "/run/nodes"},
	}
	if d := cmp.Diff(want, got); d != "" {
		t.Error(d)
	}
	if u := got.Database.URL(); u != "postgres://u%20ser@127.0.0.1:3/n" {
		t.Error(u)
	}
}

func TestLoadNamesEverythingThatIsWrong(t *testing.T) {
	t.Setenv("STORAGE_BUCKET", "only what is passed in counts")
	_, err := Load([]string{"LISTEN_PUBLIC=x", "LISTEN_INTERNAL=", "HATCHET_TLS=perhaps"})
	if err == nil {
		t.Fatal("taken")
	}
	for _, name := range []string{"LISTEN_INTERNAL", "DATABASE_ADDRESS", "DATABASE_PASSWORD_FILE", "HATCHET_TOKEN_FILE", "TLS", "STORAGE_BUCKET"} {
		if !strings.Contains(err.Error(), name) {
			t.Errorf("%s is not named in: %v", name, err)
		}
	}
}

func TestLoadRefusesWhatALibraryWouldFollow(t *testing.T) {
	for _, name := range []string{"HATCHET_CLIENT_HOST_PORT", "PGSSLMODE", "OTEL_EXPORTER_OTLP_ENDPOINT"} {
		if _, err := Load(append([]string{name + "=x"}, full...)); err == nil || !strings.Contains(err.Error(), name) {
			t.Errorf("with %s set: %v", name, err)
		}
	}
}

func TestTheInternalSideIsNeverOnEveryInterfaceByOmission(t *testing.T) {
	for _, address := range []string{":18101", "127.0.0.1"} {
		if _, err := Load(append(slices.Clone(full), "LISTEN_INTERNAL="+address)); err == nil || !strings.Contains(err.Error(), "LISTEN_INTERNAL") {
			t.Errorf("%q: %v", address, err)
		}
	}
}

func TestLoadRefusesWhatCannotBeMeant(t *testing.T) {
	for _, wrong := range []string{"PROCESSING_LONGEST=0s", "PROCESSING_LARGEST=0", "STORAGE_PUBLIC=http://files.example.com"} {
		name, _, _ := strings.Cut(wrong, "=")
		if _, err := Load(append(slices.Clone(full), wrong)); err == nil || !strings.Contains(err.Error(), name) {
			t.Errorf("%s: %v", wrong, err)
		}
	}
	if s, err := Load(append(slices.Clone(full), "STORAGE_PUBLIC=https://files.example.com", "PROCESSING_LONGEST=90m")); err != nil || s.Processing.Longest != 90*time.Minute {
		t.Errorf("%+v, %v", s, err)
	}
}

func TestSecretFileIsReadEachTime(t *testing.T) {
	path := filepath.Join(t.TempDir(), "secret")
	f := SecretFile(path)
	if _, err := f.Read(); err == nil {
		t.Error("a missing file was taken")
	}
	for _, v := range []string{"first\n", "second"} {
		if err := os.WriteFile(path, []byte(v), 0o600); err != nil {
			t.Fatal(err)
		}
		if got, err := f.Read(); err != nil || got != strings.TrimSpace(v) {
			t.Errorf("got %q, %v", got, err)
		}
	}
	if err := os.WriteFile(path, []byte("\n"), 0o600); err != nil {
		t.Fatal(err)
	}
	if _, err := f.Read(); err == nil {
		t.Error("an empty file was taken")
	}
}
