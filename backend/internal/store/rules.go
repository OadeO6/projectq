package store

import (
	"context"
	"fmt"

	"github.com/aws/aws-sdk-go-v2/aws"
	"github.com/aws/aws-sdk-go-v2/service/s3"
	"github.com/aws/aws-sdk-go-v2/service/s3/types"
)

// WorkDays is how long a normalised copy is kept: it can be made again from the upload (docs/storage.md). Work that waits
// longer than this for a node finds its sound gone, and its job fails.
const WorkDays = 7

const cheaperAfter = 30 // days; uploads are read again only when something is processed anew

// rules are what the bucket does by itself.
func rules() []types.LifecycleRule {
	under := func(id, prefix string) types.LifecycleRule {
		return types.LifecycleRule{ID: &id, Status: types.ExpirationStatusEnabled, Filter: &types.LifecycleRuleFilter{Prefix: &prefix}}
	}
	work, uploads, sound, parts := under("work-removed", "work/"), under("uploads-cheaper", "uploads/"), under("sound-cheaper", "sound/"), under("parts-removed", "")
	work.Expiration = &types.LifecycleExpiration{Days: aws.Int32(WorkDays)}
	uploads.Transitions = []types.Transition{{Days: aws.Int32(cheaperAfter), StorageClass: types.TransitionStorageClassStandardIa}}
	sound.Transitions = uploads.Transitions
	parts.AbortIncompleteMultipartUpload = &types.AbortIncompleteMultipartUpload{DaysAfterInitiation: aws.Int32(1)}
	return []types.LifecycleRule{work, uploads, sound, parts}
}

// SetRules gives the bucket its rules, in place of those it has. The credentials must be allowed to.
func (s *Store) SetRules(ctx context.Context) error {
	c, err := s.s3()
	if err != nil {
		return err
	}
	if _, err = c.PutBucketLifecycleConfiguration(ctx, &s3.PutBucketLifecycleConfigurationInput{Bucket: &s.bucket,
		LifecycleConfiguration: &types.BucketLifecycleConfiguration{Rules: rules()}}); err != nil {
		return fmt.Errorf("the rules of the bucket %s: %w", s.bucket, err)
	}
	return nil
}
