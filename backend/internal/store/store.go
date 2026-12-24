// Package store is the only code that talks to object storage. It speaks the S3 API only, so that the provider is
// configuration (record 0013). The credentials stay in the owner's file: it is looked at on every use, because they are
// rotated from time to time (R33), and neither the key nor the secret ever reaches a log or an error.
package store

import (
	"context"
	"errors"
	"fmt"
	"net/url"
	"os"
	"strings"
	"sync"

	"github.com/aws/aws-sdk-go-v2/aws"
	awshttp "github.com/aws/aws-sdk-go-v2/aws/transport/http"
	"github.com/aws/aws-sdk-go-v2/credentials"
	"github.com/aws/aws-sdk-go-v2/service/s3"
)

// Store is one bucket.
type Store struct {
	file, bucket string

	mu     sync.Mutex
	read   os.FileInfo // the credentials file the client was made from
	client *s3.Client
}

// New does not read the credentials yet: the backend also starts while they are missing, and /readyz says so.
func New(credentialsFile, bucket string) *Store { return &Store{file: credentialsFile, bucket: bucket} }

// s3 returns a client made from the credentials file as it is now, whether it was rewritten or replaced by a new one.
func (s *Store) s3() (*s3.Client, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	now, err := os.Stat(s.file)
	if err != nil {
		return nil, fmt.Errorf("the credentials file: %w", err)
	}
	if s.client != nil && os.SameFile(now, s.read) && now.ModTime().Equal(s.read.ModTime()) && now.Size() == s.read.Size() {
		return s.client, nil
	}
	s.client = nil // whatever happens now, the old credentials no longer count
	v, err := values(s.file, "R2_ENDPOINT", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY")
	if err != nil {
		return nil, err
	}
	if u, err := url.Parse(v["R2_ENDPOINT"]); err != nil || u.Host == "" || !strings.HasPrefix(u.Scheme, "http") {
		return nil, fmt.Errorf("R2_ENDPOINT in %s is not an address", s.file) // not quoted: it may be a misplaced secret
	}
	s.client = s3.New(s3.Options{
		Region:       "auto",
		BaseEndpoint: aws.String(v["R2_ENDPOINT"]),
		Credentials:  credentials.NewStaticCredentialsProvider(v["R2_ACCESS_KEY_ID"], v["R2_SECRET_ACCESS_KEY"], ""),
		UsePathStyle: true,
	})
	s.read = now
	return s.client, nil
}

// values reads the wanted names from a file of NAME=value lines.
func values(path string, want ...string) (map[string]string, error) {
	b, err := os.ReadFile(path)
	if err != nil {
		return nil, fmt.Errorf("the credentials file: %w", err)
	}
	v := map[string]string{}
	for line := range strings.Lines(string(b)) {
		name, value, ok := strings.Cut(strings.TrimSpace(line), "=")
		if ok {
			v[strings.TrimPrefix(name, "export ")] = strings.Trim(value, `"'`)
		}
	}
	for _, name := range want {
		if v[name] == "" {
			return nil, fmt.Errorf("the credentials file %s has no %s", path, name)
		}
	}
	return v, nil
}

// Check asks for the bucket with the credentials as they are now.
func (s *Store) Check(ctx context.Context) error {
	c, err := s.s3()
	if err != nil {
		return err
	}
	_, err = c.HeadBucket(ctx, &s3.HeadBucketInput{Bucket: &s.bucket}, func(o *s3.Options) { o.RetryMaxAttempts = 1 })
	var answer *awshttp.ResponseError
	if !errors.As(err, &answer) {
		return err
	}
	switch answer.HTTPStatusCode() {
	case 400, 401, 403: // R2 answers 400 to a key of the wrong form
		return fmt.Errorf("R2 refuses the key in %s for the bucket %s (%d): was it rotated?", s.file, s.bucket, answer.HTTPStatusCode())
	case 404:
		return fmt.Errorf("R2 has no bucket %s", s.bucket)
	}
	return err
}
