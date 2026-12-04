package service

import (
	"context"
	"sync"
	"testing"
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
