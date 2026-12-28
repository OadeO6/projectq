package httpapi

import (
	"bytes"
	"errors"
	"fmt"
	"io"
	"net"
	"net/http"
	"strings"

	"github.com/getkin/kin-openapi/openapi3"
	"github.com/getkin/kin-openapi/openapi3filter"
	"github.com/getkin/kin-openapi/routers"
	"github.com/go-chi/chi/v5"

	"projectq/contracts"
)

// checked holds every request against the contract before a handler sees it (decision 0016). chi has found the route
// already, so the library's own router, and the middleware that brings it, are not needed.
func checked() (func(http.Handler) http.Handler, error) {
	doc, err := openapi3.NewLoader().LoadFromData(contracts.API)
	if err != nil {
		return nil, fmt.Errorf("the contract: %w", err)
	}
	options := &openapi3filter.Options{
		AuthenticationFunc:  openapi3filter.NoopAuthenticationFunc, // known has let them in
		SkipSettingDefaults: true,                                  // it would write the body anew
	}
	return func(next http.Handler) http.Handler {
		return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			at := chi.RouteContext(r.Context())
			path, method := at.RoutePattern(), at.RouteMethod // for a HEAD this is GET
			item := doc.Paths.Value(path)
			if item == nil || item.GetOperation(method) == nil {
				panic(fmt.Sprintf("%s %s is not in the contract", method, path))
			}
			// Read here and not by the library: a body that did not arrive whole and one that is not whole JSON give it the same
			// error, and only the first is worth saying again.
			body, err := io.ReadAll(r.Body)
			if err != nil {
				unread(w, err)
				return
			}
			r.Body = io.NopCloser(bytes.NewReader(body))
			given := make(map[string]string, len(at.URLParams.Keys))
			for i, name := range at.URLParams.Keys {
				given[name] = at.URLParams.Values[i]
			}
			if err := openapi3filter.ValidateRequest(r.Context(), &openapi3filter.RequestValidationInput{Request: r, PathParams: given, Options: options,
				Route: &routers.Route{Spec: doc, Path: path, PathItem: item, Method: method, Operation: item.GetOperation(method)}}); err != nil {
				badRequest(w, r, err)
				return
			}
			next.ServeHTTP(w, r)
		})
	}, nil
}

// badRequest says which rule of the contract a request breaks, and where. The library's own text would repeat the whole
// schema and what was sent.
func badRequest(w http.ResponseWriter, _ *http.Request, err error) {
	refuse(w, http.StatusBadRequest, Error{Code: "bad_request", Message: broken(err)})
}

// unread: the body is too large, or it is wrongly sent, or it did not come to its end because the line or one of the two
// machines is slow. Only then nothing is wrong with the request: a caller that heard bad_request would not send it again.
func unread(w http.ResponseWriter, err error) {
	var large *http.MaxBytesError
	if errors.As(err, &large) {
		refuse(w, http.StatusRequestEntityTooLarge, Error{Code: "too_big", Message: "the request is too large: a file goes to the job's upload address"})
		return
	}
	var slow net.Error
	if errors.Is(err, io.ErrUnexpectedEOF) || errors.As(err, &slow) && slow.Timeout() {
		refuse(w, http.StatusRequestTimeout, Error{Code: "request_incomplete", Message: "the request did not arrive whole in time: send it again", Retryable: true})
		return
	}
	refuse(w, http.StatusBadRequest, Error{Code: "bad_request", Message: "the body cannot be read: is its length or its encoding wrong?"})
}

func broken(err error) string {
	var request *openapi3filter.RequestError
	var schema *openapi3.SchemaError
	where, what := "the request", "breaks the contract"
	if errors.As(err, &request) {
		if where = "the body"; request.Parameter != nil {
			where = request.Parameter.Name
		}
		if request.Reason != "" {
			what = request.Reason
		}
	}
	if errors.As(err, &schema) {
		if at := schema.JSONPointer(); len(at) > 0 {
			where = strings.Join(at, ".")
		}
		if what = schema.Reason; what == "" { // the library has no words for "not": file and audio together
			what = "breaks the rule \"" + schema.SchemaField + "\" of the contract: see its description there"
		}
	}
	return where + ": " + what
}
