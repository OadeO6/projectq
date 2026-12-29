// Package store is the only code that talks to object storage. It speaks the S3 API only, so that the provider is
// configuration (record 0013). The credentials stay in the owner's file: it is looked at on every use, because they are
// rotated from time to time (R33), and neither the key nor the secret ever reaches a log or an error.
package store

import (
	"bytes"
	"context"
	"errors"
	"fmt"
	"net/http"
	"net/url"
	"os"
	"strings"
	"sync"
	"time"

	"github.com/aws/aws-sdk-go-v2/aws"
	awshttp "github.com/aws/aws-sdk-go-v2/aws/transport/http"
	"github.com/aws/aws-sdk-go-v2/credentials"
	"github.com/aws/aws-sdk-go-v2/service/s3"

	"projectq/backend/internal/config"
)

// Store is one bucket.
type Store struct {
	file, bucket string
	public       string // the address of the CDN in front of the caption files, "" while there is none

	mu     sync.Mutex
	read   os.FileInfo // the credentials file the client was made from
	client *s3.Client
}

// New does not read the credentials yet: the backend also starts while they are missing, and /readyz says so.
func New(s config.Storage) *Store {
	return &Store{file: s.CredentialsFile, bucket: s.Bucket, public: strings.TrimSuffix(s.Public, "/")}
}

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
		// Otherwise the SDK puts a checksum of nothing into every address for writing: the file is not there when we sign.
		RequestChecksumCalculation: aws.RequestChecksumCalculationWhenRequired,
		ResponseChecksumValidation: aws.ResponseChecksumValidationWhenRequired,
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

// Address is a signed address for one file: whoever has it may do that one thing until it expires. It is a secret for as
// long, so it is never logged. Rotating the credentials ends it at once.
type Address struct {
	URL     string
	Expires time.Time
	Headers map[string]string // part of the signature: to be sent exactly so. Names in lower case
}

// About is what storage keeps beside a file.
type About struct {
	Type  string // its Content-Type; "" leaves it to whoever writes
	Bytes int64  // exactly so many; 0 leaves it open
	Cache string // the Cache-Control it is served with
	Tag   string // what storage calls this content, once it is there: another content has another tag
}

// Reading is an address to read a file. With a tag it reads that content only: storage answers 412 when the file was
// replaced since.
func (s *Store) Reading(ctx context.Context, key, tag string, life time.Duration) (Address, error) {
	c, err := s.s3()
	if err != nil {
		return Address{}, err
	}
	in := &s3.GetObjectInput{Bucket: &s.bucket, Key: &key}
	if tag != "" {
		in.IfMatch = &tag
	}
	expires := time.Now().Add(life)
	r, err := s3.NewPresignClient(c, s3.WithPresignExpires(life)).PresignGetObject(ctx, in)
	if err != nil {
		return Address{}, fmt.Errorf("signing: %w", err)
	}
	return Address{URL: r.URL, Expires: expires, Headers: toSend(r.SignedHeader)}, nil
}

// toSend are the signed headers that whoever uses an address has to send. Two they have right without being told, and a
// browser refuses to be told.
func toSend(signed http.Header) map[string]string {
	headers := map[string]string{}
	for name := range signed {
		if lower := strings.ToLower(name); lower != "host" && lower != "content-length" {
			headers[lower] = signed.Get(name)
		}
	}
	return headers
}

// Writing is an address to write a file. Storage refuses one of another type or size than a says (docs/storage.md).
func (s *Store) Writing(ctx context.Context, key string, a About, life time.Duration) (Address, error) {
	c, err := s.s3()
	if err != nil {
		return Address{}, err
	}
	expires := time.Now().Add(life)
	r, err := s3.NewPresignClient(c, s3.WithPresignExpires(life)).PresignPutObject(ctx, s.put(key, a))
	if err != nil {
		return Address{}, fmt.Errorf("signing: %w", err)
	}
	return Address{URL: r.URL, Expires: expires, Headers: toSend(r.SignedHeader)}, nil
}

func (s *Store) put(key string, a About) *s3.PutObjectInput {
	in := &s3.PutObjectInput{Bucket: &s.bucket, Key: &key}
	if a.Type != "" {
		in.ContentType = &a.Type
	}
	if a.Bytes != 0 {
		in.ContentLength = &a.Bytes
	}
	if a.Cache != "" {
		in.CacheControl = &a.Cache
	}
	return in
}

// Put stores a small file of our own.
func (s *Store) Put(ctx context.Context, key string, a About, body []byte) error {
	c, err := s.s3()
	if err != nil {
		return err
	}
	a.Bytes = int64(len(body))
	in := s.put(key, a)
	in.Body = bytes.NewReader(body)
	if _, err = c.PutObject(ctx, in); err != nil {
		return fmt.Errorf("storing %s: %w", key, err)
	}
	return nil
}

// Look says what is stored under a key. nil: nothing.
func (s *Store) Look(ctx context.Context, key string) (*About, error) {
	c, err := s.s3()
	if err != nil {
		return nil, err
	}
	h, err := c.HeadObject(ctx, &s3.HeadObjectInput{Bucket: &s.bucket, Key: &key})
	var answer *awshttp.ResponseError
	if errors.As(err, &answer) && answer.HTTPStatusCode() == 404 {
		return nil, nil
	}
	if err != nil {
		return nil, fmt.Errorf("looking for %s: %w", key, err)
	}
	return &About{Type: aws.ToString(h.ContentType), Bytes: aws.ToInt64(h.ContentLength), Cache: aws.ToString(h.CacheControl), Tag: aws.ToString(h.ETag)}, nil
}

// Open is the address at which anybody may read a caption file: the CDN's, which never changes. Without one it is signed,
// and works for so long (docs/storage.md, "Who may do what").
func (s *Store) Open(ctx context.Context, key string, life time.Duration) (string, error) {
	if s.public != "" {
		return s.public + "/" + key, nil
	}
	a, err := s.Reading(ctx, key, "", life)
	return a.URL, err
}
