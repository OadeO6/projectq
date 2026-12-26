package apidocs

import (
	"compress/gzip"
	"io"
	"net/http"
	"net/http/httptest"
	"regexp"
	"strings"
	"sync"
	"testing"

	"github.com/go-chi/chi/v5"

	"projectq/contracts"
)

var mounted = sync.OnceValues(func() (http.Handler, error) {
	docs, err := New(contracts.API)
	r := chi.NewRouter()
	if err == nil {
		r.Mount(Path, docs)
	}
	return r, err
})

func ask(t *testing.T, path string, headers ...string) *httptest.ResponseRecorder {
	t.Helper()
	r, err := mounted()
	if err != nil {
		t.Fatal(err)
	}
	req := httptest.NewRequest("GET", path, nil)
	for i := 0; i < len(headers); i += 2 {
		req.Header.Set(headers[i], headers[i+1])
	}
	w := httptest.NewRecorder()
	r.ServeHTTP(w, req)
	return w
}

func TestThePageHasAllItNeedsAndNothingFromOutside(t *testing.T) {
	page := ask(t, "/docs/").Body.String()
	kinds := map[string]string{"css": "text/css", "js": "text/javascript", "json": "application/json", "png": "image/png"}
	named := regexp.MustCompile(`(?:src|href)="([^"]+)"`).FindAllStringSubmatch(page, -1)
	if len(named) != 5 {
		t.Errorf("%d files named in the page", len(named))
	}
	for _, n := range named {
		if strings.Contains(n[1], "/") {
			t.Errorf("%s is not beside the page", n[1])
		}
		r := ask(t, "/docs/"+n[1])
		ext := n[1][strings.LastIndex(n[1], ".")+1:]
		if r.Code != 200 || !strings.HasPrefix(r.Header().Get("Content-Type"), kinds[ext]) || r.Body.Len() < 100 {
			t.Errorf("%s: %d %s", n[1], r.Code, r.Header().Get("Content-Type"))
		}
	}
	if regexp.MustCompile(`<script>|<style|style=|\son\w+=|https?://`).MatchString(page) {
		t.Error("the policy would block a part of the page")
	}
	if s := ask(t, "/docs/init.js").Body.String(); !strings.Contains(s, `validatorUrl: "none"`) || !strings.Contains(s, "persistAuthorization: false") {
		t.Error("the page would tell others its address, or keep a key")
	}
}

func TestTheDocumentIsTheContract(t *testing.T) {
	if ask(t, "/docs/openapi.json").Body.String() != string(contracts.API) {
		t.Error("changed on the way")
	}
}

func TestHowItIsAnswered(t *testing.T) {
	r := ask(t, "/docs/")
	for name, want := range map[string]string{"Content-Security-Policy": "default-src 'none'; script-src 'self';", "X-Content-Type-Options": "nosniff",
		"Referrer-Policy": "no-referrer", "Cache-Control": "no-cache"} {
		if got := r.Header().Get(name); !strings.HasPrefix(got, want) {
			t.Errorf("%s: %q", name, got)
		}
	}
	if r := ask(t, "/docs"); r.Code != http.StatusPermanentRedirect || r.Header().Get("Location") != "/docs/" {
		t.Errorf("/docs: %d %s", r.Code, r.Header().Get("Location"))
	}
	for _, path := range []string{"/docs/swagger-ui.js", "/docs/index.html", "/docs/../metrics"} {
		if r := ask(t, path); r.Code != 404 {
			t.Errorf("%s: %d", path, r.Code)
		}
	}
	// The script is large: it travels packed, and only once.
	const script = "/docs/swagger-ui-bundle.js"
	plain := ask(t, script)
	packed := ask(t, script, "Accept-Encoding", "gzip")
	if packed.Header().Get("Content-Encoding") != "gzip" {
		t.Fatal("not packed")
	}
	z, err := gzip.NewReader(packed.Body)
	if err != nil {
		t.Fatal(err)
	}
	if b, err := io.ReadAll(z); err != nil || string(b) != plain.Body.String() {
		t.Errorf("another script when packed: %v", err)
	}
	if again := ask(t, script, "Accept-Encoding", "gzip", "If-None-Match", plain.Header().Get("ETag")); again.Code != http.StatusNotModified {
		t.Errorf("sent again: %d", again.Code)
	}
}
