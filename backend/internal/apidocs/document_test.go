package apidocs

import (
	"encoding/json"
	"net/http"
	"slices"
	"strings"
	"testing"

	"github.com/getkin/kin-openapi/openapi3"
	"github.com/go-chi/chi/v5"
	"github.com/google/go-cmp/cmp"

	"projectq/contracts"
)

// answers is a router with these calls.
func answers(calls ...string) chi.Router {
	r := chi.NewRouter()
	for _, call := range calls {
		verb, path, _ := strings.Cut(call, " ")
		r.Method(verb, path, http.NotFoundHandler())
	}
	return r
}

func described(t *testing.T, routers ...chi.Routes) (openapi, string) {
	t.Helper()
	b, err := document("1262c40", contracts.API, routers...)
	if err != nil {
		t.Fatal(err)
	}
	doc, err := openapi3.NewLoader().LoadFromData(b)
	if err != nil {
		t.Fatal(err)
	}
	if err := doc.Validate(t.Context()); err != nil { // whole, with its examples
		t.Error(err)
	}
	var out openapi
	if err := json.Unmarshal(b, &out); err != nil {
		t.Fatal(err)
	}
	return out, string(b)
}

func names(o object) (out []string) {
	for _, m := range o {
		out = append(out, m.name)
	}
	return out
}

func TestAPlannedCallIsNotShown(t *testing.T) {
	doc, all := described(t, answers("GET /healthz"), answers("GET /healthz", "GET /readyz", "GET /metrics"))
	if d := cmp.Diff([]string{"/healthz", "/readyz", "/metrics"}, names(doc.Paths)); d != "" {
		t.Error(d)
	}
	if d := cmp.Diff([]string{"Readiness"}, names(doc.Components["schemas"])); d != "" {
		t.Error(d)
	}
	if len(doc.Components) != 1 || doc.Security != nil || len(doc.Tags) != 1 || strings.Contains(all, "Job") || strings.Contains(all, "/v1/") {
		t.Errorf("something of the planned calls is left: %s", all)
	}
	if doc.Info.Version != "1262c40" {
		t.Errorf("the build is %q", doc.Info.Version)
	}
}

func TestABuiltCallIsShownWithWhatItNeeds(t *testing.T) {
	doc, _ := described(t, answers("GET /v1/capacity", "GET /v1/jobs/{id}"), answers("GET /healthz"))
	if d := cmp.Diff([]string{"/v1/jobs/{id}", "/v1/capacity", "/healthz"}, names(doc.Paths)); d != "" {
		t.Error(d)
	}
	var groups []string
	for _, g := range doc.Tags {
		groups = append(groups, g.Name)
	}
	if d := cmp.Diff([]string{"Jobs", "Capacity", "Service"}, groups); d != "" {
		t.Error(d)
	}
	schemas := names(doc.Components["schemas"])
	for name, want := range map[string]bool{"Capacity": true, "Job": true, "UploadAddress": true, "JobRequest": false, "SourceList": false} {
		if slices.Contains(schemas, name) != want {
			t.Errorf("%s: %v, in %v", name, !want, schemas)
		}
	}
	if string(doc.Security) != `[{"key":[]}]` || !slices.Contains(names(doc.Components["securitySchemes"]), "key") {
		t.Errorf("the key is not asked for: %s", doc.Security)
	}
}

// With every call built, the page shows the contract as it was written, in its order.
func TestAFinishedAPIIsTheContract(t *testing.T) {
	var contract openapi
	if err := json.Unmarshal(contracts.API, &contract); err != nil {
		t.Fatal(err)
	}
	var calls []string
	for _, path := range contract.Paths {
		var item object
		if err := json.Unmarshal(path.value, &item); err != nil {
			t.Fatal(err)
		}
		for _, part := range item {
			if slices.Contains(verbs, part.name) {
				calls = append(calls, strings.ToUpper(part.name)+" "+path.name)
			}
		}
	}
	doc, _ := described(t, answers(calls...))
	if !strings.Contains(doc.Info.Description, contract.Info.Description) {
		t.Errorf("the contract's general rules are not shown: %s", doc.Info.Description)
	}
	same := cmp.Transformer("json", func(o object) string {
		b, err := json.Marshal(o)
		if err != nil {
			t.Fatal(err)
		}
		return string(b)
	})
	if d := cmp.Diff(contract.Paths, doc.Paths, same); d != "" {
		t.Error(d)
	}
	for kind, all := range contract.Components {
		for _, name := range names(all) {
			// Sent or stored, not answered: they belong to the contract and to no call.
			if !slices.Contains(names(doc.Components[kind]), name) && !slices.Contains([]string{"CaptionFile", "Caption", "VerseWords", "Event"}, name) {
				t.Errorf("%s %s is not shown", kind, name)
			}
		}
	}
}

func TestOnePathCanBeHalfBuilt(t *testing.T) {
	const contract = `{"openapi": "3.0.3", "tags": [{"name": "Read"}, {"name": "Write"}], "paths": {"/v1/x": {
		"parameters": [], "get": {"tags": ["Read"]}, "post": {"tags": ["Write"]}}}}`
	b, err := document("x", []byte(contract), answers("GET /v1/x"))
	if err != nil {
		t.Fatal(err)
	}
	if s := string(b); !strings.Contains(s, `"/v1/x":{"parameters":[],"get":{"tags":["Read"]}}`) || strings.Contains(s, "Write") {
		t.Error(s)
	}
}

func TestAnAnsweredCallMustBeDescribed(t *testing.T) {
	for _, call := range []string{"GET /secret", "DELETE /healthz", "POST /v1/capacity"} {
		if _, err := New("x", contracts.API, answers("GET /healthz"), answers(call)); err == nil || !strings.Contains(err.Error(), call) {
			t.Errorf("%s: %v", call, err)
		}
	}
}
