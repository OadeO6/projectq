package contract

import (
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/google/go-cmp/cmp"
)

const examples = "../../../packages/contracts/examples"

// both reads a document as T and writes it again.
func both[T Message](doc []byte) ([]byte, error) {
	v, err := Read[T](doc)
	if err != nil {
		return nil, err
	}
	return json.Marshal(v)
}

var types = map[string]func([]byte) ([]byte, error){
	"recognition":           both[Recognition],
	"tasks.prepare_input":   both[PrepareInput],
	"tasks.recognize_input": both[RecognizeInput],
	"tasks.render_input":    both[RenderInput],
	"node.start":            both[Start],
	"node.unwanted":         both[Unwanted],
	"node.prepare_order":    both[PrepareOrder],
	"node.recognize_order":  both[RecognizeOrder],
	"node.render_order":     both[RenderOrder],
	"node.call":             both[Call],
	"node.progress":         both[Progress],
	"node.prepare_result":   both[PrepareResult],
	"node.recognize_result": both[RecognizeResult],
	"node.render_result":    both[RenderResult],
	"node.failure":          both[Failure],
	"node.receipt":          both[Receipt],
}

// Not read here: tasks.output is only shown on Hatchet's dashboard; captions and api.* are in internal/httpapi.
var elsewhere = map[string]bool{"tasks.output": true, "captions": true}

func TestEveryContractIsTestedSomewhere(t *testing.T) {
	dirs, err := os.ReadDir(examples)
	if err != nil {
		t.Fatal(err)
	}
	for _, d := range dirs {
		if types[d.Name()] == nil && !elsewhere[d.Name()] && !strings.HasPrefix(d.Name(), "api.") {
			t.Errorf("nothing in Go reads the examples of %s", d.Name())
		}
	}
}

func TestGoodExamplesComeBackUnchanged(t *testing.T) {
	for name, read := range types {
		for file, doc := range files(t, name, "good") {
			t.Run(name+"/"+file, func(t *testing.T) {
				out, err := read(doc)
				if err != nil {
					t.Fatal(err)
				}
				if d := cmp.Diff(anything(t, doc), anything(t, out)); d != "" {
					t.Errorf("changed on the way through (-was +is):\n%s", d)
				}
			})
		}
	}
}

func TestWrongExamplesAreRefusedWhereTheyAreWrong(t *testing.T) {
	for name, read := range types {
		for file, b := range files(t, name, "wrong") {
			t.Run(name+"/"+file, func(t *testing.T) {
				var x struct {
					At       string          `json:"at"`
					Rule     bool            `json:"rule"`
					Document json.RawMessage `json:"document"`
				}
				if err := json.Unmarshal(b, &x); err != nil {
					t.Fatal(err)
				}
				_, err := read(x.Document)
				var r *Refused
				if !errors.As(err, &r) {
					t.Fatalf("taken, or failed otherwise: %v", err)
				}
				if !x.Rule && r.At != x.At {
					t.Errorf("refused at %q, but it is wrong at %q: %v", r.At, x.At, err)
				}
			})
		}
	}
}

func TestARefusalDoesNotRepeatTheDocument(t *testing.T) {
	_, err := Read[Call]([]byte(`{"provider": "modal", "id": 7, "x": "https://bucket/secret-signature"}`))
	if err == nil || strings.Contains(err.Error(), "secret") {
		t.Errorf("got %v", err)
	}
	for _, doc := range []string{`{"provider": "modal"`, `{} {}`, ``, `null`} {
		if _, err := Read[Call]([]byte(doc)); err == nil {
			t.Errorf("%q was taken", doc)
		}
	}
}

func files(t *testing.T, name, which string) map[string][]byte {
	t.Helper()
	paths, err := filepath.Glob(filepath.Join(examples, name, which, "*.json"))
	if err != nil || len(paths) == 0 {
		t.Fatalf("%s has no %s examples (%v)", name, which, err)
	}
	out := map[string][]byte{}
	for _, p := range paths {
		b, err := os.ReadFile(p)
		if err != nil {
			t.Fatal(err)
		}
		out[strings.TrimSuffix(filepath.Base(p), ".json")] = b
	}
	return out
}

func anything(t *testing.T, b []byte) any {
	t.Helper()
	var v any
	if err := json.Unmarshal(b, &v); err != nil {
		t.Fatal(err)
	}
	return v
}
