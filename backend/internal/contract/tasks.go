package contract

// The inputs of Hatchet's tasks hold ids only. Every node's token can read the input of every run, so no address, text or
// secret is put here: a worker asks for the rest when it starts (docs/system-design.md, "Tasks and reports").

// PrepareInput is the input of task prepare.
type PrepareInput struct {
	Dispatch string `json:"dispatch"`
	Job      string `json:"job"`
	Upload   string `json:"upload"`
}

// RecognizeInput is the input of tasks recognize-cpu and recognize-gpu. No job: several may wait on one Work.
type RecognizeInput struct {
	Dispatch string `json:"dispatch"`
	Work     string `json:"work"`
	Audio    string `json:"audio"`
}

// RenderInput is the input of task render: one Source.
type RenderInput struct {
	Dispatch    string `json:"dispatch"`
	Rendering   string `json:"rendering"`
	Recognition string `json:"recognition"`
	Source      string `json:"source"`
}

func (PrepareInput) schema() string   { return "tasks.schema.json#/$defs/prepare_input" }
func (RecognizeInput) schema() string { return "tasks.schema.json#/$defs/recognize_input" }
func (RenderInput) schema() string    { return "tasks.schema.json#/$defs/render_input" }
