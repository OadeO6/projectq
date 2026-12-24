// Package metrics is the program's registry of metrics and the /metrics endpoint (docs/operations.md, "Traces and
// metrics"). Each package registers its own metrics here: the router its requests, db its pool, health its checks.
//
// Labels stay few and bounded: a route's pattern, a status, a mode. Never an id, an address or anything a caller chose.
package metrics

import (
	"log/slog"
	"net/http"

	"github.com/prometheus/client_golang/prometheus"
	"github.com/prometheus/client_golang/prometheus/collectors"
	"github.com/prometheus/client_golang/prometheus/promhttp"
)

// New is a registry with the Go runtime, the process and the build in it.
func New(build string) *prometheus.Registry {
	running := prometheus.NewGauge(prometheus.GaugeOpts{Name: "build_info", Help: "Always 1: the build that is running.",
		ConstLabels: prometheus.Labels{"build": build}})
	running.Set(1)
	r := prometheus.NewRegistry()
	r.MustRegister(running, collectors.NewGoCollector(), collectors.NewProcessCollector(collectors.ProcessCollectorOpts{}))
	return r
}

// Handler answers /metrics. Internal side only, like /readyz.
func Handler(r *prometheus.Registry, log *slog.Logger) http.Handler {
	return promhttp.HandlerFor(r, promhttp.HandlerOpts{
		ErrorLog: slog.NewLogLogger(log.Handler(), slog.LevelWarn), ErrorHandling: promhttp.ContinueOnError})
}
