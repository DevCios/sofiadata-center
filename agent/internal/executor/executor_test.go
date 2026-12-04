package executor

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"runtime"
	"strings"
	"testing"
)

func TestVerifyIntegrityRejectsTamperedScript(t *testing.T) {
	body := "Write-Output 'hello'"
	res := Execute(context.Background(), JobSpec{
		RunID:          "run-1",
		Shell:          "pwsh",
		Body:           body,
		SHA256Hash:     "0000000000000000000000000000000000000000000000000000000000000000",
		TimeoutSeconds: 10,
	})
	if res.Status != "failed" || !strings.Contains(res.Stderr, "sha256 mismatch") {
		t.Fatalf("expected sha256 mismatch failure, got: %+v", res)
	}
}

func TestExecuteVerifiedShellScript(t *testing.T) {
	if runtime.GOOS == "windows" {
		t.Skip("sh execution test runs on POSIX/Docker")
	}
	body := "echo \"hello-$RMM_PARAM_TARGET\"\n"
	sum := sha256.Sum256([]byte(body))
	res := Execute(context.Background(), JobSpec{
		RunID:          "run-2",
		Shell:          "sh",
		Body:           body,
		SHA256Hash:     hex.EncodeToString(sum[:]),
		Parameters:     map[string]any{"TARGET": "rmm"},
		TimeoutSeconds: 10,
	})
	if res.Status != "succeeded" || res.ExitCode != 0 || !strings.Contains(res.Stdout, "hello-rmm") {
		t.Fatalf("expected succeeded execution with hello-rmm, got: %+v", res)
	}
}
