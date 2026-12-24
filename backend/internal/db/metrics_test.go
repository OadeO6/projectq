package db_test

import (
	"context"
	"fmt"
	"strings"
	"testing"

	"github.com/prometheus/client_golang/prometheus/testutil"

	"projectq/backend/internal/db"
	"projectq/backend/internal/dbtest"
)

func TestMetrics(t *testing.T) {
	pool := dbtest.Empty(t)
	c, err := pool.Acquire(t.Context())
	if err != nil {
		t.Fatal(err)
	}
	defer c.Release()
	gone, cancel := context.WithCancel(t.Context())
	cancel()
	if _, err := pool.Acquire(gone); err == nil {
		t.Fatal("got one without asking")
	}
	want := fmt.Sprintf(`
# HELP db_pool_connections Connections to Postgres now, by what they are doing.
# TYPE db_pool_connections gauge
db_pool_connections{state="idle"} 0
db_pool_connections{state="in_use"} 1
db_pool_connections{state="opening"} 0
# HELP db_pool_acquires_total Times a connection was taken from the pool.
# TYPE db_pool_acquires_total counter
db_pool_acquires_total 1
# HELP db_pool_acquires_canceled_total Times the caller gave up before it got a connection.
# TYPE db_pool_acquires_canceled_total counter
db_pool_acquires_canceled_total 1
# HELP db_pool_connections_max The most connections the pool opens.
# TYPE db_pool_connections_max gauge
db_pool_connections_max %d
`, pool.Config().MaxConns)
	if err := testutil.CollectAndCompare(db.Metrics(pool), strings.NewReader(want), "db_pool_connections", "db_pool_acquires_total",
		"db_pool_acquires_canceled_total", "db_pool_connections_max"); err != nil {
		t.Error(err)
	}
	if problems, err := testutil.CollectAndLint(db.Metrics(pool)); err != nil || len(problems) != 0 {
		t.Errorf("%v %v", problems, err)
	}
}
