package executor

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"regexp"
	"strings"
	"time"

	"rmm/endpoint-agent/internal/consent"
)

// Typed Windows Update installs (ADR-0008, S6.3). The server sends the approved
// KBs and classifications; the agent runs a script compiled into its own binary
// and decides on the restart itself, never after the signed reboot deadline.

var kbPattern = regexp.MustCompile(`^KB\d{5,8}$`)

// Same allow-list as the server: no drivers or feature upgrades.
var allowedClassifications = map[string]bool{
	"Critical Updates":   true,
	"Security Updates":   true,
	"Definition Updates": true,
	"Update Rollups":     true,
	"Updates":            true,
}

const (
	maxPatchKBs          = 50
	defaultPatchTimeout  = 2 * time.Hour
	minPatchTimeout      = 15 * time.Minute
	restartPromptSeconds = 300
	restartDelaySeconds  = 120
	// Time the restart needs after the decision: prompt plus the shutdown delay.
	restartBudget = (restartPromptSeconds + restartDelaySeconds) * time.Second
)

// PatchAction is the signed Windows Update request.
type PatchAction struct {
	KBs             []string `json:"kbs"`
	Classifications []string `json:"classifications"`
	RebootPolicy    string   `json:"reboot_policy"`
	// Unix time after which the agent must not restart (end of the window); 0 = never.
	RebootDeadline int64 `json:"reboot_deadline"`
}

// PatchUpdateResult is the outcome of one update.
type PatchUpdateResult struct {
	KB             *string `json:"kb"`
	Title          string  `json:"title"`
	UpdateID       string  `json:"update_id"`
	Result         string  `json:"result"`
	HResult        int64   `json:"hresult"`
	RebootRequired bool    `json:"reboot_required"`
}

// PatchOutcome is reported back so the server can show per-device state.
type PatchOutcome struct {
	Code           string              `json:"code"`
	Updates        []PatchUpdateResult `json:"updates"`
	RebootRequired bool                `json:"reboot_required"`
	RebootStatus   string              `json:"reboot_status"`
	Error          string              `json:"error"`
}

// Hooks replaced in tests.
var (
	installUpdates = runInstallScript
	askRestart     = consent.AskRestart
	scheduleReboot = scheduleSystemReboot
	nowFunc        = time.Now
)

// ValidatePatchAction applies the same rules as the server.
func ValidatePatchAction(a *PatchAction) error {
	if a == nil {
		return errors.New("missing patch action")
	}
	if len(a.KBs) == 0 && len(a.Classifications) == 0 {
		return errors.New("no updates selected")
	}
	if len(a.KBs) > maxPatchKBs {
		return fmt.Errorf("too many KBs (%d)", len(a.KBs))
	}
	for _, kb := range a.KBs {
		if !kbPattern.MatchString(kb) {
			return fmt.Errorf("invalid KB %q", kb)
		}
	}
	for _, c := range a.Classifications {
		if !allowedClassifications[c] {
			return fmt.Errorf("classification %q not allowed", c)
		}
	}
	switch a.RebootPolicy {
	case "never", "if_required":
	default:
		return fmt.Errorf("invalid reboot policy %q", a.RebootPolicy)
	}
	if a.RebootDeadline < 0 {
		return errors.New("invalid reboot deadline")
	}
	return nil
}

// installReport is what the embedded script prints.
type installReport struct {
	Code           string              `json:"code"`
	Updates        []PatchUpdateResult `json:"updates"`
	RebootRequired bool                `json:"reboot_required"`
}

func parseInstallReport(raw []byte) (installReport, error) {
	var rep installReport
	trimmed := strings.TrimSpace(string(raw))
	// PowerShell may print warnings first; the report is the last line.
	if i := strings.LastIndex(trimmed, "\n"); i >= 0 {
		trimmed = strings.TrimSpace(trimmed[i+1:])
	}
	if err := json.Unmarshal([]byte(trimmed), &rep); err != nil {
		return rep, fmt.Errorf("parse install report: %w", err)
	}
	switch rep.Code {
	case "ok", "partial", "not_applicable", "failed":
	default:
		return rep, fmt.Errorf("unexpected install code %q", rep.Code)
	}
	if rep.Updates == nil {
		rep.Updates = []PatchUpdateResult{}
	}
	for i := range rep.Updates {
		u := &rep.Updates[i]
		if u.KB != nil && !kbPattern.MatchString(*u.KB) {
			u.KB = nil
		}
		if len(u.Title) > 512 {
			u.Title = u.Title[:512]
		}
		if u.Title == "" {
			u.Title = "(sin título)"
		}
	}
	return rep, nil
}

