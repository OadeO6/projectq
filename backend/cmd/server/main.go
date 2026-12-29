// The backend: one program made of modules (docs/adr/0015-one-backend-in-modules.md). Its settings are environment
// variables, listed in internal/config.
//
//	server            serve, until SIGTERM or Ctrl-C
//	server migrate    bring the database to this build's migrations, then stop
//	server bucket     give the bucket the rules of this build (docs/storage.md), then stop
package main

import (
	"context"
	"errors"
	"fmt"
	"io"
	"log/slog"
	"net"
	"net/http"
	"os"
	"os/signal"
	"strings"
	"syscall"
	"time"

	"github.com/jackc/pgx/v5/pgxpool"

	"projectq/backend/internal/apidocs"
	"projectq/backend/internal/config"
	"projectq/backend/internal/db"
	"projectq/backend/internal/health"
	"projectq/backend/internal/httpapi"
	"projectq/backend/internal/logging"
	"projectq/backend/internal/metrics"
	"projectq/backend/internal/nodeapi"
	"projectq/backend/internal/processing"
	"projectq/backend/internal/store"
	"projectq/backend/internal/tracing"
	"projectq/contracts"
)

func main() {
	log := logging.New(os.Stdout, "backend")
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()
	context.AfterFunc(ctx, stop) // a second signal kills at once
	if err := run(ctx, os.Args[1:], os.Environ(), log, os.Stdout); err != nil {
		log.Error("stopped", "error", err)
		os.Exit(1)
	}
	log.Info("stopped")
}

func run(ctx context.Context, args, environ []string, log *slog.Logger, out io.Writer) error {
	s, err := config.Load(environ)
	if err != nil {
		return err
	}
	switch {
	case len(args) == 0:
		return serve(ctx, s, log, out)
	case len(args) == 1 && args[0] == "migrate":
		return migrate(ctx, s, log)
	case len(args) == 1 && args[0] == "bucket":
		if err := store.New(s.Storage).SetRules(ctx, processing.StorageRules()); err != nil {
			return err
		}
		log.Info("the bucket has its rules", "bucket", s.Storage.Bucket)
		return nil
	}
	return fmt.Errorf("unknown command %q: migrate, bucket, or nothing to serve", args)
}

func migrate(ctx context.Context, s config.Settings, log *slog.Logger) error {
	pool, err := db.Open(ctx, s.Database.URL(), s.Database.Password.Read, db.Limits{Connect: time.Minute}) // nobody waits for an answer, and a deployment must not fail because the machine is slow
	if err != nil {
		return err
	}
	defer closePool(pool, log)
	done, err := db.Migrate(ctx, pool)
	if err != nil {
		return err
	}
	log.Info("database migrated", "applied", done)
	return nil
}

