package apidocs

import (
	_ "embed"
	"encoding/json"
	"fmt"
	"net/http"
	"regexp"
	"slices"
	"strings"

	"github.com/go-chi/chi/v5"
)

// service describes what the backend answers beside the API: the health endpoints and the metrics.
//
//go:embed service.json
var service []byte

// openapi is what we read and write of an OpenAPI document. The parts we only pass on stay as they are.
type openapi struct {
	OpenAPI    string            `json:"openapi"`
	Info       info              `json:"info"`
	Servers    json.RawMessage   `json:"servers"`
	Security   json.RawMessage   `json:"security,omitempty"`
	Tags       []tag             `json:"tags"`
	Paths      object            `json:"paths"`
	Components map[string]object `json:"components,omitempty"` // by kind: schemas, parameters, ...
}

type info struct {
	Title       string `json:"title"`
	Version     string `json:"version"`
	Description string `json:"description"`
}

type tag struct {
	Name        string `json:"name"`
	Description string `json:"description"`
}

var (
	verbs     = []string{"get", "put", "post", "delete", "options", "head", "patch", "trace"}
	reference = regexp.MustCompile(`"#/components/([^/"]+)/([^"]+)"`)
)

// document describes the calls that the routers answer, and nothing else: a call of the contract that is not built yet
// is left out, with everything that only it needs. An answered call that nobody described is an error, so that the page
// and the backend cannot part.
func document(build string, contract []byte, routers ...chi.Routes) ([]byte, error) {
	var api, out openapi
	if err := json.Unmarshal(contract, &api); err != nil {
		return nil, fmt.Errorf("the contract: %w", err)
	}
	if err := json.Unmarshal(service, &out); err != nil {
		return nil, fmt.Errorf("service.json: %w", err)
	}
	described := map[string]bool{} // by call, "GET /healthz": false until its description is found
	for _, r := range routers {
		if err := chi.Walk(r, func(verb, path string, _ http.Handler, _ ...func(http.Handler) http.Handler) error {
			described[verb+" "+path] = false
			return nil
		}); err != nil {
			return nil, err
		}
	}

	ofAPI, groups, err := answered(api.Paths, described)
	if err != nil {
		return nil, fmt.Errorf("the contract: %w", err)
	}
	ofService, more, err := answered(out.Paths, described)
	if err != nil {
		return nil, fmt.Errorf("service.json: %w", err)
	}
	var unknown []string
	for call, found := range described {
		if !found {
			unknown = append(unknown, call)
		}
	}
	if len(unknown) > 0 {
		slices.Sort(unknown)
		return nil, fmt.Errorf("answered, but neither in the contract nor in service.json: %s", strings.Join(unknown, ", "))
	}

	out.Info.Version = build
	out.Paths = slices.Concat(ofAPI, ofService)
	out.Tags = slices.DeleteFunc(slices.Concat(api.Tags, out.Tags), func(t tag) bool {
		return !slices.Contains(groups, t.Name) && !slices.Contains(more, t.Name)
	})
	for kind, all := range api.Components {
		out.Components[kind] = slices.Concat(out.Components[kind], all)
	}
	keys := out.Components["securitySchemes"]
	if out.Components, err = needed(out.Paths, out.Components); err != nil {
		return nil, err
	}
	if len(ofAPI) > 0 { // without a call of the API there is no key to ask for, and its general rules say nothing
		out.Security = api.Security
		out.Components["securitySchemes"] = keys
		out.Info.Description += "\n\n" + api.Info.Description
	}
	return json.Marshal(out)
}

// answered keeps the calls that are answered, marks them as described, and names their groups.
func answered(paths object, described map[string]bool) (kept object, groups []string, err error) {
	for _, path := range paths {
		var item object
		if err := json.Unmarshal(path.value, &item); err != nil {
			return nil, nil, fmt.Errorf("%s: %w", path.name, err)
		}
		calls := 0
		item = item.only(func(part string) bool { // beside the calls stands what they share, such as parameters
			if !slices.Contains(verbs, part) {
				return true
			}
			call := strings.ToUpper(part) + " " + path.name
			_, is := described[call]
			if is {
				described[call] = true
				calls++
			}
			return is
		})
		if calls == 0 {
			continue
		}
		for _, part := range item {
			var says struct{ Tags []string }
			if slices.Contains(verbs, part.name) {
				if err := json.Unmarshal(part.value, &says); err != nil {
					return nil, nil, fmt.Errorf("%s %s: %w", part.name, path.name, err)
				}
			}
			groups = append(groups, says.Tags...)
		}
		if path.value, err = json.Marshal(item); err != nil {
			return nil, nil, err
		}
		kept = append(kept, path)
	}
	return kept, groups, nil
}

// needed keeps the components that the paths name, and those that they name in turn.
func needed(paths object, all map[string]object) (map[string]object, error) {
	named := map[string]bool{} // "schemas/Job"
	look := make([]json.RawMessage, 0, len(paths))
	for _, p := range paths {
		look = append(look, p.value)
	}
	for ; len(look) > 0; look = look[1:] {
		for _, m := range reference.FindAllSubmatch(look[0], -1) {
			kind, name := string(m[1]), string(m[2])
			if named[kind+"/"+name] {
				continue
			}
			found := all[kind].only(func(n string) bool { return n == name })
			if len(found) != 1 {
				return nil, fmt.Errorf("%s is named and not there", m[0])
			}
			named[kind+"/"+name] = true
			look = append(look, found[0].value)
		}
	}
	out := map[string]object{}
	for kind, o := range all {
		if kept := o.only(func(name string) bool { return named[kind+"/"+name] }); len(kept) > 0 {
			out[kind] = kept
		}
	}
	return out, nil
}
