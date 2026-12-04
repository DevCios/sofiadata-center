package telemetry

import (
	"context"
	"testing"
)

func TestCollectInventoryAndZabbixParser(t *testing.T) {
	inv := CollectInventory("WIN-TEST-INV")
	if inv.Hardware["hostname"] != "WIN-TEST-INV" {
		t.Fatalf("unexpected hostname: %v", inv.Hardware["hostname"])
	}
	if cores, ok := inv.Hardware["cpu_cores"].(int); !ok || cores < 1 {
		t.Fatalf("expected >= 1 cpu_cores, got %v", inv.Hardware["cpu_cores"])
	}

	v, ok := parseZabbixTestOutput("system.cpu.util [d|42.75]\n")
	if !ok || v != 42.75 {
		t.Fatalf("expected 42.75, got %v (ok=%v)", v, ok)
	}

	m := CollectMetrics(context.Background())
	if m.Source != "agent_native" && m.Source != "zabbix_agent2" {
		t.Fatalf("unexpected metrics source: %s", m.Source)
	}
}
