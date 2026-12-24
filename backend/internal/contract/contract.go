// Package contract holds the Go types of what the backend exchanges with the workers: the tasks that travel through
// Hatchet, a worker's reports, and the Recognition. The exact shapes are the schemas in packages/contracts; the public
// API's types are generated in internal/httpapi.
package contract

import (
	"bytes"
	"encoding/json"
	"errors"
	"fmt"
	"io/fs"
	"path"
	"strings"
	"sync"

	"github.com/santhosh-tekuri/jsonschema/v6"

	"projectq/contracts"
)

// Message is a document with a schema. The method names it: "node.schema.json#/$defs/start".
type Message interface{ schema() string }

// ruled is a Message with rules its schema cannot say.
type ruled interface{ rules() error }

// Read holds a document from outside against its schema and its rules, then decodes it. The error says what is wrong and
// where, without repeating the document: it may hold a signed address.
func Read[T Message](doc []byte) (T, error) {
	var out T
	s, err := compiled(out.schema())
	if err != nil {
		return out, err
	}
	v, err := jsonschema.UnmarshalJSON(bytes.NewReader(doc))
	if err != nil {
		return out, &Refused{Why: "not JSON"}
	}
	if err := s.Validate(v); err != nil {
		var ve *jsonschema.ValidationError
		if errors.As(err, &ve) {
			return out, refusal(ve)
		}
		return out, err
	}
	if err := json.Unmarshal(doc, &out); err != nil {
		return out, &Refused{Why: "a number does not fit"}
	}
	if r, ok := any(out).(ruled); ok {
		if err := r.rules(); err != nil {
			return out, &Refused{Why: err.Error()}
		}
	}
	return out, nil
}

// Refused says why a document is not taken.
type Refused struct {
	At  string // a JSON pointer, "" for the whole document
	Why string
}

func (r *Refused) Error() string {
	if r.At == "" {
		return r.Why
	}
	return r.At + ": " + r.Why
}

// refusal picks the deepest cause: the others only repeat that something below them is wrong.
func refusal(e *jsonschema.ValidationError) *Refused {
	for len(e.Causes) > 0 {
		e = e.Causes[0]
	}
	at := ""
	for _, p := range e.InstanceLocation {
		at += "/" + p
	}
	// Only which rule was broken: the library's sentence can contain the value.
	return &Refused{At: at, Why: "breaks " + strings.Join(e.ErrorKind.KeywordPath(), "/")}
}

var schemas = struct {
	sync.Mutex
	compiler *jsonschema.Compiler
}{}

func compiled(ref string) (*jsonschema.Schema, error) {
	schemas.Lock()
	defer schemas.Unlock()
	if schemas.compiler == nil {
		c := jsonschema.NewCompiler()
		files, err := fs.Glob(contracts.Schemas, "schemas/*.json")
		if err != nil {
			return nil, err
		}
		for _, f := range files {
			b, err := contracts.Schemas.ReadFile(f)
			if err != nil {
				return nil, err
			}
			doc, err := jsonschema.UnmarshalJSON(bytes.NewReader(b))
			if err != nil {
				return nil, fmt.Errorf("%s: %w", f, err)
			}
			if err := c.AddResource(base+path.Base(f), doc); err != nil {
				return nil, fmt.Errorf("%s: %w", f, err)
			}
		}
		schemas.compiler = c
	}
	return schemas.compiler.Compile(base + ref) // it remembers what it compiled
}

const base = "https://projectq.invalid/" // the schemas name each other by file name; nothing is fetched