// serve starts even when a dependency is away: /healthz says the program lives, /readyz says what is missing, and it
// recovers by itself when the dependency is back.
func serve(ctx context.Context, s config.Settings, log *slog.Logger, out io.Writer) error {
	log.Info("starting", "build", s.Build)
	stopTracing, err := tracing.Setup(ctx, "projectq-backend", s.Build, s.Traces.Endpoint, log)
	if err != nil {
		return err
	}
	defer func() { // last of all: what is still waiting is sent, if the receiver takes it at once
		end, cancel := context.WithTimeout(context.Background(), time.Second)
		defer cancel()
		_ = stopTracing(end)
	}()
	pool, err := db.Open(ctx, s.Database.URL(), s.Database.Password.Read, db.Limits{Connections: s.Database.Connections, Transaction: db.Serving})
	if err != nil {
		return err
	}
	defer closePool(pool, log)
	registry := metrics.New(s.Build)
	files := store.New(s.Storage)
	proc, err := processing.New(pool, files, s.Processing, s.Hatchet, out, log, registry)
	if err != nil {
		return err
	}
	if err := errors.Join(s.Keys.Callers.Check(), s.Keys.Nodes.Check()); err != nil {
		return err
	}
	ready := health.New(log,
		health.Check{Name: "database", Run: func(ctx context.Context) error { return db.Check(ctx, pool) }},
		health.Check{Name: "hatchet-engine", Run: proc.CheckHatchetEngine},
		health.Check{Name: "hatchet-api", Run: proc.CheckHatchetAPI},
		health.Check{Name: "storage", Run: files.Check},
	)

	registry.MustRegister(ready, db.Metrics(pool))

	public, internal := httpapi.NewRouter(httpapi.Public, log, registry), httpapi.NewRouter(httpapi.Internal, log, registry)
	public.Get("/healthz", health.Alive)
	internal.Get("/healthz", health.Alive)
	// Never on the public side: they describe our insides.
	internal.Method(http.MethodGet, "/readyz", ready)
	internal.Method(http.MethodGet, "/metrics", metrics.Handler(registry, log))
	nodeapi.Mount(internal, proc, s.Keys.Nodes, log)
	if err := httpapi.MountProcessing(public, proc, s.Keys.Callers, log, ctx); err != nil {
		return err
	}
	docs, err := apidocs.New(s.Build, contracts.API, public, internal) // last: it shows the routes above
	if err != nil {
		return err
	}
	internal.Mount(apidocs.Path, docs)

	// The background work begins with the program and ends with it, also when the program ends because it cannot listen.
	working, stopWorking := context.WithCancel(ctx)
	ended := make(chan struct{})
	go func() { proc.Run(working); close(ended) }()
	defer func() { stopWorking(); <-ended }()
	return listen(ctx, log, side{"public", s.Listen.Public, public}, side{"internal", s.Listen.Internal, withAPI(internal, public)})
}

// withAPI answers the API on the internal side too, because "Try it out" on the docs page calls where the page came from.
// It is the public side's own handler, with its keys and limits, and the request is logged and counted as a public one.
func withAPI(internal, public http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if strings.HasPrefix(r.URL.Path, "/v1/") {
			public.ServeHTTP(w, r)
			return
		}
		internal.ServeHTTP(w, r)
	})
}

type side struct {
	name, address string
	handler       http.Handler
}

// grace is how long open requests may take to finish when the program stops. Whoever stops us waits 10 s (Docker's
// default, and dev/down.sh) before killing, and the database and the traces get a second each after the requests.
var grace = 7 * time.Second

// reading is how long a request may take to come in: it is small, because files never come through here.
var reading = 30 * time.Second

// listen serves both sides until ctx ends, then lets the open requests finish, and cuts off those that do not.
func listen(ctx context.Context, log *slog.Logger, sides ...side) error {
	var servers []*http.Server
	failed := make(chan error, len(sides))
	for _, s := range sides {
		l, err := new(net.ListenConfig).Listen(ctx, "tcp", s.address)
		if err != nil {
			return err // the program ends here, and with it whatever listened already
		}
		srv := &http.Server{
			Handler:           s.handler,
			ReadHeaderTimeout: 10 * time.Second,
			ReadTimeout:       reading,
			IdleTimeout:       2 * time.Minute,
			MaxHeaderBytes:    64 << 10,
			ErrorLog:          slog.NewLogLogger(log.Handler(), slog.LevelWarn),
		}
		servers = append(servers, srv)
		go func() {
			if err := srv.Serve(l); !errors.Is(err, http.ErrServerClosed) {
				failed <- err
			}
		}()
		log.Info("listening", "side", s.name, "address", l.Addr().String())
	}
	var err error
	select {
	case <-ctx.Done():
		log.Info("stopping")
	case err = <-failed:
	}
	end, cancel := context.WithTimeout(context.Background(), grace)
	defer cancel()
	for _, srv := range servers {
		if srv.Shutdown(end) != nil {
			log.Warn("requests cut off: they did not finish in time", "waited", grace.Milliseconds())
			_ = srv.Close() // this also ends the contexts of their handlers
		}
	}
	return err
}

// closePool waits a moment for connections that are still in use, and no longer: a hanging database must not keep the
// program from ending.
func closePool(pool *pgxpool.Pool, log *slog.Logger) {
	done := make(chan struct{})
	go func() { pool.Close(); close(done) }()
	select {
	case <-done:
	case <-time.After(time.Second):
		log.Warn("database connections left open: they were still in use")
	}
}
