package supervisor

import (
	"context"
	"testing"
)

func TestProbeAllReturnsStructuredStatus(t *testing.T) {
	comps := DefaultComponents()
	statuses := ProbeAll(context.Background(), comps)
	if len(statuses) != len(comps) {
		t.Fatalf("expected %d component statuses, got %d", len(comps), len(statuses))
	}
	for i, s := range statuses {
		if s.Name != comps[i].Name {
			t.Fatalf("expected component name %q, got %q", comps[i].Name, s.Name)
		}
	}
}
