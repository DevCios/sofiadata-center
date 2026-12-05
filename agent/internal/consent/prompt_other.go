//go:build !windows

// Package consent asks the person at the endpoint before the agent acts on
// their session: remote access requests and restarts after updates.
package consent

import "errors"

// Ask is not implemented outside Windows, so requests stay pending (fail closed).
func Ask(_ string, _ int) (bool, error) {
	return false, errors.New("consent prompt not supported on this platform")
}

// AskRestart is not implemented outside Windows.
func AskRestart(_ string, _ int) (Answer, error) {
	return AnswerTimeout, errors.New("restart prompt not supported on this platform")
}
