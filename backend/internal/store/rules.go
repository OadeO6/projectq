package store

import (
	"context"
	"errors"
	"fmt"
	"slices"
	"strings"

	"github.com/aws/aws-sdk-go-v2/aws"
	"github.com/aws/aws-sdk-go-v2/service/s3"
	"github.com/aws/aws-sdk-go-v2/service/s3/types"
)

// Rule is what the bucket does by itself with every file whose key begins with Prefix, so many days after it was stored.
// 0: never.
type Rule struct {
	Prefix  string
	Removed int32
	Cheaper int32 // moved to the class that costs less to keep and more to read
}

func lifecycle(rules []Rule) []types.LifecycleRule {
	under := func(id, prefix string) types.LifecycleRule {
		return types.LifecycleRule{ID: &id, Status: types.ExpirationStatusEnabled, Filter: &types.LifecycleRuleFilter{Prefix: &prefix}}
	}
	parts := under("parts-removed", "") // of uploads in parts that nobody ended: whatever they were for
	parts.AbortIncompleteMultipartUpload = &types.AbortIncompleteMultipartUpload{DaysAfterInitiation: aws.Int32(1)}
	out := []types.LifecycleRule{parts}
	for _, r := range rules {
		one := under(strings.Trim(r.Prefix, "/"), r.Prefix)
		if r.Removed > 0 {
			one.Expiration = &types.LifecycleExpiration{Days: &r.Removed}
		}
		if r.Cheaper > 0 {
			one.Transitions = []types.Transition{{Days: &r.Cheaper, StorageClass: types.TransitionStorageClassStandardIa}}
		}
		out = append(out, one)
	}
	return out
}

// SetRules gives the bucket these rules, in place of all that it has. The credentials must be allowed to.
func (s *Store) SetRules(ctx context.Context, rules []Rule) error {
	if slices.ContainsFunc(rules, func(r Rule) bool { return r.Prefix == "" }) {
		return errors.New("a rule without a prefix would be for every file in the bucket")
	}
	c, err := s.s3()
	if err != nil {
		return err
	}
	if _, err = c.PutBucketLifecycleConfiguration(ctx, &s3.PutBucketLifecycleConfigurationInput{Bucket: &s.bucket,
		LifecycleConfiguration: &types.BucketLifecycleConfiguration{Rules: lifecycle(rules)}}); err != nil {
		return fmt.Errorf("the rules of the bucket %s: %w", s.bucket, err)
	}
	return nil
}
