package executor

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"runtime"
	"strings"
	"testing"
	"time"
)

const testPlaybook = "- hosts: localhost\n  tasks:\n    - ansible.builtin.ping:\n"

func ansibleJob(body string, check bool, vars map[string]any) JobSpec {
	sum := sha256.Sum256([]byte(body))
	return JobSpec{RunID: "r", Kind: "ansible", TimeoutSeconds: 600, Ansible: &AnsibleAction{
		PlaybookName: "Ping", Body: body, SHA256: hex.EncodeToString(sum[:]), CheckMode: check, Variables: vars,
	}}
}

func withAnsibleHooks(t *testing.T, goos string, look func(string) (string, error)) {
	t.Helper()
	oldOS, oldLook := ansibleGOOS, ansibleLookPath
	ansibleGOOS, ansibleLookPath = goos, look
	t.Cleanup(func() { ansibleGOOS, ansibleLookPath = oldOS, oldLook })
}

// fakeAnsible installs a shell script standing in for ansible-playbook that
// records its arguments, environment and variables file, prints the given
// output and exits with the given code.
func fakeAnsible(t *testing.T, output string, exit int, sleep int) string {
	t.Helper()
	if runtime.GOOS != "linux" {
		t.Skip("the fake ansible-playbook is a POSIX shell script")
	}
	dir := t.TempDir()
	if err := os.WriteFile(filepath.Join(dir, "out.json"), []byte(output), 0o600); err != nil {
		t.Fatal(err)
	}
	script := fmt.Sprintf(`#!/bin/sh
if [ "$1" = "--version" ]; then echo "ansible-playbook [core 2.16.3]"; echo "  python version = 3.12"; exit 0; fi
printf '%%s\n' "$@" > %[1]s/args
echo "HOME=$HOME CB=$ANSIBLE_STDOUT_CALLBACK RETRY=$ANSIBLE_RETRY_FILES_ENABLED EVIL=$ANSIBLE_BECOME_PASS" > %[1]s/env
for a in "$@"; do case "$a" in @*) cat "${a#@}" > %[1]s/vars;; esac; done
for a in "$@"; do case "$a" in *playbook.yml) cat "$a" > %[1]s/playbook; ls -ld "$(dirname "$a")" | cut -c1-10 > %[1]s/mode;; esac; done
sleep %[3]d
cat %[1]s/out.json
exit %[2]d
`, dir, exit, sleep)
	bin := filepath.Join(dir, "ansible-playbook")
	if err := os.WriteFile(bin, []byte(script), 0o700); err != nil {
		t.Fatal(err)
	}
	withAnsibleHooks(t, "linux", func(string) (string, error) { return bin, nil })
	return dir
}

func read(t *testing.T, path string) string {
	t.Helper()
	b, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	return string(b)
}

const okOutput = `
PLAY [Ping] ********************************************************************

TASK [ping] ********************************************************************
ok: [localhost]

TASK [Escribir archivo] ********************************************************
changed: [localhost]

TASK [Opcional] ****************************************************************
skipping: [localhost]

PLAY RECAP *********************************************************************
localhost                  : ok=2    changed=1    unreachable=0    failed=0    skipped=1    rescued=0    ignored=0
`

func TestValidateAnsibleActionRejects(t *testing.T) {
	good := ansibleJob(testPlaybook, false, map[string]any{"msg": "hola", "port": float64(22), "on": true})
	if err := ValidateAnsibleAction(good.Ansible); err != nil {
		t.Fatalf("valid action rejected: %v", err)
	}
	tampered := ansibleJob(testPlaybook, false, nil)
	tampered.Ansible.Body += "    - ansible.builtin.shell: rm -rf /\n"
	badName := ansibleJob(testPlaybook, false, map[string]any{"Bad-Name": "x"})
	badType := ansibleJob(testPlaybook, false, map[string]any{"list": []any{"a"}})
	empty := ansibleJob(" ", false, nil)
	for name, a := range map[string]*AnsibleAction{
		"nil": nil, "tampered": tampered.Ansible, "name": badName.Ansible, "type": badType.Ansible, "empty": empty.Ansible,
	} {
		if err := ValidateAnsibleAction(a); err == nil {
			t.Errorf("%s: expected rejection", name)
		}
	}
}

func TestExecuteAnsibleFailsClosedBeforeRunning(t *testing.T) {
	called := false
	look := func(string) (string, error) { called = true; return "", errors.New("not found") }

	withAnsibleHooks(t, "windows", look)
	res := Run(context.Background(), ansibleJob(testPlaybook, true, nil))
	if res.Status != "failed" || res.Ansible == nil || res.Ansible.Code != "unsupported_os" || !res.Ansible.CheckMode {
		t.Fatalf("windows: %+v %+v", res, res.Ansible)
	}

	withAnsibleHooks(t, "linux", look)
	res = Run(context.Background(), ansibleJob(testPlaybook, false, nil))
	if res.Ansible == nil || res.Ansible.Code != "ansible_unavailable" || !called {
		t.Fatalf("unavailable: %+v", res.Ansible)
	}

	tampered := ansibleJob(testPlaybook, false, nil)
	tampered.Ansible.Body = "- hosts: all\n"
	res = Run(context.Background(), tampered)
	if res.Ansible == nil || res.Ansible.Code != "invalid_action" || res.Ansible.SHA256 != tampered.Ansible.SHA256 {
		t.Fatalf("tampered: %+v", res.Ansible)
	}
}

