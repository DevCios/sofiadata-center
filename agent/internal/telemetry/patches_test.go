package telemetry

import (
	"testing"
	"time"
)

func TestParsePatchScanValidatesFields(t *testing.T) {
	raw := []byte(`{
		"pending": [
			{"kb": "KB5034441", "title": "Security update", "classification": "Security Updates",
			 "severity": "Critical", "size_bytes": 1024, "is_downloaded": true, "reboot_required": true},
			{"kb": "KB12; rm -rf", "title": "Bad KB keeps title only", "size_bytes": -5},
			{"kb": "KB5000001", "title": "   "}
		],
		"installed": [
			{"kb": "KB5031356", "description": "Update", "installed_on": "2026-11-20"},
			{"kb": "bad kb!", "installed_on": "2026-11-20"},
			{"kb": "KB5031357", "installed_on": "20/11/2026"}
		],
		"reboot_required": true
	}`)
	report, err := parsePatchScan(raw, time.Unix(0, 0))
	if err != nil {
		t.Fatal(err)
	}
	if len(report.Pending) != 2 || report.Pending[0].KB != "KB5034441" {
		t.Fatalf("unexpected pending: %+v", report.Pending)
	}
	if report.Pending[1].KB != "" || report.Pending[1].SizeBytes != 0 {
		t.Fatalf("invalid KB or size not sanitized: %+v", report.Pending[1])
	}
	if len(report.Installed) != 2 || report.Installed[1].InstalledOn != "" {
		t.Fatalf("unexpected installed: %+v", report.Installed)
	}
	if !report.RebootRequired {
		t.Fatal("reboot flag lost")
	}
}

func TestParsePatchScanRejectsGarbage(t *testing.T) {
	if _, err := parsePatchScan([]byte("not json"), time.Now()); err == nil {
		t.Fatal("expected error")
	}
}

func TestParsePatchScanEmptyListsAreNotNull(t *testing.T) {
	report, err := parsePatchScan([]byte(`{"pending": null, "installed": null}`), time.Now())
	if err != nil {
		t.Fatal(err)
	}
	if report.Pending == nil || report.Installed == nil {
		t.Fatal("nil slices would serialize as JSON null")
	}
}
