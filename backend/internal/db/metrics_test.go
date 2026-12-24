package db_test

import (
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
	want := `
# HELP db_pool_connections Connections to Postgres now, by what they are doing.
# TYPE db_pool_connections gauge
db_pool_connections{state="idle"} 0
db_pool_connections{state="in_use"} 1
db_pool_connections{state="opening"} 0
# HELP db_pool_acquires_total Times a connection was taken from the pool.
# TYPE db_pool_acquires_total counter
db_pool_acquires_total 1
`
	if err := testutil.CollectAndCompare(db.Metrics(pool), strings.NewReader(want), "db_pool_connections", "db_pool_acquires_total"); err != nil {
		t.Error(err)
	}
	if problems, err := testutil.CollectAndLint(db.Metrics(pool)); err != nil || len(problems) != 0 {
		t.Errorf("%v %v", problems, err)
	}
}
