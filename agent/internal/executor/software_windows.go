//go:build windows

package executor

import (
	"errors"
	"os"
	"os/exec"
	"path/filepath"
)

// findWinget locates winget.exe. Under LocalSystem it is usually not on PATH,
// so the App Installer package folders are searched as well (ADR-0008).
func findWinget() (string, error) {
	if path, err := exec.LookPath("winget.exe"); err == nil {
		return path, nil
	}
	programFiles := os.Getenv("ProgramFiles")
	if programFiles == "" {
		programFiles = `C:\Program Files`
	}
	pattern := filepath.Join(programFiles, "WindowsApps", "Microsoft.DesktopAppInstaller_*__8wekyb3d8bbwe", "winget.exe")
	matches, _ := filepath.Glob(pattern)
	if best := newestAppInstaller(matches); best != "" {
		return best, nil
	}
	return "", errors.New("winget.exe not found (App Installer is not installed for this machine)")
}
