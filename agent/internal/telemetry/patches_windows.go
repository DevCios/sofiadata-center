//go:build windows

package telemetry

import (
	"bytes"
	"context"
	_ "embed"
	"encoding/base64"
	"fmt"
	"os/exec"
	"strings"
	"time"
	"unicode/utf16"
)

// scanUpdatesScript is compiled into the agent; the server never sends it (ADR-0008).
//
//go:embed scan_updates.ps1
var scanUpdatesScript string

// patchScanTimeout bounds a Windows Update search, which can take many minutes.
const patchScanTimeout = 30 * time.Minute

// ScanPatches queries the Windows Update Agent for applicable updates and lists installed hotfixes.
func ScanPatches(ctx context.Context) (PatchReport, error) {
	runCtx, cancel := context.WithTimeout(ctx, patchScanTimeout)
	defer cancel()

	cmd := exec.CommandContext(runCtx, "powershell.exe",
		"-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
		"-EncodedCommand", encodePowerShell(scanUpdatesScript))
	var stdout, stderr bytes.Buffer
	cmd.Stdout = &stdout
	cmd.Stderr = &stderr
	if err := cmd.Run(); err != nil {
		msg := strings.TrimSpace(stderr.String())
		if len(msg) > 500 {
			msg = msg[:500]
		}
		return PatchReport{}, fmt.Errorf("windows update scan failed: %w: %s", err, msg)
	}
	return parsePatchScan(stdout.Bytes(), time.Now())
}

// encodePowerShell builds the UTF-16LE base64 form expected by -EncodedCommand.
func encodePowerShell(script string) string {
	units := utf16.Encode([]rune(script))
	buf := make([]byte, len(units)*2)
	for i, u := range units {
		buf[i*2] = byte(u)
		buf[i*2+1] = byte(u >> 8)
	}
	return base64.StdEncoding.EncodeToString(buf)
}
