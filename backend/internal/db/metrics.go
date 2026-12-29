package db

import (
	"context"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"
	"github.com/prometheus/client_golang/prometheus"
)

// Metrics shows how busy the pool is. When every connection is in use, requests wait: acquire_wait grows for those that
// get one in the end, acquires_canceled for those that give up.
func Metrics(pool *pgxpool.Pool) prometheus.Collector { return poolMetrics{pool} }

type poolMetrics struct{ pool *pgxpool.Pool }

var (
	connections = prometheus.NewDesc("db_pool_connections", "Connections to Postgres now, by what they are doing.", []string{"state"}, nil)
	most        = prometheus.NewDesc("db_pool_connections_max", "The most connections the pool opens.", nil, nil)
	acquires    = prometheus.NewDesc("db_pool_acquires_total", "Times a connection was taken from the pool.", nil, nil)
	waited      = prometheus.NewDesc("db_pool_acquire_wait_seconds_total", "Time spent waiting for a connection, by those that got one.", nil, nil)
	gaveUp      = prometheus.NewDesc("db_pool_acquires_canceled_total", "Times the caller gave up before it got a connection.", nil, nil)
)

// cutOff is for the whole program: it has one database.
var cutOff = func() *prometheus.CounterVec {
	c := prometheus.NewCounterVec(prometheus.CounterOpts{Name: "db_cut_off_total",
		Help: "Questions to Postgres that took longer than a transaction may (too_long), connections that could not be opened (no_connection), and commits without an answer in time (commit)."}, []string{"why"})
	for _, why := range []string{"too_long", "no_connection", "commit"} { // zeros too: a line that comes and goes cannot be watched
		c.WithLabelValues(why)
	}
	return c
}()

// watch counts what is cut off, whoever asks: pgx tells it the end of every question and of every connection, those of the
// loops included. On a machine that is short of processor time that happens with nothing broken (docs/operations.md, "Our
// time limits"). It is always safe: nothing was done, or it was done and saying it again finds it. But it must be seen.
type watch struct{}

func (watch) TraceQueryStart(ctx context.Context, _ *pgx.Conn, _ pgx.TraceQueryStartData) context.Context {
	return ctx
}

func (watch) TraceQueryEnd(_ context.Context, _ *pgx.Conn, d pgx.TraceQueryEndData) {
	if code(d.Err) == "25P04" {
		cutOff.WithLabelValues("too_long").Inc()
	}
}

func (watch) TraceConnectStart(ctx context.Context, _ pgx.TraceConnectStartData) context.Context {
	return ctx
}

func (watch) TraceConnectEnd(ctx context.Context, d pgx.TraceConnectEndData) {
	if d.Err != nil && ctx.Err() == nil { // otherwise whoever asked has left: that is no limit of ours
		cutOff.WithLabelValues("no_connection").Inc()
	}
}

func (m poolMetrics) Describe(to chan<- *prometheus.Desc) { prometheus.DescribeByCollect(m, to) }

func (m poolMetrics) Collect(to chan<- prometheus.Metric) {
	s := m.pool.Stat()
	gauge := func(d *prometheus.Desc, v int32, labels ...string) {
		to <- prometheus.MustNewConstMetric(d, prometheus.GaugeValue, float64(v), labels...)
	}
	gauge(connections, s.AcquiredConns(), "in_use")
	gauge(connections, s.IdleConns(), "idle")
	gauge(connections, s.ConstructingConns(), "opening")
	gauge(most, s.MaxConns())
	to <- prometheus.MustNewConstMetric(acquires, prometheus.CounterValue, float64(s.AcquireCount()))
	to <- prometheus.MustNewConstMetric(waited, prometheus.CounterValue, s.AcquireDuration().Seconds())
	to <- prometheus.MustNewConstMetric(gaveUp, prometheus.CounterValue, float64(s.CanceledAcquireCount()))
	cutOff.Collect(to)
}
