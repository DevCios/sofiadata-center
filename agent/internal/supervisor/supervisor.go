package supervisor

import (
	"context"
	"os/exec"
	"runtime"
	"strings"
	"time"
)

// ComponentStatus reports the lifecycle state of an externally managed RMM engine.
// Per ADR-0005, MeshAgent and Zabbix Agent 2 run as independent OS services;
// their source code is NEVER merged into the Go supervisor agent.
type ComponentStatus struct {
	Name      string `json:"name"`
	Installed bool   `json:"installed"`
	Running   bool   `json:"running"`
	Version   string `json:"version,omitempty"`
	Detail    string `json:"detail,omitempty"`
}

// ManagedComponent defines an independent OS service supervised by the agent.
type ManagedComponent struct {
	Name           string
	WindowsService string
	LinuxUnit      string
}

// DefaultComponents returns the standard independent RMM engines supervised on endpoints.
func DefaultComponents() []ManagedComponent {
	return []ManagedComponent{
		{
			Name:           "meshagent",
			WindowsService: "Mesh Agent",
			LinuxUnit:      "meshagent.service",
		},
		{
			Name:           "zabbix-agent2",
			WindowsService: "Zabbix Agent 2",
			LinuxUnit:      "zabbix-agent2.service",
		},
	}
}

// ProbeAll inspects the installed/running state of every managed component.
func ProbeAll(ctx context.Context, components []ManagedComponent) []ComponentStatus {
	results := make([]ComponentStatus, 0, len(components))
	for _, c := range components {
		results = append(results, probeSingle(ctx, c))
	}
	return results
}

func probeSingle(ctx context.Context, c ManagedComponent) ComponentStatus {
	probeCtx, cancel := context.WithTimeout(ctx, 3*time.Second)
	defer cancel()

	if runtime.GOOS == "windows" {
		return probeWindowsService(probeCtx, c.Name, c.WindowsService)
	}
	return probeSystemdService(probeCtx, c.Name, c.LinuxUnit)
}

func probeWindowsService(ctx context.Context, name, serviceName string) ComponentStatus {
	out, err := exec.CommandContext(ctx, "sc.exe", "query", serviceName).CombinedOutput()
	text := string(out)
	if err != nil {
		if strings.Contains(text, "1060") || strings.Contains(strings.ToLower(text), "does not exist") {
			return ComponentStatus{Name: name, Installed: false, Running: false, Detail: "not_installed"}
		}
		return ComponentStatus{Name: name, Installed: false, Running: false, Detail: "probe_unavailable"}
	}
	running := strings.Contains(text, "RUNNING")
	detail := "stopped"
	if running {
		detail = "running"
	}
	return ComponentStatus{Name: name, Installed: true, Running: running, Detail: detail}
}

func probeSystemdService(ctx context.Context, name, unitName string) ComponentStatus {
	out, err := exec.CommandContext(ctx, "systemctl", "is-active", unitName).CombinedOutput()
	state := strings.TrimSpace(string(out))
	if err != nil {
		if state == "inactive" || state == "failed" {
			return ComponentStatus{Name: name, Installed: true, Running: false, Detail: state}
		}
		return ComponentStatus{Name: name, Installed: false, Running: false, Detail: "not_installed"}
	}
	return ComponentStatus{Name: name, Installed: true, Running: state == "active", Detail: state}
}
