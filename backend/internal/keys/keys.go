// Package keys says who is calling, by the key they show: callers of the API and our own workers (docs/security.md).
//
// Each list is a file, one line for each key: a name, a space, and the SHA-256 of the key in hex. So the file gives no key
// away. A name may have several keys: that is how one is replaced while the other still works. The file is read at every
// use, so a line that is added or taken out counts at once.
package keys

import (
	"bufio"
	"bytes"
	"crypto/sha256"
	"crypto/subtle"
	"encoding/hex"
	"errors"
	"fmt"
	"net/http"
	"os"
	"strings"
)

// List is the path of the file.
type List string

// ErrUnknown: no key, or one that is not on the list.
var ErrUnknown = errors.New("the key is missing or not known")

type entry struct {
	name string
	hash []byte
}

// Check reads the list, for the start of the program: a broken one is a mistake of whoever set it up.
func (l List) Check() error {
	all, err := l.read()
	if err == nil && len(all) == 0 {
		err = fmt.Errorf("keys: %s has none", string(l))
	}
	return err
}

// Who is the name of whoever sent a request, by its header "Authorization: Bearer <key>". Any error but ErrUnknown is ours:
// the list cannot be read, and nobody is let in.
func (l List) Who(r *http.Request) (string, error) {
	all, err := l.read()
	if err != nil {
		return "", err
	}
	kind, key, _ := strings.Cut(r.Header.Get("Authorization"), " ")
	if !strings.EqualFold(kind, "Bearer") || key == "" {
		return "", ErrUnknown
	}
	shown := sha256.Sum256([]byte(key))
	for _, e := range all {
		if subtle.ConstantTimeCompare(shown[:], e.hash) == 1 {
			return e.name, nil
		}
	}
	return "", ErrUnknown
}

func (l List) read() ([]entry, error) {
	b, err := os.ReadFile(string(l))
	if err != nil {
		return nil, fmt.Errorf("keys: %w", err)
	}
	var all []entry
	lines := bufio.NewScanner(bytes.NewReader(b))
	for n := 1; lines.Scan(); n++ {
		line := strings.TrimSpace(lines.Text())
		if line == "" || line[0] == '#' {
			continue
		}
		parts := strings.Fields(line)
		if len(parts) != 2 {
			return nil, l.wrong(n)
		}
		hash, err := hex.DecodeString(parts[1])
		if err != nil || len(hash) != sha256.Size {
			return nil, l.wrong(n)
		}
		all = append(all, entry{parts[0], hash})
	}
	return all, lines.Err()
}

// wrong does not quote the line: it may be a key that somebody put there by mistake.
func (l List) wrong(line int) error {
	return fmt.Errorf("keys: line %d of %s is not a name and a SHA-256", line, string(l))
}
