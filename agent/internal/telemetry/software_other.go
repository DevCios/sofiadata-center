//go:build !windows

package telemetry

// collectSoftware has no implementation outside Windows yet (Etapa 7).
func collectSoftware() []SoftwareItem { return nil }
