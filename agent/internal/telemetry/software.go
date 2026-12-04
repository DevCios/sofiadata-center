package telemetry

import (
	"sort"
	"strings"
)

// MaxSoftwareItems caps the inventory sent to the Core (the API rejects more).
const MaxSoftwareItems = 5000

// SoftwareItem is one installed application as reported by the operating system.
type SoftwareItem struct {
	Name         string `json:"name"`
	Version      string `json:"version"`
	Publisher    string `json:"publisher"`
	InstallDate  string `json:"install_date"`
	Architecture string `json:"architecture"`
}

// CollectSoftware returns the installed applications of this endpoint, or an
// empty list on platforms without a collector.
func CollectSoftware() []SoftwareItem {
	return normalizeSoftware(collectSoftware())
}

// normalizeSoftware trims fields, drops nameless and duplicate entries, sorts
// by name/version and enforces the size cap.
func normalizeSoftware(items []SoftwareItem) []SoftwareItem {
	seen := make(map[string]struct{}, len(items))
	out := make([]SoftwareItem, 0, len(items))
	for _, it := range items {
		it.Name = truncate(strings.TrimSpace(it.Name), 256)
		if it.Name == "" {
			continue
		}
		it.Version = truncate(strings.TrimSpace(it.Version), 128)
		it.Publisher = truncate(strings.TrimSpace(it.Publisher), 256)
		it.InstallDate = normalizeInstallDate(it.InstallDate)
		key := strings.ToLower(it.Name) + "\x00" + it.Version + "\x00" + it.Architecture
		if _, dup := seen[key]; dup {
			continue
		}
		seen[key] = struct{}{}
		out = append(out, it)
	}
	sort.Slice(out, func(i, j int) bool {
		a, b := strings.ToLower(out[i].Name), strings.ToLower(out[j].Name)
		if a != b {
			return a < b
		}
		return out[i].Version < out[j].Version
	})
	if len(out) > MaxSoftwareItems {
		out = out[:MaxSoftwareItems]
	}
	return out
}

// normalizeInstallDate converts the registry YYYYMMDD form to YYYY-MM-DD and
// drops anything else.
func normalizeInstallDate(raw string) string {
	raw = strings.TrimSpace(raw)
	if len(raw) != 8 {
		return ""
	}
	for _, r := range raw {
		if r < '0' || r > '9' {
			return ""
		}
	}
	return raw[0:4] + "-" + raw[4:6] + "-" + raw[6:8]
}

func truncate(s string, max int) string {
	if len(s) <= max {
		return s
	}
	return s[:max]
}
