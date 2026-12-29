package httpapi

import (
	"net/http"
	"time"

	"projectq/backend/internal/logging"
	"projectq/backend/internal/processing"
)

// The module's words, in the contract's.

// failures are what a caller is told about a job that failed, by its code (docs/api.md, "When it goes wrong").
var failures = map[string]string{
	"empty_file":        "the file is empty",
	"not_audio":         "the file is neither audio nor video that we can read",
	"no_audio_stream":   "the file has no sound",
	"no_audio_samples":  "the file has a sound track with nothing in it",
	"audio_too_short":   "the recording is too short",
	"decode_failed":     "the file is damaged: its sound cannot be read",
	"too_long":          "the recording is longer than what is accepted: see GET /v1/capacity",
	"too_big":           "the file is larger than what is accepted: see GET /v1/capacity",
	"processing_failed": "something went wrong on our side",
}

func shown(j processing.Job) Job {
	out := Job{Id: j.ID.String(), Reference: some(j.Reference), State: JobState(j.State), Since: moment(j.Since), Mode: Mode(j.Mode), Priority: Normal,
		Outputs: Outputs{Captions: captions(j)},
		Times:   JobTimes{Created: moment(j.Created), Uploaded: when(j.Uploaded), Queued: when(j.Queued), Started: when(j.Started), Ended: when(j.Ended)}}
	for name, p := range priorities {
		if p == j.Priority {
			out.Priority = name
		}
	}
	if j.Audio != nil {
		out.Audio = some(j.Audio.String())
	}
	if j.Error != "" {
		out.Error = &Error{Code: j.Error, Message: failures[j.Error], Retryable: j.Retryable}
	}
	if u := j.Upload; u != nil {
		headers := make(map[string]string, len(u.Headers))
		for name, value := range u.Headers {
			headers[http.CanonicalHeaderKey(name)] = value
		}
		out.Upload = &UploadAddress{Method: PUT, Url: u.URL, Headers: headers, Expires: moment(u.Expires)}
	}
	return out
}

func captions(j processing.Job) *CaptionsOutput {
	c := j.Captions
	out := &CaptionsOutput{State: CaptionsOutputState(c.State), Sources: c.Sources}
	if j.Files == nil {
		return out
	}
	surahs := make([]SurahRecited, len(c.Surahs))
	for i, s := range c.Surahs {
		surahs[i] = SurahRecited{Surah: s.Surah, Name: s.Name, Ayahs: s.Ayahs[:]}
	}
	out.Recognition, out.Files, out.RecitationPercent, out.Surahs = some(c.Recognition.String()), &j.Files, &c.RecitationPercent, &surahs
	out.Review, out.Warnings = &Review{Needed: c.Review.Needed, Reasons: c.Review.Reasons}, &c.Warnings
	out.MadeBy = &MadeBy{Engine: c.Engine, Build: c.Build, Mode: Mode(c.Mode), Reused: c.Reused}
	return out
}

func moment(t time.Time) string { return t.UTC().Format(logging.TimeFormat) }

func when(t *time.Time) *string {
	if t == nil {
		return nil
	}
	return some(moment(*t))
}

// some makes nothing of an empty text.
func some(s string) *string {
	if s == "" {
		return nil
	}
	return &s
}

func or[T any](v *T, otherwise T) T {
	if v == nil {
		return otherwise
	}
	return *v
}
