//go:build !windows

package executor

import "errors"

// findWinget: WinGet exists only on Windows.
func findWinget() (string, error) {
	return "", errors.New("winget is only available on Windows")
}
