package executor

import (
	"context"
	"errors"
	"fmt"
	"os/exec"
	"path/filepath"
	"regexp"
	"strconv"
	"strings"
	"time"
)

// Typed WinGet actions (ADR-0008). The server sends structured arguments; the
// agent re-validates them and runs winget.exe with a fixed argv, never a shell.

var (
	packageIDPattern = regexp.MustCompile(`^[A-Za-z0-9][A-Za-z0-9.+_-]{0,127}$`)
	versionPattern   = regexp.MustCompile(`^[A-Za-z0-9][A-Za-z0-9.+_-]{0,63}$`)
)

// WinGet result codes (HRESULTs reported as the process exit code).
const (
	wingetNoApplicationsFound     uint32 = 0x8A150014
	wingetUpdateNotApplicable     uint32 = 0x8A15002B
	wingetPackageAlreadyInstalled uint32 = 0x8A150061
)

const (
	defaultSoftwareTimeout = 30 * time.Minute
	maxSoftwareTimeout     = 2 * time.Hour
	listTimeout            = 2 * time.Minute
)

// SoftwareAction is the signed, structured WinGet request.
type SoftwareAction struct {
	Operation string `json:"operation"`
	PackageID string `json:"package_id"`
	Version   string `json:"version"`
}

// SoftwareOutcome is reported back so the server can verify the end state.
type SoftwareOutcome struct {
	Operation        string `json:"operation"`
	PackageID        string `json:"package_id"`
	Code             string `json:"code"`
	WingetExitCode   uint32 `json:"winget_exit_code"`
	Installed        *bool  `json:"installed"`
	InstalledVersion string `json:"installed_version"`
	CheckError       string `json:"check_error"`
}

// Hooks replaced in tests; production code locates and runs the real winget.exe.
var (
	locateWinget = findWinget
	runWinget    = runCommand
)

// ValidateSoftwareAction applies the same rules as the server.
func ValidateSoftwareAction(a *SoftwareAction) error {
	if a == nil {
		return errors.New("missing software action")
	}
	switch a.Operation {
	case "install", "upgrade", "uninstall":
	default:
		return fmt.Errorf("unsupported operation %q", a.Operation)
	}
	if !packageIDPattern.MatchString(a.PackageID) {
		return fmt.Errorf("invalid package id %q", a.PackageID)
	}
	if a.Version != "" {
		if a.Operation == "uninstall" {
			return errors.New("uninstall does not accept a version")
		}
		if !versionPattern.MatchString(a.Version) {
			return fmt.Errorf("invalid version %q", a.Version)
		}
	}
	return nil
}

// wingetArgs builds the fixed argv for an action; every value was validated.
func wingetArgs(a SoftwareAction) []string {
	common := []string{
		"--id", a.PackageID, "--exact", "--source", "winget",
		"--silent", "--accept-source-agreements", "--disable-interactivity",
	}
	switch a.Operation {
	case "uninstall":
		return append([]string{"uninstall"}, common...)
	default:
		args := append([]string{a.Operation}, common...)
		args = append(args, "--scope", "machine", "--accept-package-agreements")
		if a.Version != "" {
			args = append(args, "--version", a.Version)
		}
		return args
	}
}

func listArgs(packageID string) []string {
	return []string{
		"list", "--id", packageID, "--exact", "--source", "winget",
		"--accept-source-agreements", "--disable-interactivity",
	}
}

// classify maps a winget exit code to an outcome code and run status.
func classify(operation string, exitCode uint32) (code string, ok bool) {
	switch {
	case exitCode == 0:
		return "ok", true
	case operation == "uninstall" && exitCode == wingetNoApplicationsFound:
		return "not_applicable", true
	case operation == "upgrade" && exitCode == wingetNoApplicationsFound:
		return "not_installed", false
	case operation != "uninstall" && (exitCode == wingetUpdateNotApplicable || exitCode == wingetPackageAlreadyInstalled):
		return "not_applicable", true
	default:
		return "action_failed", false
	}
}

// parseListedVersion finds the version column next to the package id in the
// table printed by `winget list`. It returns "" when the id is not shown
// (for example when winget truncates a long id).
func parseListedVersion(output, packageID string) string {
	for _, line := range strings.Split(output, "\n") {
		fields := strings.Fields(line)
		for i, f := range fields {
			if !strings.EqualFold(f, packageID) || i+1 >= len(fields) {
				continue
			}
			version := fields[i+1]
			// Unknown versions are shown as "< 1.2" or "> 1.2".
			if (version == "<" || version == ">") && i+2 < len(fields) {
				version += " " + fields[i+2]
			}
			return version
		}
	}
	return ""
}

// cleanOutput drops winget progress redraws (carriage returns, spinners).
func cleanOutput(raw string) string {
	var lines []string
	for _, line := range strings.Split(strings.ReplaceAll(raw, "\r\n", "\n"), "\n") {
		if i := strings.LastIndex(line, "\r"); i >= 0 {
			line = line[i+1:]
		}
		line = strings.TrimRight(strings.ReplaceAll(line, "\b", ""), " ")
		if strings.Trim(line, `-\|/ `) == "" {
			continue
		}
		lines = append(lines, line)
	}
	return strings.Join(lines, "\n")
}

