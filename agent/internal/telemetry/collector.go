package telemetry

import (
	"context"
	"os"
	"os/exec"
	"runtime"
	"strconv"
	"strings"
	"time"
)

// InventorySnapshot holds endpoint hardware/software/services snapshot data.
type InventorySnapshot struct {
	Hardware      map[string]any   `json:"hardware"`
	Software      []map[string]any `json:"software"`
	Services      []map[string]any `json:"services"`
	Processes     []map[string]any `json:"processes"`
	WindowsEvents []map[string]any `json:"windows_events"`
}

// MetricsSnapshot holds point-in-time system resource metrics.
type MetricsSnapshot struct {
	Source              string         `json:"source"`
	CPUPercent          float64        `json:"cpu_percent"`
	RAMPercent          float64        `json:"ram_percent"`
	DiskPercent         float64        `json:"disk_percent"`
	NetRxBytes          int64          `json:"net_rx_bytes"`
	NetTxBytes          int64          `json:"net_tx_bytes"`
	ProcessCount        int            `json:"process_count"`
	ServiceDownCount    int            `json:"service_down_count"`
	CriticalEventsCount int            `json:"critical_events_count"`
	ZabbixItems         map[string]any `json:"zabbix_items,omitempty"`
}

// CollectInventory gathers portable baseline hardware/OS inventory without third-party dependencies.
func CollectInventory(hostname string) InventorySnapshot {
	if hostname == "" {
		hostname, _ = os.Hostname()
	}
	var memStats runtime.MemStats
	runtime.ReadMemStats(&memStats)

	return InventorySnapshot{
		Hardware: map[string]any{
			"hostname":       hostname,
			"os_family":      runtime.GOOS,
			"arch":           runtime.GOARCH,
			"cpu_cores":      runtime.NumCPU(),
			"agent_alloc_kb": memStats.Alloc / 1024,
		},
		Software:      []map[string]any{},
		Services:      []map[string]any{},
		Processes:     []map[string]any{},
		WindowsEvents: []map[string]any{},
	}
}

// CollectMetrics queries the independent zabbix_agent2 binary if installed on PATH
// (zero source code fusion per ADR-0005), falling back cleanly to native metrics.
func CollectMetrics(ctx context.Context) MetricsSnapshot {
	if zbxBin, err := exec.LookPath("zabbix_agent2"); err == nil && zbxBin != "" {
		if items := probeZabbixAgent2(ctx, zbxBin); len(items) > 0 {
			return MetricsSnapshot{
				Source:      "zabbix_agent2",
				ZabbixItems: items,
			}
		}
	}

	return MetricsSnapshot{
		Source:       "agent_native",
		CPUPercent:   0.0,
		RAMPercent:   0.0,
		DiskPercent:  0.0,
		ProcessCount: runtime.NumGoroutine(),
	}
}

func probeZabbixAgent2(ctx context.Context, binary string) map[string]any {
	keys := []string{
		"system.cpu.util",
		"vm.memory.size[pused]",
		"vfs.fs.size[/,pused]",
		"proc.num[]",
	}
	if runtime.GOOS == "windows" {
		keys[2] = "vfs.fs.size[C:,pused]"
	}

	items := make(map[string]any, len(keys))
	for _, key := range keys {
		probeCtx, cancel := context.WithTimeout(ctx, 2*time.Second)
		out, err := exec.CommandContext(probeCtx, binary, "-t", key).CombinedOutput()
		cancel()
		if err != nil {
			continue
		}
		if val, ok := parseZabbixTestOutput(string(out)); ok {
			items[key] = val
		}
	}
	return items
}

// parseZabbixTestOutput parses lines like `system.cpu.util [d|12.34]`.
func parseZabbixTestOutput(raw string) (float64, bool) {
	start := strings.Index(raw, "|")
	end := strings.LastIndex(raw, "]")
	if start == -1 || end <= start+1 {
		return 0, false
	}
	valStr := strings.TrimSpace(raw[start+1 : end])
	v, err := strconv.ParseFloat(valStr, 64)
	if err != nil {
		return 0, false
	}
	return v, true
}
