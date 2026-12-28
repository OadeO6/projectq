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
	"strconv"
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
//
// What is decoded is what was checked. encoding/json alone would not give that: it takes "DURATION" for "duration", and
// joins a field given twice, so a document could show the schema one value and hand us another.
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
	if err := plainNames(v, ""); err != nil {
		return out, err
	}
	checked, err := json.Marshal(v)
	if err != nil {
		return out, err
	}
	if err := json.Unmarshal(checked, &out); err != nil {
		return out, &Refused{Why: "a number does not fit"}
	}
	if r, ok := any(out).(ruled); ok {
		if err := r.rules(); err != nil {
			return out, &Refused{Why: err.Error()}
		}
	}
	return out, nil
}

// plainNames refuses a field that encoding/json could take for another one. Ours are all in lower case.
func plainNames(v any, at string) error {
	switch v := v.(type) {
	case map[string]any:
		for name, inner := range v {
			for _, c := range name {
				if c >= 'A' && c <= 'Z' || c > 127 {
					return &Refused{At: at, Why: "a field name that is not in lower case"}
				}
			}
			if err := plainNames(inner, at+"/"+name); err != nil {
				return err
			}
		}
	case []any:
		for i, inner := range v {
			if err := plainNames(inner, at+"/"+strconv.Itoa(i)); err != nil {
				return err
			}
		}
	}
	return nil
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
		c.AssertFormat() // a time must exist: not the 31st of February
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

// FileCodes are the codes of a failure that say what is wrong with a file: file_code in node.schema.json.
var FileCodes = sync.OnceValue(func() []string {
	var node struct {
		Defs struct {
			FileCode struct{ Enum []string } `json:"file_code"`
		} `json:"$defs"`
	}
	b, err := contracts.Schemas.ReadFile("schemas/node.schema.json")
	if err == nil {
		err = json.Unmarshal(b, &node)
	}
	if err != nil || len(node.Defs.FileCode.Enum) == 0 {
		panic(fmt.Sprintf("the schema that this program was built with names no file_code: %v", err))
	}
	return node.Defs.FileCode.Enum
})
