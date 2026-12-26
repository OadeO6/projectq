package httpapi

import (
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/getkin/kin-openapi/openapi3"
	"github.com/google/go-cmp/cmp"

	"projectq/contracts"
)

func both[T any](doc []byte) ([]byte, error) {
	var v T
	if err := json.Unmarshal(doc, &v); err != nil {
		return nil, err
	}
	return json.Marshal(v)
}

// The examples of the API, and the caption file as the API describes it, by the name of their schema.
var types = map[string]struct {
	dir  string
	both func([]byte) ([]byte, error)
}{
	"JobRequest":  {"api.JobRequest", both[JobRequest]},
	"Job":         {"api.Job", both[Job]},
	"ErrorAnswer": {"api.ErrorAnswer", both[ErrorAnswer]},
	"SourceList":  {"api.SourceList", both[SourceList]},
	"Capacity":    {"api.Capacity", both[Capacity]},
	"Event":       {"api.Event", both[Event]},
	"EventPage":   {"api.EventPage", both[EventPage]},
	"CaptionFile": {"captions", both[CaptionFile]},
}

// The generated types must hold every example unchanged, and the library that will check requests (decision 0016) must
// refuse the wrong ones.
func TestExamples(t *testing.T) {
	doc, err := openapi3.NewLoader().LoadFromData(contracts.API)
	if err != nil {
		t.Fatal(err)
	}
	if err := doc.Validate(t.Context()); err != nil { // the examples in it too
		t.Error(err)
	}
	// The docs page calls the API where the page is, and cmd/server passes on what begins with /v1/.
	if len(doc.Servers) != 1 || doc.Servers[0].URL != "/" {
		t.Errorf("the servers are %v", doc.Servers)
	}
	for path := range doc.Paths.Map() {
		if !strings.HasPrefix(path, "/v1/") {
			t.Errorf("%s could not be tried on the docs page", path)
		}
	}
	root := "../../../packages/contracts/examples"
	dirs, err := filepath.Glob(filepath.Join(root, "api.*"))
	if err != nil || len(dirs)+1 != len(types) {
		t.Errorf("%d folders of API examples, and %d types tested here (%v)", len(dirs), len(types)-1, err)
	}
	for name, x := range types {
		schema := doc.Components.Schemas[name].Value
		good, _ := filepath.Glob(filepath.Join(root, x.dir, "good", "*.json"))
		wrong, _ := filepath.Glob(filepath.Join(root, x.dir, "wrong", "*.json"))
		if len(good) == 0 || len(wrong) == 0 {
			t.Errorf("%s: %d good and %d wrong examples", name, len(good), len(wrong))
		}
		for _, p := range good {
			t.Run(name+"/"+filepath.Base(p), func(t *testing.T) {
				b := read(t, p)
				if err := schema.VisitJSON(anything(t, b)); err != nil {
					t.Error(err)
				}
				out, err := x.both(b)
				if err != nil {
					t.Fatal(err)
				}
				if d := cmp.Diff(anything(t, b), anything(t, out)); d != "" {
					t.Errorf("changed on the way through (-was +is):\n%s", d)
				}
			})
		}
		for _, p := range wrong {
			t.Run(name+"/"+filepath.Base(p), func(t *testing.T) {
				var w struct {
					Rule     string
					At       string
					Document any
				}
				if err := json.Unmarshal(read(t, p), &w); err != nil {
					t.Fatal(err)
				}
				if x.dir == "captions" && (w.Rule != "" || strings.HasSuffix(p, "neither-verse-nor-formula.json")) {
					t.Skip("the renderer's own schema and type refuse it; the API only describes the file")
				}
				if err := schema.VisitJSON(w.Document); err == nil {
					t.Error("taken")
				}
			})
		}
	}
}

func read(t *testing.T, path string) []byte {
	t.Helper()
	b, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	return b
}

func anything(t *testing.T, b []byte) any {
	t.Helper()
	var v any
	if err := json.Unmarshal(b, &v); err != nil {
		t.Fatal(err)
	}
	return v
}
