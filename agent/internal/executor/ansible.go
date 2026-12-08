package executor

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"runtime"
	"strings"
	"time"
)

// Typed Ansible playbook runs (ADR-0012, S7.5). The server sends the approved
// single-file playbook and its validated variables inside the signed payload;
// the agent runs ansible-playbook against the local machine with fixed
// arguments, no shell, and reports the play recap. The agent never installs
// Ansible: the administrator installs it with the system package manager.

const (
	defaultAnsibleTimeout = 15 * time.Minute
	minAnsibleTimeout     = time.Minute
	maxAnsibleTimeout     = time.Hour
	maxAnsibleFailedTasks = 50
	maxAnsibleTaskName    = 300
	maxAnsibleMessage     = 1024
	maxAnsibleVersion     = 64
	ansibleWaitDelay      = 10 * time.Second
)

var ansibleVariableName = regexp.MustCompile(`^[a-z_][a-z0-9_]{0,63}$`)
var ansibleCoreVersion = regexp.MustCompile(`core ([0-9][0-9A-Za-z.+-]*)`)

// AnsibleAction is the signed playbook request.
type AnsibleAction struct {
	PlaybookName string         `json:"playbook_name"`
	Body         string         `json:"body"`
	SHA256       string         `json:"sha256"`
	CheckMode    bool           `json:"check_mode"`
	Variables    map[string]any `json:"variables"`
}

// AnsibleStats is the play recap for the local host.
type AnsibleStats struct {
	OK          int `json:"ok"`
	Changed     int `json:"changed"`
	Failed      int `json:"failed"`
	Unreachable int `json:"unreachable"`
	Skipped     int `json:"skipped"`
}

// AnsibleFailedTask names a task that failed and why.
type AnsibleFailedTask struct {
	Task    string `json:"task"`
	Message string `json:"message"`
}

// AnsibleOutcome is reported back so the server can show the result per device.
// SHA256 and CheckMode echo the approved action so the server can match them.
type AnsibleOutcome struct {
	Code           string              `json:"code"`
	SHA256         string              `json:"sha256"`
	CheckMode      bool                `json:"check_mode"`
	AnsibleVersion string              `json:"ansible_version"`
	Stats          AnsibleStats        `json:"stats"`
	FailedTasks    []AnsibleFailedTask `json:"failed_tasks"`
	Error          string              `json:"error"`
}

// Hooks replaced in tests.
var (
	ansibleGOOS     = runtime.GOOS
	ansibleLookPath = exec.LookPath
)

// ValidateAnsibleAction checks what the agent can check before running.
func ValidateAnsibleAction(a *AnsibleAction) error {
	if a == nil {
		return errors.New("missing ansible action")
	}
	if strings.TrimSpace(a.Body) == "" {
		return errors.New("empty playbook")
	}
	if err := VerifyIntegrity(a.Body, a.SHA256); err != nil {
		return err
	}
	for name, value := range a.Variables {
		if !ansibleVariableName.MatchString(name) {
			return fmt.Errorf("invalid variable name %q", name)
		}
		switch value.(type) {
		case string, float64, bool, json.Number:
		default:
			return fmt.Errorf("variable %q has an unsupported type", name)
		}
	}
	return nil
}

