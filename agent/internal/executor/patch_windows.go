//go:build windows

package executor

import (
	"bytes"
	"context"
	_ "embed"
	"encoding/base64"
	"encoding/json"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"strconv"
	"strings"
	"unicode/utf16"
)

// installUpdatesScript is compiled into the agent; the server never sends it (ADR-0008).
//
//go:embed install_updates.ps1
var installUpdatesScript string

// runInstallScript searches, downloads and installs the approved updates.
// The selection travels in an environment variable, never in the command line.
func runInstallScript(ctx context.Context, action PatchAction) (installReport, string, error) {
	request, err := json.Marshal(map[string][]string{
		"kbs":             nonNil(action.KBs),
		"classifications": nonNil(action.Classifications),
	})
	if err != nil {
		return installReport{}, "", err
	}
	cmd := exec.CommandContext(ctx, "powershell.exe",
		"-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
		"-EncodedCommand", encodeScript(installUpdatesScript))
	cmd.Env = append(os.Environ(), "RMM_PATCH_REQUEST="+string(request))
	var stdout, stderr bytes.Buffer
	cmd.Stdout = &stdout
	cmd.Stderr = &stderr
	if err := cmd.Run(); err != nil {
		msg := strings.TrimSpace(stderr.String())
		return installReport{}, msg, fmt.Errorf("windows update install failed: %w: %s", err, truncate(msg, 500))
	}
	rep, err := parseInstallReport(stdout.Bytes())
	return rep, stderr.String(), err
}

// scheduleSystemReboot asks Windows for a planned restart with a fixed argv.
func scheduleSystemReboot(delaySeconds int) error {
	shutdown := filepath.Join(os.Getenv("SystemRoot"), "System32", "shutdown.exe")
	out, err := exec.Command(shutdown,
		"/r", "/t", strconv.Itoa(delaySeconds),
		"/d", "p:2:17", // planned: operating system hotfix
		"/c", "SOFIA DATA: reinicio programado para completar actualizaciones de Windows.",
	).CombinedOutput()
	if err != nil {
		return fmt.Errorf("shutdown.exe: %w: %s", err, strings.TrimSpace(string(out)))
	}
	return nil
}

func nonNil(v []string) []string {
	if v == nil {
		return []string{}
	}
	return v
}

// encodeScript builds the UTF-16LE base64 form expected by -EncodedCommand.
func encodeScript(script string) string {
	units := utf16.Encode([]rune(script))
	buf := make([]byte, len(units)*2)
	for i, u := range units {
		buf[i*2] = byte(u)
		buf[i*2+1] = byte(u >> 8)
	}
	return base64.StdEncoding.EncodeToString(buf)
}
