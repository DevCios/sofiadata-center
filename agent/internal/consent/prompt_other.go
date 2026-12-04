//go:build !windows

// Package consent asks the person at the endpoint to allow a remote session.
package consent

import "errors"

// Ask is not implemented outside Windows, so requests stay pending (fail closed).
func Ask(_ string, _ int) (bool, error) {
	return false, errors.New("consent prompt not supported on this platform")
}
