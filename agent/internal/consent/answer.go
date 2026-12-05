package consent

import "errors"

// Answer is the console user's reply to a restart warning.
type Answer int

const (
	// AnswerTimeout means the dialog closed without a reply.
	AnswerTimeout Answer = iota
	// AnswerYes accepts the restart now.
	AnswerYes
	// AnswerNo postpones the restart.
	AnswerNo
)

// ErrNoSession means nobody is signed in at the console, so nobody can be asked.
var ErrNoSession = errors.New("no interactive user session")