// ExecuteAnsible runs a verified playbook on this machine and reports the recap.
func ExecuteAnsible(ctx context.Context, job JobSpec) Result {
	action := job.Ansible
	outcome := AnsibleOutcome{FailedTasks: []AnsibleFailedTask{}}
	if action != nil {
		outcome.SHA256 = action.SHA256
		outcome.CheckMode = action.CheckMode
	}
	fail := func(code, msg string) Result {
		outcome.Code = code
		outcome.Error = clip(msg, maxAnsibleMessage)
		return Result{Status: "failed", ExitCode: -1, Stderr: msg, Ansible: &outcome}
	}

	if err := ValidateAnsibleAction(action); err != nil {
		return fail("invalid_action", err.Error())
	}
	if ansibleGOOS != "linux" {
		return fail("unsupported_os", "Ansible playbooks run only on Linux endpoints")
	}
	binary, err := ansibleLookPath("ansible-playbook")
	if err != nil {
		return fail("ansible_unavailable", "ansible-playbook is not installed on this endpoint (install ansible-core with the system package manager)")
	}

	timeout := time.Duration(job.TimeoutSeconds) * time.Second
	if timeout <= 0 {
		timeout = defaultAnsibleTimeout
	}
	if timeout < minAnsibleTimeout {
		timeout = minAnsibleTimeout
	}
	if timeout > maxAnsibleTimeout {
		timeout = maxAnsibleTimeout
	}
	runCtx, cancel := context.WithTimeout(ctx, timeout)
	defer cancel()

	workDir, err := os.MkdirTemp("", "rmm-ansible-*")
	if err != nil {
		return fail("failed", fmt.Sprintf("mkdirtemp: %v", err))
	}
	defer os.RemoveAll(workDir)
	if err := os.Chmod(workDir, 0o700); err != nil {
		return fail("failed", fmt.Sprintf("chmod: %v", err))
	}
	playbookPath := filepath.Join(workDir, "playbook.yml")
	varsPath := filepath.Join(workDir, "vars.json")
	variables := action.Variables
	if variables == nil {
		variables = map[string]any{}
	}
	varsJSON, err := json.Marshal(variables)
	if err != nil {
		return fail("invalid_action", fmt.Sprintf("encode variables: %v", err))
	}
	if err := os.WriteFile(playbookPath, []byte(action.Body), 0o600); err != nil {
		return fail("failed", fmt.Sprintf("write playbook: %v", err))
	}
	if err := os.WriteFile(varsPath, varsJSON, 0o600); err != nil {
		return fail("failed", fmt.Sprintf("write variables: %v", err))
	}

	outcome.AnsibleVersion = ansibleVersion(runCtx, binary, workDir)

	// Fixed argv, no shell: variables travel in a file, never on the command line.
	args := []string{"-i", "localhost,", "-c", "local", playbookPath, "-e", "@" + varsPath}
	if action.CheckMode {
		args = append(args, "--check", "--diff")
	}
	cmd := exec.CommandContext(runCtx, binary, args...)
	cmd.Dir = workDir
	cmd.Env = ansibleEnv(workDir)
	// Ansible starts child processes; do not wait forever for them to close
	// the output pipes once the playbook itself has been stopped.
	cmd.WaitDelay = ansibleWaitDelay
	var stdoutBuf, stderrBuf bytes.Buffer
	cmd.Stdout = &stdoutBuf
	cmd.Stderr = &stderrBuf
	runErr := cmd.Run()

	recap, parseErr := parseAnsibleOutput(stdoutBuf.Bytes())
	if parseErr == nil {
		outcome.Stats = recap.stats
		outcome.FailedTasks = recap.failed
	}
	stdout := truncate(stdoutBuf.String(), maxOutputBytes)
	stderr := truncate(stderrBuf.String(), maxOutputBytes)

	if errors.Is(runCtx.Err(), context.DeadlineExceeded) {
		outcome.Code = "timed_out"
		outcome.Error = "playbook exceeded its time limit"
		return Result{Status: "timed_out", ExitCode: 124, Stdout: stdout, Stderr: stderr, Ansible: &outcome}
	}
	exitCode := 0
	if runErr != nil {
		exitCode = 1
		var exitErr *exec.ExitError
		if errors.As(runErr, &exitErr) {
			exitCode = exitErr.ExitCode()
		}
	}
	switch {
	case exitCode == 0 && outcome.Stats.Failed == 0 && outcome.Stats.Unreachable == 0:
		outcome.Code = "ok"
		return Result{Status: "succeeded", ExitCode: 0, Stdout: stdout, Stderr: stderr, Ansible: &outcome}
	case outcome.Stats.Unreachable > 0 || exitCode == 4:
		outcome.Code = "unreachable"
	default:
		outcome.Code = "failed"
	}
	if parseErr != nil {
		outcome.Error = clip(fmt.Sprintf("ansible-playbook exited with %d: %s", exitCode, lastLine(stderr)), maxAnsibleMessage)
	}
	if exitCode == 0 {
		exitCode = 2
	}
	return Result{Status: "failed", ExitCode: exitCode, Stdout: stdout, Stderr: stderr, Ansible: &outcome}
}

// ansibleEnv keeps the process environment (PATH, proxies, locale) but
// replaces every ANSIBLE_* setting with a fixed, non-interactive one.
func ansibleEnv(workDir string) []string {
	env := make([]string, 0, len(os.Environ())+8)
	for _, kv := range os.Environ() {
		if strings.HasPrefix(kv, "ANSIBLE_") || strings.HasPrefix(kv, "HOME=") {
			continue
		}
		env = append(env, kv)
	}
	return append(env,
		"HOME="+workDir,
		"ANSIBLE_STDOUT_CALLBACK=default",
		"ANSIBLE_CALLBACK_RESULT_FORMAT=json",
		"ANSIBLE_LOAD_CALLBACK_PLUGINS=0",
		"ANSIBLE_NOCOLOR=1",
		"ANSIBLE_RETRY_FILES_ENABLED=0",
		"ANSIBLE_LOCAL_TEMP="+filepath.Join(workDir, ".ansible", "tmp"),
		"ANSIBLE_PYTHON_INTERPRETER=auto_silent",
		"ANSIBLE_FORCE_COLOR=0",
	)
}

