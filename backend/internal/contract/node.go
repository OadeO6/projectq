package contract

import "encoding/json"

// Address is a signed address for one file. It is a secret while it lasts: never log it, nor anything that holds it.
// Headers are part of the signature: they are sent exactly so, when reading too.
type Address struct {
	URL     string            `json:"url"`
	Expires string            `json:"expires"`
	Headers map[string]string `json:"headers,omitempty"`
}

// Call is a provider's call that is under way, so that a restarted adapter collects it instead of paying again.
type Call struct {
	Provider string `json:"provider"`
	ID       string `json:"id"`
}

// Start is a worker beginning a task. The same Key again gives the same Attempt, with fresh addresses.
type Start struct {
	Dispatch string `json:"dispatch"`
	Key      string `json:"key"`
	Node     string `json:"node"`
	Build    string `json:"build"`
}

// Unwanted is the answer to Start when the task is not to be done, here and now. What happens instead is decided already.
type Unwanted struct {
	Step string `json:"step"`
}

// PrepareOrder is the answer to Start for a prepare.
type PrepareOrder struct {
	Step       string  `json:"step"`
	Attempt    string  `json:"attempt"`
	Read       Address `json:"read"`
	Longest    int64   `json:"longest"`
	WriteSound Address `json:"write_sound"`
	WriteTrack Address `json:"write_track"`
}

// RecognizeOrder is the answer to Start for a recognize.
type RecognizeOrder struct {
	Step     string  `json:"step"`
	Attempt  string  `json:"attempt"`
	Mode     string  `json:"mode"`
	Read     Address `json:"read"`
	Duration int64   `json:"duration"`
	Call     *Call   `json:"call,omitempty"`
}

// RenderOrder is the answer to Start for a render.
type RenderOrder struct {
	Step        string  `json:"step"`
	Attempt     string  `json:"attempt"`
	Recognition string  `json:"recognition"`
	Source      string  `json:"source"`
	Read        Address `json:"read"`
	Write       Address `json:"write"`
}

// Standing is the answer to Progress and to Call. Not wanted: stop the engine or the provider's call, and end the task.
type Standing struct {
	Wanted bool `json:"wanted"`
}

// Refusal is the answer when a message is not taken.
type Refusal struct {
	Error Error `json:"error"`
}

// Error is what went wrong, for programs, and whether the same again would have a chance.
type Error struct {
	Code      string `json:"code"`
	Message   string `json:"message"`
	Retryable bool   `json:"retryable"`
}

// Progress says that a stage began, or how far it is.
type Progress struct {
	N     int64    `json:"n"`
	At    string   `json:"at"`
	Stage string   `json:"stage"`
	Part  *float64 `json:"part,omitempty"`
}

// Usage is what a provider's call used. It comes with a result and with a failure, because both cost money (R30).
type Usage struct {
	Call      Call   `json:"call"`
	Container int64  `json:"container"`
	ColdStart *int64 `json:"cold_start,omitempty"`
}

// Track is a video's own sound, stored beside it (R29).
type Track struct {
	Type  string `json:"type"`
	Bytes int64  `json:"bytes"`
}

// PrepareResult ends a prepare.
type PrepareResult struct {
	At        string   `json:"at"`
	SoundHash string   `json:"sound_hash"`
	Duration  int64    `json:"duration"`
	Decoder   string   `json:"decoder"`
	Track     *Track   `json:"track,omitempty"`
	Warnings  []string `json:"warnings"`
}

// RecognizeResult ends a recognize. The Recognition is kept whole, because it is stored with every field it came with, also
// those this build does not know.
type RecognizeResult struct {
	At          string          `json:"at"`
	Recognition json.RawMessage `json:"recognition"`
	Usage       *Usage          `json:"usage,omitempty"`
}

func (r RecognizeResult) rules() error {
	_, err := Read[Recognition](r.Recognition)
	return err
}

// Surah is a surah that was recited, with the first and the last ayah.
type Surah struct {
	Surah int    `json:"surah"`
	Name  string `json:"name"`
	Ayahs [2]int `json:"ayahs"`
}

// Review says whether a person should look before this is published, and why.
type Review struct {
	Needed  bool     `json:"needed"`
	Reasons []string `json:"reasons"`
}

// RenderResult ends a render. The caption file is in storage already.
type RenderResult struct {
	At                string  `json:"at"`
	Bytes             int64   `json:"bytes"`
	SHA256            string  `json:"sha256"`
	RecitationPercent float64 `json:"recitation_percent"`
	Surahs            []Surah `json:"surahs"`
	Review            Review  `json:"review"`
}

// Failure ends an Attempt without a result.
type Failure struct {
	At        string `json:"at"`
	Code      string `json:"code"`
	Retryable bool   `json:"retryable"`
	Stage     string `json:"stage,omitempty"`
	Detail    string `json:"detail,omitempty"`
	Usage     *Usage `json:"usage,omitempty"`
}

// Receipt is the answer to a result and to a failure.
type Receipt struct {
	Outcome string `json:"outcome"`
}

func (Start) schema() string           { return "node.schema.json#/$defs/start" }
func (Unwanted) schema() string        { return "node.schema.json#/$defs/unwanted" }
func (PrepareOrder) schema() string    { return "node.schema.json#/$defs/prepare_order" }
func (RecognizeOrder) schema() string  { return "node.schema.json#/$defs/recognize_order" }
func (RenderOrder) schema() string     { return "node.schema.json#/$defs/render_order" }
func (Call) schema() string            { return "node.schema.json#/$defs/call" }
func (Progress) schema() string        { return "node.schema.json#/$defs/progress" }
func (PrepareResult) schema() string   { return "node.schema.json#/$defs/prepare_result" }
func (RecognizeResult) schema() string { return "node.schema.json#/$defs/recognize_result" }
func (RenderResult) schema() string    { return "node.schema.json#/$defs/render_result" }
func (Failure) schema() string         { return "node.schema.json#/$defs/failure" }
func (Standing) schema() string        { return "node.schema.json#/$defs/standing" }
func (Refusal) schema() string         { return "node.schema.json#/$defs/refusal" }
func (Receipt) schema() string         { return "node.schema.json#/$defs/receipt" }
