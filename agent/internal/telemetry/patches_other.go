//go:build !windows

package telemetry

import "context"

// ScanPatches is only implemented on Windows.
func ScanPatches(_ context.Context) (PatchReport, error) {
	return PatchReport{}, ErrPatchScanUnsupported
}
