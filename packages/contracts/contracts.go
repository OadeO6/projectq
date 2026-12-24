// Package contracts carries the schemas of this folder into Go programs. It holds no types: each side writes its own and
// proves them on the examples (docs/code-structure.md, "The contracts").
package contracts

import "embed"

// Schemas holds schemas/*.json.
//
//go:embed schemas/*.json
var Schemas embed.FS

// API is the OpenAPI document.
//
//go:embed openapi/api.json
var API []byte
