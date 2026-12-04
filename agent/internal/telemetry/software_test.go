package telemetry

import "testing"

func TestNormalizeSoftwareDedupesSortsAndCleans(t *testing.T) {
	in := []SoftwareItem{
		{Name: "  Zoom ", Version: "6.0", InstallDate: "20260115", Architecture: "x64"},
		{Name: "", Version: "1.0"},
		{Name: "7-Zip", Version: "24.08", InstallDate: "bad", Architecture: "x64"},
		{Name: "zoom", Version: "6.0", Architecture: "x64"},
		{Name: "7-Zip", Version: "24.08", Architecture: "x86"},
	}
	out := normalizeSoftware(in)
	if len(out) != 3 {
		t.Fatalf("expected 3 items, got %d: %+v", len(out), out)
	}
	if out[0].Name != "7-Zip" || out[2].Name != "Zoom" {
		t.Fatalf("unexpected order: %+v", out)
	}
	if out[2].InstallDate != "2026-01-15" || out[0].InstallDate != "" {
		t.Fatalf("install dates not normalized: %+v", out)
	}
}

func TestNormalizeSoftwareNeverReturnsNil(t *testing.T) {
	if out := normalizeSoftware(nil); out == nil {
		t.Fatal("nil slice would serialize as JSON null")
	}
}

func TestNormalizeSoftwareCapsSize(t *testing.T) {
	in := make([]SoftwareItem, MaxSoftwareItems+10)
	for i := range in {
		in[i] = SoftwareItem{Name: "app", Version: string(rune('a'+i%26)) + string(rune(i))}
	}
	if out := normalizeSoftware(in); len(out) > MaxSoftwareItems {
		t.Fatalf("cap not enforced: %d", len(out))
	}
}
