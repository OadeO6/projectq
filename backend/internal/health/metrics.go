package health

import "github.com/prometheus/client_golang/prometheus"

var (
	up   = prometheus.NewDesc("dependency_up", "1 when the dependency passed its last readiness check.", []string{"dependency"}, nil)
	took = prometheus.NewDesc("dependency_check_seconds", "How long the last readiness check took.", []string{"dependency"}, nil)
)

// Describe makes Ready a prometheus.Collector.
func (r *Ready) Describe(to chan<- *prometheus.Desc) { to <- up; to <- took }

// Collect asks as /readyz does, so the dependencies are watched as often as the metrics are read, probed or not.
func (r *Ready) Collect(to chan<- prometheus.Metric) {
	for _, c := range r.Report().Checks {
		ok := 0.0
		if c.OK {
			ok = 1
		}
		to <- prometheus.MustNewConstMetric(up, prometheus.GaugeValue, ok, c.Name)
		to <- prometheus.MustNewConstMetric(took, prometheus.GaugeValue, float64(c.Took)/1000, c.Name)
	}
}
