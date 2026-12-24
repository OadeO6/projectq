// Package processing is the first module of the backend (decision 0015): uploads, Jobs, Work, Recognitions and
// Renderings. The design documents call it the control plane.
//
// Service is all that the entry points and other modules may use. The insides are in processing/internal, which Go lets
// nobody else import, and the tables are in the Postgres schema "processing", which nobody else reads.
package processing

import (
	"context"
	"io"

	hatchet "github.com/hatchet-dev/hatchet/sdks/go"

	"projectq/backend/internal/config"
	"projectq/backend/internal/processing/internal/dispatch"
)

// Service is the module's one door.
type Service struct {
	hatchet *hatchet.Client
}

// New prepares the module. The warnings of Hatchet's SDK go to sdkLog.
func New(h config.Hatchet, sdkLog io.Writer) (*Service, error) {
	c, err := dispatch.Connect(h, sdkLog)
	if err != nil {
		return nil, err
	}
	return &Service{hatchet: c}, nil
}

// CheckHatchet says whether work can be sent and followed right now.
func (s *Service) CheckHatchet(ctx context.Context) error { return dispatch.Check(ctx, s.hatchet) }