func patchTimeout(seconds int) time.Duration {
	d := time.Duration(seconds) * time.Second
	if d < minPatchTimeout || d > defaultPatchTimeout {
		d = defaultPatchTimeout
	}
	// Leave room for the restart prompt within the job timeout.
	return d - restartBudget
}

// ExecutePatch installs the approved updates and then decides on the restart.
func ExecutePatch(ctx context.Context, job JobSpec) Result {
	if err := ValidatePatchAction(job.Patch); err != nil {
		return Result{Status: "failed", ExitCode: -1, Stderr: err.Error(),
			Patch: &PatchOutcome{Code: "invalid_action", Updates: []PatchUpdateResult{}, RebootStatus: "not_required", Error: err.Error()}}
	}
	action := *job.Patch

	runCtx, cancel := context.WithTimeout(ctx, patchTimeout(job.TimeoutSeconds))
	defer cancel()
	rep, stderr, err := installUpdates(runCtx, action)
	if errors.Is(runCtx.Err(), context.DeadlineExceeded) {
		return Result{Status: "timed_out", ExitCode: 124, Stderr: stderr,
			Patch: &PatchOutcome{Code: "timed_out", Updates: []PatchUpdateResult{}, RebootStatus: "not_required"}}
	}
	if err != nil {
		code := "failed"
		if errors.Is(err, errPatchUnsupported) {
			code = "unavailable"
		}
		msg := truncate(err.Error(), 1024)
		return Result{Status: "failed", ExitCode: -1, Stderr: truncate(stderr, maxOutputBytes),
			Patch: &PatchOutcome{Code: code, Updates: []PatchUpdateResult{}, RebootStatus: "not_required", Error: msg}}
	}

	outcome := &PatchOutcome{Code: rep.Code, Updates: rep.Updates, RebootRequired: rep.RebootRequired}
	outcome.RebootStatus = decideRestart(action, rep.RebootRequired)

	res := Result{Status: "succeeded", ExitCode: 0, Stdout: summarize(rep), Patch: outcome}
	if rep.Code == "failed" || rep.Code == "partial" {
		res.Status = "failed"
		res.ExitCode = 1
		res.Stderr = "one or more updates failed to install"
	}
	return res
}

// decideRestart restarts only when allowed, before the signed deadline, and
// after warning the console user, who may postpone it.
func decideRestart(action PatchAction, required bool) string {
	if !required {
		return "not_required"
	}
	if action.RebootPolicy != "if_required" || action.RebootDeadline == 0 {
		return "not_allowed"
	}
	deadline := time.Unix(action.RebootDeadline, 0)
	if nowFunc().Add(restartBudget).After(deadline) {
		return "outside_window"
	}
	answer, err := askRestart(
		"Se instalaron actualizaciones de Windows aprobadas por su departamento de TI.\n\n"+
			"El equipo se reiniciará en 2 minutos. Guarde su trabajo.\n\n"+
			"¿Reiniciar? Pulse No para posponerlo.",
		restartPromptSeconds,
	)
	if err == nil && answer == consent.AnswerNo {
		return "postponed"
	}
	// Nobody signed in, or no reply: restart within the window as approved.
	if nowFunc().Add(restartDelaySeconds * time.Second).After(deadline) {
		return "outside_window"
	}
	if err := scheduleReboot(restartDelaySeconds); err != nil {
		return "failed"
	}
	return "scheduled"
}

func summarize(rep installReport) string {
	var b strings.Builder
	for _, u := range rep.Updates {
		kb := "-"
		if u.KB != nil {
			kb = *u.KB
		}
		fmt.Fprintf(&b, "%s %s: %s\n", kb, u.Title, u.Result)
	}
	return truncate(b.String(), maxOutputBytes)
}

var errPatchUnsupported = errors.New("windows update is only available on Windows")