func softwareTimeout(seconds int) time.Duration {
	d := time.Duration(seconds) * time.Second
	if d < time.Minute || d > maxSoftwareTimeout {
		return defaultSoftwareTimeout
	}
	return d
}

// ExecuteSoftware runs a validated WinGet action and checks the end state.
func ExecuteSoftware(ctx context.Context, job JobSpec) Result {
	if err := ValidateSoftwareAction(job.Software); err != nil {
		out := &SoftwareOutcome{Code: "invalid_action"}
		if job.Software != nil {
			out.Operation, out.PackageID = job.Software.Operation, job.Software.PackageID
		}
		return Result{Status: "failed", ExitCode: -1, Stderr: err.Error(), Software: out}
	}
	action := *job.Software
	outcome := &SoftwareOutcome{Operation: action.Operation, PackageID: action.PackageID}

	exe, err := locateWinget()
	if err != nil {
		outcome.Code = "winget_unavailable"
		return Result{Status: "failed", ExitCode: -1, Stderr: err.Error(), Software: outcome}
	}

	runCtx, cancel := context.WithTimeout(ctx, softwareTimeout(job.TimeoutSeconds))
	defer cancel()
	stdout, exitCode, runErr := runWinget(runCtx, exe, wingetArgs(action))
	stdout = truncate(cleanOutput(stdout), maxOutputBytes)
	outcome.WingetExitCode = exitCode

	if errors.Is(runCtx.Err(), context.DeadlineExceeded) {
		outcome.Code = "timed_out"
		return Result{Status: "timed_out", ExitCode: 124, Stdout: stdout, Software: outcome}
	}
	if runErr != nil {
		outcome.Code = "action_failed"
		return Result{Status: "failed", ExitCode: -1, Stdout: stdout, Stderr: runErr.Error(), Software: outcome}
	}

	code, ok := classify(action.Operation, exitCode)
	outcome.Code = code
	checkInstalled(ctx, exe, outcome)

	res := Result{Status: "succeeded", ExitCode: 0, Stdout: stdout, Software: outcome}
	if !ok {
		res.Status = "failed"
		res.ExitCode = int(int32(exitCode))
		res.Stderr = fmt.Sprintf("winget exited with 0x%08X (%s)", exitCode, code)
	}
	return res
}

// checkInstalled runs `winget list` so the server can verify the end state.
func checkInstalled(ctx context.Context, exe string, outcome *SoftwareOutcome) {
	listCtx, cancel := context.WithTimeout(ctx, listTimeout)
	defer cancel()
	out, exitCode, err := runWinget(listCtx, exe, listArgs(outcome.PackageID))
	switch {
	case err != nil:
		outcome.CheckError = err.Error()
	case exitCode == 0:
		installed := true
		outcome.Installed = &installed
		outcome.InstalledVersion = parseListedVersion(cleanOutput(out), outcome.PackageID)
	case exitCode == wingetNoApplicationsFound:
		installed := false
		outcome.Installed = &installed
	default:
		outcome.CheckError = fmt.Sprintf("winget list exited with 0x%08X", exitCode)
	}
}

// newestAppInstaller picks the winget.exe from the App Installer folder with the
// highest version, e.g. ...\Microsoft.DesktopAppInstaller_1.21.3482.0_x64__8wekyb3d8bbwe\winget.exe.
func newestAppInstaller(paths []string) string {
	best, bestVersion := "", []int(nil)
	for _, p := range paths {
		dir := filepath.Base(filepath.Dir(p))
		parts := strings.Split(dir, "_")
		if len(parts) < 2 {
			continue
		}
		version := parseDottedVersion(parts[1])
		if version == nil {
			continue
		}
		if best == "" || compareVersions(version, bestVersion) > 0 {
			best, bestVersion = p, version
		}
	}
	return best
}

func parseDottedVersion(s string) []int {
	var out []int
	for _, seg := range strings.Split(s, ".") {
		n, err := strconv.Atoi(seg)
		if err != nil || n < 0 {
			return nil
		}
		out = append(out, n)
	}
	return out
}

func compareVersions(a, b []int) int {
	for i := 0; i < len(a) || i < len(b); i++ {
		var x, y int
		if i < len(a) {
			x = a[i]
		}
		if i < len(b) {
			y = b[i]
		}
		if x != y {
			if x > y {
				return 1
			}
			return -1
		}
	}
	return 0
}

// runCommand runs exe with a fixed argv and returns stdout and the exit code.
// err is set only when the process could not be run at all.
func runCommand(ctx context.Context, exe string, args []string) (string, uint32, error) {
	cmd := exec.CommandContext(ctx, exe, args...)
	var buf strings.Builder
	cmd.Stdout = &buf
	cmd.Stderr = &buf
	err := cmd.Run()
	var exitErr *exec.ExitError
	if errors.As(err, &exitErr) {
		return buf.String(), uint32(exitErr.ExitCode()), nil
	}
	if err != nil {
		return buf.String(), 0, err
	}
	return buf.String(), 0, nil
}
