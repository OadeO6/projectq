// Spike control plane: owns jobs, events and results in its OWN database. Hatchet only moves work.
// Workers reach it over HTTP with a token; they never see a database credential.
package main

import (
	"context"
	"crypto/rand"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"log"
	"net/http"
	"os"
	"strings"
	"time"

	"github.com/google/uuid"
	"github.com/hatchet-dev/hatchet/pkg/client/rest"
	hatchet "github.com/hatchet-dev/hatchet/sdks/go"
	"github.com/hatchet-dev/hatchet/sdks/go/features"
	"github.com/jackc/pgx/v5/pgxpool"
)

const schema = `
create table if not exists jobs(id text primary key, key text not null, usr text not null, mode text not null, input jsonb, run_id text, tries int not null default 0, created timestamptz not null default now());
alter table jobs add column if not exists input jsonb; alter table jobs add column if not exists tries int not null default 0;
create table if not exists events(n bigserial primary key, job text not null, stage text not null, node text, attempt text, at timestamptz not null, received timestamptz not null default now(), info jsonb);
create index if not exists events_job on events(job);
create table if not exists results(key text primary key, job text, attempt text, node text, payload jsonb, at timestamptz not null default now());
create table if not exists refused(key text, job text, attempt text, node text, at timestamptz not null default now());
create table if not exists calls(key text primary key, call_id text not null, provider text, at timestamptz not null default now());`

// Job is the task contract shared with the Python workers (workers/common.py).
type Job struct {
	JobID    string  `json:"job_id"`
	Key      string  `json:"key"`
	User     string  `json:"user"`
	Mode     string  `json:"mode"`
	Audio    string  `json:"audio"`
	Seconds  float64 `json:"seconds"`
	Priority int     `json:"priority"`
	Direct   bool    `json:"direct"` // skip the parent workflow: only the recognize task
}

type Done struct {
	Key string `json:"key"`
}

func must(err error) {
	if err != nil {
		log.Fatal(err)
	}
}

