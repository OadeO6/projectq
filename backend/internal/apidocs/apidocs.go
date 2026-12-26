// Package apidocs is the page that shows what the backend answers and lets one try it: Swagger UI, /docs on the internal
// side (docs/api.md, "Reading and trying it").
//
// Everything it needs is inside the program. We take Swagger UI's files from swaggest/swgui, and not its page: that one
// needs inline scripts, which our policy forbids.
package apidocs

import (
	"bytes"
	"compress/gzip"
	"crypto/sha256"
	_ "embed"
	"fmt"
	"io"
	"net/http"
	"time"

	"github.com/go-chi/chi/v5"
	"github.com/go-chi/chi/v5/middleware"
	"github.com/swaggest/swgui/v5/static"
)

var (
	//go:embed index.html
	index []byte
	//go:embed init.js
	start []byte
)

// Path is where the page is mounted.
const Path = "/docs"

// policy lets the page load and call only where it came from. Swagger UI's icons are data: addresses.
// WebKit, Safari's engine, notes inline styles in its console; the page looks the same with them allowed (2026-12-26).
const policy = "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; " +
	"connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"

// New serves the page for what the routers answer now, as the contract and service.json describe it. Call it when they
// have all their routes, and mount it at Path, where strangers do not reach: it has no login.
func New(build string, contract []byte, routers ...chi.Routes) (http.Handler, error) {
	api, err := document(build, contract, routers...)
	if err != nil {
		return nil, fmt.Errorf("apidocs: %w", err)
	}
	css, err := unpacked("swagger-ui.css.gz")
	if err != nil {
		return nil, err
	}
	bundle, err := unpacked("swagger-ui-bundle.js.gz")
	if err != nil {
		return nil, err
	}
	icon, err := static.FS.ReadFile("favicon-32x32.png")
	if err != nil {
		return nil, fmt.Errorf("apidocs: %w", err)
	}

	r := chi.NewRouter()
	// The outer router's GetHead does not see the root of a mounted one. The script is 1.4 MB: it travels packed.
	r.Use(middleware.GetHead, middleware.Compress(5))
	page := file("text/html; charset=utf-8", index)
	r.Get("/", func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path == Path { // the page names its files relative to itself
			http.Redirect(w, r, Path+"/", http.StatusPermanentRedirect)
			return
		}
		page(w, r)
	})
	r.Get("/init.js", file("text/javascript; charset=utf-8", start))
	r.Get("/openapi.json", file("application/json", api))
	r.Get("/swagger-ui.css", file("text/css; charset=utf-8", css))
	r.Get("/swagger-ui-bundle.js", file("text/javascript; charset=utf-8", bundle))
	r.Get("/favicon-32x32.png", file("image/png", icon))
	return r, nil
}

func unpacked(name string) ([]byte, error) {
	f, err := static.FS.Open(name)
	if err != nil {
		return nil, fmt.Errorf("apidocs: %w", err)
	}
	defer func() { _ = f.Close() }()
	z, err := gzip.NewReader(f)
	if err != nil {
		return nil, fmt.Errorf("apidocs: %s: %w", name, err)
	}
	b, err := io.ReadAll(z)
	if err != nil {
		return nil, fmt.Errorf("apidocs: %s: %w", name, err)
	}
	return b, nil
}

// file answers with a file that changes only with the program: a browser asks each time whether it still has the same.
func file(kind string, body []byte) http.HandlerFunc {
	tag := fmt.Sprintf(`W/"%x"`, sha256.Sum256(body))
	return func(w http.ResponseWriter, r *http.Request) {
		r.Header.Del("Range") // a part of what is packed afterwards would be the wrong part
		h := w.Header()
		h.Set("Content-Type", kind)
		h.Set("Cache-Control", "no-cache")
		h.Set("ETag", tag)
		h.Set("Content-Security-Policy", policy)
		h.Set("X-Content-Type-Options", "nosniff")
		h.Set("Referrer-Policy", "no-referrer")
		http.ServeContent(w, r, "", time.Time{}, bytes.NewReader(body))
	}
}
