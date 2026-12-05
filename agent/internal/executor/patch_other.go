//go:build !windows

package executor

import (
	"context"
	"errors"
)

// runInstallScript: Windows Update exists only on Windows.
func runInstallScript(_ context.Context, _ PatchAction) (installReport, string, error) {
	return installReport{}, "", errPatchUnsupported
}

// scheduleSystemReboot is never used outside Windows.
func scheduleSystemReboot(_ int) error {
	return errors.New("restart is only supported on Windows")
}