func main() {
	ctx := context.Background()
	db, err := pgxpool.New(ctx, os.Getenv("CONTROL_DB"))
	must(err)
	_, err = db.Exec(ctx, schema)
	must(err)
	client, err := hatchet.NewClient()
	must(err)
	event := func(job, stage string, info any) error {
		b, _ := json.Marshal(info)
		_, err := db.Exec(context.Background(), `insert into events(job,stage,node,at,info) values($1,$2,'control',now(),$3)`, job, stage, b)
		return err
	}

	finalize := client.NewStandaloneTask("finalize", func(ctx hatchet.Context, in Job) (Done, error) {
		var n int
		if err := db.QueryRow(ctx, `select count(*) from results where key=$1`, in.Key).Scan(&n); err != nil {
			return Done{}, err
		}
		if n != 1 {
			return Done{}, fmt.Errorf("no result stored for %s", in.Key)
		}
		return Done{Key: in.Key}, event(in.JobID, "completed", nil)
	}, hatchet.WithRetries(3), hatchet.WithScheduleTimeout(24*time.Hour))

	// The parent only spawns children, as durable tasks require: every side effect lives in a child.
	parent := client.NewStandaloneDurableTask("process-media", func(ctx hatchet.DurableContext, in Job) (Done, error) {
		if _, err := client.Run(ctx, "recognize-"+in.Mode, in, hatchet.WithRunPriority(features.RunPriority(in.Priority))); err != nil {
			return Done{}, err
		}
		if _, err := client.Run(ctx, "finalize", in); err != nil {
			return Done{}, err
		}
		return Done{Key: in.Key}, nil
	}, hatchet.WithExecutionTimeout(24*time.Hour), hatchet.WithScheduleTimeout(24*time.Hour))

	worker, err := client.NewWorker("control", hatchet.WithWorkflows(parent, finalize), hatchet.WithSlots(50), hatchet.WithDurableSlots(2000))
	must(err)
	go func() { must(worker.StartBlocking(ctx)) }()

	// start hands a stored job to Hatchet. The job is already in our database: if this fails, or Hatchet drops it, reconcile sends it again.
	start := func(ctx context.Context, in Job) (string, error) {
		name := "process-media"
		if in.Direct {
			name = "recognize-" + in.Mode
		}
		ref, err := client.RunNoWait(ctx, name, in, hatchet.WithRunPriority(features.RunPriority(in.Priority)))
		if err != nil {
			return "", err
		}
		_, err = db.Exec(ctx, `update jobs set run_id=$2, tries=tries+1 where id=$1`, in.JobID, ref.RunId)
		return ref.RunId, err
	}
	// reconcile compares every open job with Hatchet: a job it does not know (no run id, or "not found") is sent again,
	// a run that failed for good marks its job failed. (One request per open job: ask for many at once in the real one.)
	reconcile := func() {
		rows, err := db.Query(ctx, `select input, coalesce(run_id,''), exists(select 1 from events e where e.job=j.id and e.stage='started') from jobs j where input is not null and created < now()-interval '5 seconds'
			and not exists(select 1 from events e where e.job=j.id and e.stage in ('completed','failed','cancel_requested'))`)
		if err != nil {
			log.Println("reconcile:", err)
			return
		}
		type lost struct {
			in      Job
			run     string
			started bool
		}
		var all []lost
		for rows.Next() {
			var l lost
			if rows.Scan(&l.in, &l.run, &l.started) == nil {
				all = append(all, l)
			}
		}
		rows.Close()
		for _, l := range all {
			if l.run != "" {
				st, err := client.Runs().GetStatus(ctx, l.run)
				if err == nil && st != nil {
					if *st == rest.V1TaskStatusFAILED {
						_ = event(l.in.JobID, "failed", nil)
					}
					continue // Hatchet has it: it is waiting or running
				}
				if err != nil && !strings.Contains(err.Error(), "404") && !strings.Contains(err.Error(), "not found") {
					continue // Hatchet cannot answer now: ask again later
				}
			}
			if l.started {
				continue
			}
			run, err := start(ctx, l.in)
			log.Println("reconcile: sent again", l.in.JobID, "old run", l.run, "new run", run, err)
			_ = event(l.in.JobID, "requeued", map[string]string{"lost_run": l.run})
		}
	}
	if os.Getenv("RECONCILE") != "" {
		go func() {
			for range time.Tick(5 * time.Second) {
				reconcile()
			}
		}()
	}

	mux := http.NewServeMux()
	reply := func(w http.ResponseWriter, v any, err error) {
		if err != nil {
			http.Error(w, err.Error(), 500)
			return
		}
		w.Header().Set("Content-Type", "application/json")
		_ = json.NewEncoder(w).Encode(v)
	}
	mux.HandleFunc("GET /health", func(w http.ResponseWriter, r *http.Request) { reply(w, "ok", nil) })
	mux.HandleFunc("POST /jobs", func(w http.ResponseWriter, r *http.Request) {
		var in Job
		if err := json.NewDecoder(r.Body).Decode(&in); err != nil {
			http.Error(w, err.Error(), 400)
			return
		}
		b := make([]byte, 6)
		_, _ = rand.Read(b)
		in.JobID = hex.EncodeToString(b)
		if in.Key == "" {
			in.Key = in.JobID
		}
		if in.Priority == 0 {
			in.Priority = 1
		}
		raw, _ := json.Marshal(in)
		if _, err := db.Exec(r.Context(), `insert into jobs(id,key,usr,mode,input) values($1,$2,$3,$4,$5)`, in.JobID, in.Key, in.User, in.Mode, raw); err != nil {
			reply(w, nil, err)
			return
		}
		if err := event(in.JobID, "queued", nil); err != nil {
			reply(w, nil, err)
			return
		}
		run, err := start(r.Context(), in)
		reply(w, map[string]string{"job": in.JobID, "key": in.Key, "run": run}, err)
	})
	mux.HandleFunc("DELETE /jobs/{id}", func(w http.ResponseWriter, r *http.Request) {
		var run string
		if err := db.QueryRow(r.Context(), `select run_id from jobs where id=$1`, r.PathValue("id")).Scan(&run); err != nil {
			reply(w, nil, err)
			return
		}
		ids := []uuid.UUID{uuid.MustParse(run)}
		_, err := client.Runs().Cancel(r.Context(), rest.V1CancelTaskRequest{ExternalIds: &ids})
		if err == nil {
			err = event(r.PathValue("id"), "cancel_requested", nil)
		}
		reply(w, "ok", err)
	})
	mux.HandleFunc("POST /events", func(w http.ResponseWriter, r *http.Request) {
		var e struct {
			Job, Stage, Node, Attempt string
			At                        float64
			Info                      json.RawMessage
		}
		if err := json.NewDecoder(r.Body).Decode(&e); err != nil {
			http.Error(w, err.Error(), 400)
			return
		}
		_, err := db.Exec(r.Context(), `insert into events(job,stage,node,attempt,at,info) values($1,$2,$3,$4,to_timestamp($5),$6)`, e.Job, e.Stage, e.Node, e.Attempt, e.At, e.Info)
		reply(w, "ok", err)
	})
	// The first result for a key wins; a late second attempt is refused and recorded.
	mux.HandleFunc("PUT /results/{key}", func(w http.ResponseWriter, r *http.Request) {
		var e struct {
			Job, Attempt, Node string
			Payload            json.RawMessage
		}
		if err := json.NewDecoder(r.Body).Decode(&e); err != nil {
			http.Error(w, err.Error(), 400)
			return
		}
		tag, err := db.Exec(r.Context(), `insert into results(key,job,attempt,node,payload) values($1,$2,$3,$4,$5) on conflict do nothing`, r.PathValue("key"), e.Job, e.Attempt, e.Node, e.Payload)
		if err == nil && tag.RowsAffected() == 0 {
			_, err = db.Exec(r.Context(), `insert into refused(key,job,attempt,node) values($1,$2,$3,$4)`, r.PathValue("key"), e.Job, e.Attempt, e.Node)
		}
		if err == nil && tag.RowsAffected() == 1 {
			// The next step belongs to the control plane, not to a parent workflow (a "direct" job).
			_, err = db.Exec(r.Context(), `insert into events(job,stage,node,at) select id,'completed','control',now() from jobs where id=$1 and (input->>'direct')::bool`, e.Job)
		}
		reply(w, map[string]bool{"accepted": err == nil && tag.RowsAffected() == 1}, err)
	})
	mux.HandleFunc("PUT /calls/{key}", func(w http.ResponseWriter, r *http.Request) {
		var e struct{ Call, Provider string }
		if err := json.NewDecoder(r.Body).Decode(&e); err != nil {
			http.Error(w, err.Error(), 400)
			return
		}
		_, err := db.Exec(r.Context(), `insert into calls(key,call_id,provider) values($1,$2,$3) on conflict(key) do update set call_id=excluded.call_id, at=now()`, r.PathValue("key"), e.Call, e.Provider)
		reply(w, "ok", err)
	})
	mux.HandleFunc("GET /calls/{key}", func(w http.ResponseWriter, r *http.Request) {
		var id string
		_ = db.QueryRow(r.Context(), `select call_id from calls where key=$1`, r.PathValue("key")).Scan(&id)
		reply(w, map[string]string{"call": id}, nil)
	})
	token := "Bearer " + os.Getenv("NODE_TOKEN")
	log.Println("control plane on :18090")
	must(http.ListenAndServe(":18090", http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path != "/health" && r.Header.Get("Authorization") != token {
			http.Error(w, "unauthorized", 401)
			return
		}
		mux.ServeHTTP(w, r)
	})))
}