func TestExecuteAnsibleRunsWithFixedArgumentsAndReportsRecap(t *testing.T) {
	dir := fakeAnsible(t, "[WARNING]: noise\n"+okOutput, 0, 0)
	t.Setenv("ANSIBLE_BECOME_PASS", "leaked")
	job := ansibleJob(testPlaybook, false, map[string]any{"msg": "$(reboot); `id`", "port": float64(22)})

	res := Run(context.Background(), job)
	if res.Status != "succeeded" || res.ExitCode != 0 {
		t.Fatalf("result: %+v", res)
	}
	got := res.Ansible
	if got.Code != "ok" || got.SHA256 != job.Ansible.SHA256 || got.CheckMode || got.AnsibleVersion != "2.16.3" {
		t.Fatalf("outcome: %+v", got)
	}
	if got.Stats != (AnsibleStats{OK: 2, Changed: 1, Skipped: 1}) || len(got.FailedTasks) != 0 {
		t.Fatalf("stats: %+v", got)
	}

	args := strings.Split(strings.TrimSpace(read(t, filepath.Join(dir, "args"))), "\n")
	if len(args) != 7 || args[0] != "-i" || args[1] != "localhost," || args[2] != "-c" || args[3] != "local" ||
		!strings.HasSuffix(args[4], "/playbook.yml") || args[5] != "-e" || !strings.HasPrefix(args[6], "@") {
		t.Fatalf("argv: %q", args)
	}
	if v := read(t, filepath.Join(dir, "vars")); v != `{"msg":"$(reboot); `+"`id`"+`","port":22}` {
		t.Fatalf("vars file: %s", v)
	}
	if read(t, filepath.Join(dir, "playbook")) != testPlaybook {
		t.Fatal("playbook body differs")
	}
	if mode := strings.TrimSpace(read(t, filepath.Join(dir, "mode"))); mode != "drwx------" {
		t.Fatalf("work dir mode %s", mode)
	}
	env := read(t, filepath.Join(dir, "env"))
	if !strings.Contains(env, "CB=default RETRY=0 EVIL=\n") || !strings.Contains(env, "HOME=/") {
		t.Fatalf("env: %q", env)
	}
	home := strings.TrimPrefix(strings.Fields(env)[0], "HOME=")
	if _, err := os.Stat(home); !os.IsNotExist(err) {
		t.Fatalf("temporary HOME %s not removed", home)
	}

	// Check mode adds --check --diff and nothing else.
	fakeAnsible(t, okOutput, 0, 0)
	res = Run(context.Background(), ansibleJob(testPlaybook, true, nil))
	if res.Status != "succeeded" || !res.Ansible.CheckMode {
		t.Fatalf("check: %+v", res.Ansible)
	}
}

func TestExecuteAnsibleReportsFailedTasks(t *testing.T) {
	long := strings.Repeat("é", 2000)
	tasks := make([]string, 0, 60)
	for i := 0; i < 60; i++ {
		tasks = append(tasks, fmt.Sprintf("TASK [t%d] ****\nfatal: [localhost]: FAILED! => {\"changed\": false, \"msg\": %q}\n", i, long))
	}
	ignored := "TASK [ignored] ****\nfatal: [localhost]: FAILED! => {\"msg\": \"x\"}\n...ignoring\n"
	loop := "TASK [bucle] ****\nfailed: [localhost] (item=a) => {\"ansible_loop_var\": \"item\", \"msg\": \"falló a\"}\n"
	output := "PLAY [p] ****\n\n" + ignored + loop + strings.Join(tasks, "") +
		"\nPLAY RECAP ****\nlocalhost : ok=1 changed=0 unreachable=0 failed=61 skipped=0 rescued=0 ignored=1\n"
	fakeAnsible(t, output, 2, 0)

	res := Run(context.Background(), ansibleJob(testPlaybook, false, nil))
	got := res.Ansible
	if res.Status != "failed" || res.ExitCode != 2 || got.Code != "failed" || got.Stats.Failed != 61 {
		t.Fatalf("result: %+v %+v", res.Status, got)
	}
	if len(got.FailedTasks) != maxAnsibleFailedTasks {
		t.Fatalf("failed tasks: %d", len(got.FailedTasks))
	}
	if f := got.FailedTasks[0]; f.Task != "bucle" || f.Message != "falló a" {
		t.Fatalf("loop item failure: %+v", f)
	}
	if f := got.FailedTasks[1]; f.Task != "t0" || len([]rune(f.Message)) != maxAnsibleMessage {
		t.Fatalf("message not clipped: %q %d", f.Task, len([]rune(f.Message)))
	}

	unreachable := "TASK [Gathering Facts] ****\nfatal: [localhost]: UNREACHABLE! => {\"changed\": false, \"msg\": \"sin conexión\", \"unreachable\": true}\n\nPLAY RECAP ****\nlocalhost : ok=0 changed=0 unreachable=1 failed=0 skipped=0 rescued=0 ignored=0\n"
	fakeAnsible(t, unreachable, 4, 0)
	if res := Run(context.Background(), ansibleJob(testPlaybook, false, nil)); res.Ansible.Code != "unreachable" {
		t.Fatalf("unreachable: %+v", res.Ansible)
	}

	fakeAnsible(t, "ERROR! the playbook could not be parsed", 1, 0)
	res = Run(context.Background(), ansibleJob(testPlaybook, false, nil))
	if res.Status != "failed" || res.Ansible.Code != "failed" || res.Ansible.Error == "" {
		t.Fatalf("no recap: %+v", res.Ansible)
	}
}

func TestExecuteAnsibleTimesOut(t *testing.T) {
	fakeAnsible(t, okOutput, 0, 5)
	ctx, cancel := context.WithTimeout(context.Background(), time.Second)
	defer cancel()
	res := Run(ctx, ansibleJob(testPlaybook, false, nil))
	if res.Status != "timed_out" || res.Ansible.Code != "timed_out" {
		t.Fatalf("timeout: %+v %+v", res.Status, res.Ansible)
	}
}
