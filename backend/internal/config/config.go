// Package config holds the backend's settings: environment variables, read once at start into one typed struct
// (docs/code-structure.md, Conventions). Nothing else of ours reads the environment. Three libraries do, Hatchet's
// SDK, pgx and OpenTelemetry, and would follow it past these settings: Load refuses to start with their variables set.
//
// Secrets are files, and the settings name them. A secret is read when it is used, so that a replaced file counts
// without a restart; its value is never kept in a struct that could be logged.
package config

import (
	"errors"
	"fmt"
	"net"
	"net/url"
	"os"
	"strings"
	"time"

	"github.com/caarlos0/env/v11"

	"projectq/backend/internal/keys"
)

// Settings is everything the backend can be told.
type Settings struct {
	Build    string   `env:"BUILD" envDefault:"unknown"` // the commit this program was built from; its image sets it
	Listen   Listen   `envPrefix:"LISTEN_"`
	Database Database `envPrefix:"DATABASE_"`
	Hatchet  Hatchet  `envPrefix:"HATCHET_"`
	Storage  Storage  `envPrefix:"STORAGE_"`
	Traces   Traces   `envPrefix:"TRACES_"`

	Processing Processing `envPrefix:"PROCESSING_"`
	Keys       Keys       `envPrefix:"KEYS_"`
}

// Listen has two addresses because /readyz, and later the workers' endpoints, are never reachable from outside
// (docs/operations.md, docs/deployment.md).
type Listen struct {
	Public   string `env:"PUBLIC,required,notEmpty"`   // what callers reach, host:port
	Internal string `env:"INTERNAL,required,notEmpty"` // localhost, later the private network
}

// Database is our own Postgres.
type Database struct {
	Address  string     `env:"ADDRESS,required,notEmpty"` // host:port
	Name     string     `env:"NAME,required,notEmpty"`
	User     string     `env:"USER,required,notEmpty"`
	Password SecretFile `env:"PASSWORD_FILE,required,notEmpty"` // read for every new connection

	Connections int32 `env:"CONNECTIONS" envDefault:"20"` // the most the pool opens; the background loops have their own
}

// URL is the address without the password.
func (d Database) URL() string {
	u := url.URL{Scheme: "postgres", User: url.User(d.User), Host: d.Address, Path: d.Name}
	return u.String()
}

// Hatchet is reached at the addresses written in the token when it was made.
type Hatchet struct {
	Token SecretFile `env:"TOKEN_FILE,required,notEmpty"` // read at start, unlike the others: a new token needs a restart
	TLS   bool       `env:"TLS" envDefault:"true"`        // off only where everything is on one machine
}

// Storage is the bucket on R2. The credentials file is the owner's, who rotates it (R33): looked at on every use.
type Storage struct {
	CredentialsFile string `env:"CREDENTIALS_FILE,required,notEmpty"`
	Bucket          string `env:"BUCKET,required,notEmpty"`
	Public          string `env:"PUBLIC"` // the address of the CDN in front of the caption files; without it they are read at signed addresses
}

// Processing is what we accept, and what we can do.
type Processing struct {
	Longest time.Duration `env:"LONGEST" envDefault:"60m"`        // the longest recording (R26): node memory decides (docs/api.md, "Limits")
	Largest int64         `env:"LARGEST" envDefault:"1000000000"` // the largest file, in bytes: an hour of video at 14 MB a minute, and some
	GPU     bool          `env:"GPU" envDefault:"false"`          // is there an adapter that takes GPU work? With M2
}

// Keys are the lists of who may call us, each line a name and the SHA-256 of its key (internal/keys).
type Keys struct {
	Callers keys.List `env:"CALLERS_FILE,required,notEmpty"` // of the API: the name is the product
	Nodes   keys.List `env:"NODES_FILE,required,notEmpty"`   // the workers: the name is the node
}

// Traces are sent nowhere unless an endpoint is set.
type Traces struct {
	Endpoint string `env:"ENDPOINT"` // an OTLP receiver over HTTP, the whole address: http://127.0.0.1:4318/v1/traces
}

// SecretFile is the path of a file that holds one secret.
type SecretFile string

// Read returns the secret as it is now.
func (f SecretFile) Read() (string, error) {
	b, err := os.ReadFile(string(f))
	if err != nil {
		return "", fmt.Errorf("secret: %w", err)
	}
	s := strings.TrimSpace(string(b))
	if s == "" {
		return "", fmt.Errorf("secret: %s is empty", string(f))
	}
	return s, nil
}

// Load reads the settings from the given variables ("NAME=value", as os.Environ gives them), and names everything that
// is missing or wrong at once.
func Load(environ []string) (Settings, error) {
	given := env.ToMap(environ)
	for name := range given {
		if strings.HasPrefix(name, "HATCHET_CLIENT_") || strings.HasPrefix(name, "OTEL_") || strings.HasPrefix(name, "PG") && !strings.HasPrefix(name, "PG_") {
			return Settings{}, fmt.Errorf("settings: %s is set: a library would follow it past our settings; unset it", name)
		}
	}
	s, err := env.ParseAsWithOptions[Settings](env.Options{Environment: given})
	var all env.AggregateError
	if errors.As(err, &all) {
		lines := make([]string, len(all.Errors))
		for i, e := range all.Errors {
			lines[i] = e.Error()
		}
		err = errors.New(strings.Join(lines, "; "))
	}
	if err != nil {
		return Settings{}, fmt.Errorf("settings: %w", err)
	}
	if host, _, err := net.SplitHostPort(s.Listen.Internal); err != nil || host == "" { // ":18101" is every interface
		return Settings{}, fmt.Errorf("settings: LISTEN_INTERNAL is %q: it needs a host and a port", s.Listen.Internal)
	}
	if p := s.Processing; p.Longest < time.Second || p.Largest < 1 {
		return Settings{}, errors.New("settings: PROCESSING_LONGEST and PROCESSING_LARGEST must allow something")
	}
	if p := s.Storage.Public; p != "" && !strings.HasPrefix(p, "https://") {
		return Settings{}, fmt.Errorf("settings: STORAGE_PUBLIC is %q: it needs to begin with https://", p)
	}
	return s, nil
}
