package db

import (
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

// failed is counted where transactions are made (tx.go), for the whole program: it has one database.
var failed = func() *prometheus.CounterVec {
	c := prometheus.NewCounterVec(prometheus.CounterOpts{Name: "db_transactions_failed_total",
		Help: "Transactions ended by a time limit of ours (too_long), and those that got no connection (no_connection)."}, []string{"why"})
	for _, why := range []string{"too_long", "no_connection"} { // zeros too: a line that comes and goes cannot be watched
		c.WithLabelValues(why)
	}
	return c
}()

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
	failed.Collect(to)
}
