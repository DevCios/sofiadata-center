package executor

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"time"
)

const maxOutputBytes = 64 * 1024

// JobSpec describes an authorized job dispatched by the Core: a library script
// (Kind "script" or empty) or a typed action such as a WinGet operation.
type JobSpec struct {
	RunID          string          `json:"run_id"`
	JobID          string          `json:"job_id"`
	Kind           string          `json:"kind"`
	Software       *SoftwareAction `json:"software,omitempty"`
	Patch          *PatchAction    `json:"patch,omitempty"`
	Ansible        *AnsibleAction  `json:"ansible,omitempty"`
	ScriptName     string          `json:"script_name"`
	Shell          string          `json:"shell"`
	Body           string          `json:"body"`
	SHA256Hash     string          `json:"sha256_hash"`
	Parameters     map[string]any  `json:"parameters"`
	TimeoutSeconds int             `json:"timeout_seconds"`
}

// Result holds the bounded execution outcome reported back to the Core.
type Result struct {
	Status   string `json:"status"`
	ExitCode int    `json:"exit_code"`
	Stdout   string `json:"stdout"`
	Stderr   string `json:"stderr"`
	// Software is the structured outcome of a typed WinGet action.
	Software *SoftwareOutcome `json:"software,omitempty"`
	// Patch is the structured outcome of a Windows Update install.
	Patch *PatchOutcome `json:"patch,omitempty"`
	// Ansible is the play recap of a playbook run.
	Ansible *AnsibleOutcome `json:"ansible,omitempty"`
}

// Run executes a verified job according to its kind and fails closed on any
// kind this agent does not know.
func Run(ctx context.Context, job JobSpec) Result {
	switch job.Kind {
	case "", "script":
		return Execute(ctx, job)
	case "software":
		return ExecuteSoftware(ctx, job)
	case "patch":
		return ExecutePatch(ctx, job)
	case "ansible":
		return ExecuteAnsible(ctx, job)
	default:
		return Result{Status: "failed", ExitCode: -1, Stderr: fmt.Sprintf("unsupported job kind %q", job.Kind)}
	}
}

// VerifyIntegrity validates the SHA-256 digest of the script body before execution.
func VerifyIntegrity(body, expectedSHA256 string) error {
	sum := sha256.Sum256([]byte(body))
	actual := hex.EncodeToString(sum[:])
	if actual != expectedSHA256 {
		return fmt.Errorf("script sha256 mismatch: expected %s got %s", expectedSHA256, actual)
	}
	return nil
}

// Execute verifies script integrity and runs it under a strict timeout.
func Execute(ctx context.Context, job JobSpec) Result {
	if err := VerifyIntegrity(job.Body, job.SHA256Hash); err != nil {
		return Result{
			Status:   "failed",
			ExitCode: -1,
			Stderr:   err.Error(),
		}
	}

	timeout := time.Duration(job.TimeoutSeconds) * time.Second
	if timeout < 10*time.Second || timeout > 3600*time.Second {
		timeout = 120 * time.Second
	}
	runCtx, cancel := context.WithTimeout(ctx, timeout)
	defer cancel()

	tmpDir, err := os.MkdirTemp("", "rmm-job-*")
	if err != nil {
		return Result{Status: "failed", ExitCode: -1, Stderr: fmt.Sprintf("mkdirtemp: %v", err)}
	}
	defer os.RemoveAll(tmpDir)

	ext := ".ps1"
	if job.Shell == "sh" {
		ext = ".sh"
	}
	scriptPath := filepath.Join(tmpDir, "script"+ext)
	if err := os.WriteFile(scriptPath, []byte(job.Body), 0o600); err != nil {
		return Result{Status: "failed", ExitCode: -1, Stderr: fmt.Sprintf("write script: %v", err)}
	}

	var cmd *exec.Cmd
	if job.Shell == "pwsh" {
		cmd = exec.CommandContext(
			runCtx,
			"pwsh",
			"-NoProfile",
			"-NonInteractive",
			"-ExecutionPolicy", "Bypass",
			"-File", scriptPath,
		)
	} else {
		cmd = exec.CommandContext(runCtx, "sh", scriptPath)
	}

	// Pass validated parameters via isolated RMM_PARAM_* environment variables (prevents shell injection)
	cmd.Env = os.Environ()
	for k, v := range job.Parameters {
		cmd.Env = append(cmd.Env, fmt.Sprintf("RMM_PARAM_%s=%v", k, v))
	}

	var stdoutBuf, stderrBuf bytes.Buffer
	cmd.Stdout = &stdoutBuf
	cmd.Stderr = &stderrBuf

	runErr := cmd.Run()
	stdout := truncate(stdoutBuf.String(), maxOutputBytes)
	stderr := truncate(stderrBuf.String(), maxOutputBytes)

	if errors.Is(runCtx.Err(), context.DeadlineExceeded) {
		return Result{Status: "timed_out", ExitCode: 124, Stdout: stdout, Stderr: stderr}
	}
	if runErr != nil {
		exitCode := 1
		var exitErr *exec.ExitError
		if errors.As(runErr, &exitErr) {
			exitCode = exitErr.ExitCode()
		}
		if stderr == "" {
			stderr = runErr.Error()
		}
		return Result{Status: "failed", ExitCode: exitCode, Stdout: stdout, Stderr: stderr}
	}

	return Result{Status: "succeeded", ExitCode: 0, Stdout: stdout, Stderr: stderr}
}

func truncate(s string, max int) string {
	if len(s) <= max {
		return s
	}
	return s[:max]
}
