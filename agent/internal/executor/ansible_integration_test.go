package executor

import (
	"context"
	"os"
	"os/exec"
	"path/filepath"
	"testing"
)

// Runs only where ansible-core is installed and RMM_ANSIBLE_INTEGRATION=1, e.g.
//
//	docker run --rm -v "$PWD:/src" -w /src golang:1.24 sh -c \
//	  "apt-get update -qq && apt-get install -y -qq ansible-core >/dev/null && \
//	   RMM_ANSIBLE_INTEGRATION=1 go test -run Real -v ./internal/executor/"
func TestExecuteAnsibleRealBinary(t *testing.T) {
	if os.Getenv("RMM_ANSIBLE_INTEGRATION") != "1" {
		t.Skip("set RMM_ANSIBLE_INTEGRATION=1 with ansible-core installed")
	}
	if _, err := exec.LookPath("ansible-playbook"); err != nil {
		t.Fatalf("ansible-playbook not installed: %v", err)
	}
	withAnsibleHooks(t, "linux", exec.LookPath)
	target := filepath.Join(t.TempDir(), "motd")

	playbook := "- name: Prueba\n  hosts: localhost\n  gather_facts: false\n  tasks:\n" +
		"    - name: Escribir archivo\n      ansible.builtin.copy:\n        dest: " + target + "\n        content: \"{{ mensaje }}\\n\"\n" +
		"    - name: Opcional\n      ansible.builtin.debug:\n        msg: nunca\n      when: false\n"

	// Check mode: reports a change but writes nothing.
	res := Run(context.Background(), ansibleJob(playbook, true, map[string]any{"mensaje": "hola"}))
	if res.Status != "succeeded" || res.Ansible.Stats.Changed != 1 || res.Ansible.Stats.Skipped != 1 {
		t.Fatalf("check mode: %+v %+v\n%s\n%s", res.Status, res.Ansible, res.Stdout, res.Stderr)
	}
	if _, err := os.Stat(target); !os.IsNotExist(err) {
		t.Fatal("check mode wrote the file")
	}
	if res.Ansible.AnsibleVersion == "" {
		t.Fatalf("no ansible version: %+v", res.Ansible)
	}

	// Real run: writes the file with the variable, shell metacharacters intact.
	value := "hola $(id) `uname`; echo x"
	res = Run(context.Background(), ansibleJob(playbook, false, map[string]any{"mensaje": value}))
	if res.Status != "succeeded" || res.Ansible.Code != "ok" || res.Ansible.Stats.Changed != 1 || res.Ansible.Stats.OK != 1 {
		t.Fatalf("run: %+v %+v\n%s\n%s", res.Status, res.Ansible, res.Stdout, res.Stderr)
	}
	if got, _ := os.ReadFile(target); string(got) != value+"\n" {
		t.Fatalf("file content %q", got)
	}

	// A failing task, and one whose failure is ignored.
	failing := "- hosts: localhost\n  gather_facts: false\n  tasks:\n" +
		"    - name: Ignorada\n      ansible.builtin.fail:\n        msg: no importa\n      ignore_errors: true\n" +
		"    - name: Bucle\n      ansible.builtin.fail:\n        msg: \"falló {{ item }}\"\n      loop: [a]\n" +
		"    - name: Nunca\n      ansible.builtin.debug:\n        msg: x\n"
	res = Run(context.Background(), ansibleJob(failing, false, nil))
	got := res.Ansible
	if res.Status != "failed" || got.Code != "failed" || got.Stats.Failed != 1 || len(got.FailedTasks) == 0 {
		t.Fatalf("failing: %+v %+v\n%s", res.Status, got, res.Stdout)
	}
	if f := got.FailedTasks[0]; f.Task != "Bucle" || f.Message != "falló a" {
		t.Fatalf("failed task: %+v\n%s", got.FailedTasks, res.Stdout)
	}
	for _, f := range got.FailedTasks {
		if f.Task == "Ignorada" {
			t.Fatalf("ignored failure reported: %+v", got.FailedTasks)
		}
	}
}
