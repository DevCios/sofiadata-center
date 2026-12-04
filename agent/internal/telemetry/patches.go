package telemetry

import (
	"encoding/json"
	"errors"
	"fmt"
	"regexp"
	"strings"
	"time"
)

// Patch scan limits; the API rejects larger reports.
const (
	MaxPendingPatches   = 1000
	MaxInstalledPatches = 2000
)

// ErrPatchScanUnsupported is returned on platforms without a patch scanner.
var ErrPatchScanUnsupported = errors.New("patch scan not supported on this platform")

var (
	kbPattern     = regexp.MustCompile(`^KB\d{5,8}$`)
	hotfixPattern = regexp.MustCompile(`^[A-Za-z0-9-]{1,32}$`)
	datePattern   = regexp.MustCompile(`^\d{4}-\d{2}-\d{2}$`)
)

// PendingPatch is an applicable update that is not installed yet.
type PendingPatch struct {
	KB             string `json:"kb,omitempty"`
	Title          string `json:"title"`
	Classification string `json:"classification,omitempty"`
	Severity       string `json:"severity,omitempty"`
	UpdateID       string `json:"update_id,omitempty"`
	SizeBytes      int64  `json:"size_bytes"`
	IsDownloaded   bool   `json:"is_downloaded"`
	RebootRequired bool   `json:"reboot_required"`
}

// InstalledPatch is a hotfix already applied to the endpoint.
type InstalledPatch struct {
	KB          string `json:"kb"`
	Description string `json:"description,omitempty"`
	InstalledOn string `json:"installed_on,omitempty"`
}

// PatchReport is the payload sent to /agent/patches.
type PatchReport struct {
	Pending        []PendingPatch   `json:"pending"`
	Installed      []InstalledPatch `json:"installed"`
	RebootRequired bool             `json:"reboot_required"`
	ScanError      string           `json:"scan_error,omitempty"`
	ScannedAt      time.Time        `json:"scanned_at"`
}

// parsePatchScan validates the scanner JSON so only well-formed data leaves the endpoint.
func parsePatchScan(raw []byte, scannedAt time.Time) (PatchReport, error) {
	var parsed struct {
		Pending        []PendingPatch   `json:"pending"`
		Installed      []InstalledPatch `json:"installed"`
		RebootRequired bool             `json:"reboot_required"`
	}
	if err := json.Unmarshal(raw, &parsed); err != nil {
		return PatchReport{}, fmt.Errorf("parse patch scan output: %w", err)
	}
	report := PatchReport{
		Pending:        make([]PendingPatch, 0, len(parsed.Pending)),
		Installed:      make([]InstalledPatch, 0, len(parsed.Installed)),
		RebootRequired: parsed.RebootRequired,
		ScannedAt:      scannedAt.UTC(),
	}
	for _, p := range parsed.Pending {
		p.Title = truncate(strings.TrimSpace(p.Title), 512)
		if p.Title == "" || len(report.Pending) >= MaxPendingPatches {
			continue
		}
		if !kbPattern.MatchString(p.KB) {
			p.KB = ""
		}
		p.Classification = truncate(strings.TrimSpace(p.Classification), 128)
		p.Severity = truncate(strings.TrimSpace(p.Severity), 32)
		p.UpdateID = truncate(strings.TrimSpace(p.UpdateID), 64)
		if p.SizeBytes < 0 {
			p.SizeBytes = 0
		}
		report.Pending = append(report.Pending, p)
	}
	for _, h := range parsed.Installed {
		h.KB = strings.TrimSpace(h.KB)
		if !hotfixPattern.MatchString(h.KB) || len(report.Installed) >= MaxInstalledPatches {
			continue
		}
		h.Description = truncate(strings.TrimSpace(h.Description), 128)
		if !datePattern.MatchString(h.InstalledOn) {
			h.InstalledOn = ""
		}
		report.Installed = append(report.Installed, h)
	}
	return report, nil
}