func ansibleVersion(ctx context.Context, binary, workDir string) string {
	vctx, cancel := context.WithTimeout(ctx, 30*time.Second)
	defer cancel()
	cmd := exec.CommandContext(vctx, binary, "--version")
	cmd.Dir = workDir
	cmd.Env = ansibleEnv(workDir)
	out, err := cmd.Output()
	if err != nil {
		return ""
	}
	if m := ansibleCoreVersion.FindStringSubmatch(string(out)); m != nil {
		return clip(m[1], maxAnsibleVersion)
	}
	first, _, _ := strings.Cut(strings.TrimSpace(string(out)), "\n")
	return clip(first, maxAnsibleVersion)
}

type ansibleRecap struct {
	stats  AnsibleStats
	failed []AnsibleFailedTask
}

// The agent reads Ansible's default text output, which ships with ansible-core
// (the json callback lives in the ansible.posix collection, not installed by
// distribution ansible-core packages). Only two stable parts are relied on:
// the PLAY RECAP lines and the "fatal:"/"failed:" result lines, whose result is
// printed as one JSON object (ANSIBLE_CALLBACK_RESULT_FORMAT=json).
var (
	ansibleTaskLine   = regexp.MustCompile(`^TASK \[(.*)\] \**\s*$`)
	ansibleFatalLine  = regexp.MustCompile(`^(?:fatal|failed): \[[^\]]+\](?: \(item=.*\))?: (?:FAILED|UNREACHABLE)! => (\{.*\})\s*$`)
	ansibleItemFailed = regexp.MustCompile(`^failed: \[[^\]]+\] \(item=.*\) => (\{.*\})\s*$`)
	ansibleRecapLine  = regexp.MustCompile(`^\S+\s*:\s*ok=(\d+)\s+changed=(\d+)\s+unreachable=(\d+)\s+failed=(\d+)(?:\s+skipped=(\d+))?`)
)

func atoi(s string) int {
	n := 0
	for _, c := range s {
		if c < '0' || c > '9' {
			return n
		}
		n = n*10 + int(c-'0')
	}
	return n
}

func parseAnsibleOutput(raw []byte) (ansibleRecap, error) {
	recap := ansibleRecap{failed: []AnsibleFailedTask{}}
	lines := strings.Split(strings.ReplaceAll(string(raw), "\r\n", "\n"), "\n")
	task := ""
	inRecap := false
	sawRecap := false
	for i, line := range lines {
		if strings.HasPrefix(line, "PLAY RECAP") {
			inRecap, sawRecap = true, true
			continue
		}
		if inRecap {
			if m := ansibleRecapLine.FindStringSubmatch(line); m != nil {
				recap.stats.OK += atoi(m[1])
				recap.stats.Changed += atoi(m[2])
				recap.stats.Unreachable += atoi(m[3])
				recap.stats.Failed += atoi(m[4])
				recap.stats.Skipped += atoi(m[5])
			}
			continue
		}
		if m := ansibleTaskLine.FindStringSubmatch(line); m != nil {
			task = m[1]
			continue
		}
		m := ansibleFatalLine.FindStringSubmatch(line)
		if m == nil {
			m = ansibleItemFailed.FindStringSubmatch(line)
		}
		if m == nil {
			continue
		}
		// A failure under ignore_errors is followed by "...ignoring".
		if next := nextNonEmpty(lines, i+1); strings.TrimSpace(next) == "...ignoring" {
			continue
		}
		if len(recap.failed) >= maxAnsibleFailedTasks {
			continue
		}
		recap.failed = append(recap.failed, AnsibleFailedTask{
			Task:    clip(task, maxAnsibleTaskName),
			Message: clip(resultMessage(m[1]), maxAnsibleMessage),
		})
	}
	if !sawRecap {
		return recap, errors.New("ansible-playbook output has no PLAY RECAP")
	}
	return recap, nil
}

func nextNonEmpty(lines []string, from int) string {
	for _, l := range lines[from:] {
		if strings.TrimSpace(l) != "" {
			return l
		}
	}
	return ""
}

// resultMessage takes "msg" (or stderr) from a task result printed as JSON.
func resultMessage(raw string) string {
	var res map[string]any
	if err := json.Unmarshal([]byte(raw), &res); err != nil {
		return raw
	}
	for _, key := range []string{"msg", "stderr", "reason"} {
		if s, ok := res[key].(string); ok && s != "" {
			return s
		}
	}
	return raw
}

// clip cuts s to at most n runes.
func clip(s string, n int) string {
	r := []rune(s)
	if len(r) <= n {
		return s
	}
	return string(r[:n])
}

func lastLine(s string) string {
	s = strings.TrimSpace(s)
	if i := strings.LastIndex(s, "\n"); i >= 0 {
		return s[i+1:]
	}
	return s
}
