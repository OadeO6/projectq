package checker

import (
	"bytes"
	"encoding/json"
	"slices"
	"strings"
	"testing"

	"github.com/prometheus/client_golang/prometheus/testutil"

	"projectq/backend/internal/dbtest"
	"projectq/backend/internal/logging"
	"projectq/contracts"
)

func TestSendingThatIsStuckIsNoticed(t *testing.T) {
	pool := dbtest.New(t)
	exec := func(sql string) {
		t.Helper()
		if _, err := pool.Exec(t.Context(), sql); err != nil {
			t.Fatal(err)
		}
	}
	var log bytes.Buffer
	c := New(pool, logging.New(&log, "backend"))
	said := func(want ...string) {
		t.Helper()
		log.Reset()
		if next := c.round(t.Context()); next.In != every {
			t.Errorf("%+v", next)
		}
		lines := strings.Split(strings.TrimSpace(log.String()), "\n")
		if len(want) == 0 && log.Len() != 0 || len(want) != 0 && len(lines) != 1 {
			t.Fatalf("said %q", lines)
		}
		for _, w := range want {
			if !strings.Contains(lines[0], w) {
				t.Errorf("said %s, without %s", lines[0], w)
			}
		}
	}
	said()
	exec(`with j as (insert into processing.jobs (product, idempotency_key, mode, allow_other_mode, priority, force, state) values ('app', 'k', 'cpu', false, 2, false, 'checking') returning id)
		insert into processing.dispatches (job, priority, due) select id, 2, now() + interval '5 minutes' from j`)
	said() // it is not due yet
	exec(`update processing.dispatches set due = now() - interval '50 seconds'`)
	said()
	exec(`update processing.dispatches set due = now() - interval '70 seconds'`)
	said(`"level":"ERROR"`, "sending is stuck", `"due_for":7`)
	said("sending is stuck") // every minute, until it is over
	exec(`update processing.dispatches set run = 'r', sent = now()`)
	said("trouble is over")
	// One that fails again and again is due a minute later each time. It is as late as it is old.
	exec(`update processing.dispatches set run = null, sent = null, last_failed = now(), due = now() + interval '50 seconds'`)
	said()
	exec(`update processing.dispatches set created = now() - interval '70 seconds'`)
	said("sending is stuck", `"due_for":7`)
	exec(`update processing.dispatches set run = 'r', sent = now()`)
	said("trouble is over")
	said()

	if err := testutil.CollectAndCompare(Metrics(pool), strings.NewReader(`
# HELP dispatch_oldest_due_seconds For how long the oldest Dispatch that is to be sent has waited for it.
# TYPE dispatch_oldest_due_seconds gauge
dispatch_oldest_due_seconds 0
# HELP jobs_open Jobs that have not ended, by state.
# TYPE jobs_open gauge
jobs_open{state="checking"} 1
jobs_open{state="finishing"} 0
jobs_open{state="queued"} 0
jobs_open{state="recognising"} 0
jobs_open{state="waiting_for_upload"} 0
`)); err != nil {
		t.Error(err)
	}
	if problems, err := testutil.CollectAndLint(Metrics(pool)); err != nil || len(problems) != 0 {
		t.Errorf("%v %v", problems, err)
	}
}

// A new state of a job must not be missing in the metric.
func TestEveryStateIsCountedOrFinal(t *testing.T) {
	var api struct {
		Components struct {
			Schemas struct{ JobState struct{ Enum []string } }
		}
	}
	if err := json.Unmarshal(contracts.API, &api); err != nil {
		t.Fatal(err)
	}
	if want := append(slices.Clone(states), "completed", "failed", "cancelled", "expired"); !slices.Equal(api.Components.Schemas.JobState.Enum, want) {
		t.Errorf("the contract has %v, and we know %v", api.Components.Schemas.JobState.Enum, want)
	}
}
