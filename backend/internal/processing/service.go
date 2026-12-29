// Package processing is the first module of the backend (decision 0015): uploads, Jobs, Work, Recognitions and
// Renderings. The design documents call it the control plane.
//
// Service is all that the entry points and other modules may use. The insides are in processing/internal, which Go lets
// nobody else import, and the tables are in the Postgres schema "processing", which nobody else reads.
package processing

import (
	"context"
	"io"
	"log/slog"
	"sync"

	"github.com/jackc/pgx/v5/pgxpool"
	"github.com/prometheus/client_golang/prometheus"

	"projectq/backend/internal/config"
	"projectq/backend/internal/db"
	"projectq/backend/internal/processing/internal/checker"
	"projectq/backend/internal/processing/internal/dispatch"
	"projectq/backend/internal/processing/internal/jobs"
	"projectq/backend/internal/processing/internal/uploads"
	"projectq/backend/internal/store"
)

// Service is the module's one door.
type Service struct {
	pool    *pgxpool.Pool
	log     *slog.Logger
	files   *store.Store
	accepts config.Processing
	jobs    *jobs.Jobs
	uploads *uploads.Uploads
	hatchet *dispatch.Client
	loops   []db.Loop
}

// StorageRules is what storage does by itself with our files (docs/storage.md). Everything else is kept as it is.
func StorageRules() []store.Rule {
	const seldomRead = 30 // days: uploads are read again only when something is processed anew
	return []store.Rule{{Prefix: jobs.Sounds, Removed: jobs.SoundDays}, {Prefix: jobs.Uploads, Cheaper: seldomRead}, {Prefix: jobs.Tracks, Cheaper: seldomRead}}
}

// New prepares the module. The warnings of Hatchet's SDK go to sdkLog.
func New(pool *pgxpool.Pool, files *store.Store, accepts config.Processing, h config.Hatchet, sdkLog io.Writer, log *slog.Logger,
	registry prometheus.Registerer) (*Service, error) {
	c, err := dispatch.Connect(h, sdkLog)
	if err != nil {
		return nil, err
	}
	j := jobs.New(pool, accepts.GPU)
	u := uploads.New(pool, j, files, log)
	registry.MustRegister(checker.Metrics(pool))
	return &Service{pool: pool, log: log, files: files, accepts: accepts, jobs: j, uploads: u, hatchet: c, loops: []db.Loop{
		u.Loop(),
		dispatch.NewSender(pool, j, c, log).Loop(),
		dispatch.NewReconciler(pool, j, c, log, registry).Loop(),
		checker.New(pool, log).Loop(),
	}}, nil
}

// Run does the background work until ctx ends: it looks for uploads, sends, looks after what
// was sent, and checks. Of several copies of the
// backend one does each, and the others wait to take over.
func (s *Service) Run(ctx context.Context) {
	var all sync.WaitGroup
	for _, l := range s.loops {
		all.Go(func() { l.Run(ctx, s.pool, s.log) })
	}
	all.Wait()
}

// CheckHatchetEngine says whether runs can be started right now.
func (s *Service) CheckHatchetEngine(ctx context.Context) error { return s.hatchet.CheckEngine(ctx) }

// CheckHatchetAPI says whether runs can be looked up and cancelled right now.
func (s *Service) CheckHatchetAPI(ctx context.Context) error { return s.hatchet.CheckAPI(ctx) }
