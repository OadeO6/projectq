package contract

import (
	"errors"
	"fmt"
)

// Recognition is what was heard in an Audio, format 1 (docs/recognition-format.md, record 0011).
type Recognition struct {
	Format      int     `json:"format"`
	Text        Edition `json:"text"`
	MadeBy      MadeBy  `json:"made_by"`
	Duration    int64   `json:"duration"`
	Sound       int64   `json:"sound"`
	Unexplained int64   `json:"unexplained"`
	Words       []Word  `json:"words"`
	Captions    []Cut   `json:"captions"`
	Notes       []Note  `json:"notes"`
}

// Edition is the Quran text whose word numbers Ref uses.
type Edition struct {
	Edition  string `json:"edition"`
	Checksum string `json:"checksum"`
}

// MadeBy traces a Recognition to what made it (R12).
type MadeBy struct {
	Engine string `json:"engine"`
	Build  string `json:"build"`
	Models string `json:"models"`
	Mode   string `json:"mode"`
}

// Word is one word and when it was said.
type Word struct {
	Ref   string   `json:"ref"`
	Start int64    `json:"start"`
	End   int64    `json:"end"`
	Break *float64 `json:"break,omitempty"`
}

// Cut is one caption: the words First to Last, included, counted from 0.
type Cut struct {
	First  int      `json:"first"`
	Last   int      `json:"last"`
	Start  int64    `json:"start"`
	End    int64    `json:"end"`
	Doubt  []string `json:"doubt,omitempty"`
	Quoted bool     `json:"quoted,omitempty"`
}

// Note says where something may be missing or was inferred.
type Note struct {
	Code            string   `json:"code"`
	Start           *int64   `json:"start,omitempty"`
	End             *int64   `json:"end,omitempty"`
	Voiced          *int64   `json:"voiced,omitempty"`
	Words           []string `json:"words,omitempty"`
	ProbablyRecited *bool    `json:"probably_recited,omitempty"`
}

func (Recognition) schema() string { return "recognition.schema.json" }

// rules are what the schema cannot say. The workers check the same before sending:
// packages/contracts/src/projectq_contracts/recognition.py. A result is kept for good, so it is checked here again.
func (r Recognition) rules() error {
	if r.Unexplained > r.Sound || r.Sound > r.Duration {
		return errors.New("unexplained <= sound <= duration does not hold")
	}
	var said int64
	for i, w := range r.Words {
		if w.Start < said {
			return fmt.Errorf("word %d starts before the word in front of it", i)
		}
		if w.End < w.Start || w.Start > r.Duration { // it may end up to a second after: the models hear the end padded
			return fmt.Errorf("word %d ends before it starts, or starts after the recording", i)
		}
		said = w.Start
	}
	next := 0
	for i, c := range r.Captions {
		if c.First != next || c.Last < c.First || c.Last >= len(r.Words) {
			return fmt.Errorf("caption %d does not take the words that follow", i)
		}
		if c.End < c.Start || c.End > r.Duration {
			return fmt.Errorf("caption %d ends before it starts, or after the recording", i)
		}
		next = c.Last + 1
	}
	if next != len(r.Words) {
		return fmt.Errorf("word %d is in no caption", next)
	}
	for i, n := range r.Notes {
		if n.Start != nil && (*n.End < *n.Start || *n.Start > r.Duration) { // the schema: both or neither
			return fmt.Errorf("note %d ends before it starts, or starts after the recording", i)
		}
	}
	return nil
}
