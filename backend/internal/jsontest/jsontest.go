// Package jsontest reads JSON for tests.
package jsontest

import (
	"encoding/json"
	"testing"
)

// Any is what a document says, whatever its shape: to compare two of them, or to hold one against a schema.
func Any(t *testing.T, b []byte) (v any) {
	t.Helper()
	if err := json.Unmarshal(b, &v); err != nil {
		t.Fatal(err)
	}
	return v
}
