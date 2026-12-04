package service

import (
	"context"
	"sync"
	"testing"
	"time"

	"rmm/endpoint-agent/internal/telemetry"
)

func TestStartWorkSkipsWhileCycleRunning(t *testing.T) {
	r := &Runner{}
	r.workBusy.Store(true)
	var wg sync.WaitGroup

	// A second cycle must not start: with no client it would panic, and
	// wg.Wait would block if a goroutine had been registered and stalled.
	r.startWork(context.Background(), &wg)
	wg.Wait()

	if !r.workBusy.Load() {
		t.Fatal("busy flag of the running cycle was cleared")
	}
}

func TestInventoryHashIgnoresAgentMemoryCounter(t *testing.T) {
	a := telemetry.InventorySnapshot{Hardware: map[string]any{"hostname": "pc1", "agent_alloc_kb": 100}}
	b := telemetry.InventorySnapshot{Hardware: map[string]any{"hostname": "pc1", "agent_alloc_kb": 999}}
	c := telemetry.InventorySnapshot{
		Hardware: map[string]any{"hostname": "pc1"},
		Software: []telemetry.SoftwareItem{{Name: "7-Zip"}},
	}
	if inventoryHash(a) != inventoryHash(b) {
		t.Fatal("memory counter must not trigger an inventory upload")
	}
	if inventoryHash(a) == inventoryHash(c) {
		t.Fatal("software change must change the hash")
	}
}

func TestStartPatchScanSkipsUntilDue(t *testing.T) {
	r := &Runner{nextPatchScan: time.Now().Add(time.Hour)}
	var wg sync.WaitGroup
	// Not due yet: no goroutine (it would panic with a nil client).
	r.startPatchScan(context.Background(), &wg)
	wg.Wait()
	if r.patchBusy.Load() {
		t.Fatal("busy flag left set after skipping")
	}
}
