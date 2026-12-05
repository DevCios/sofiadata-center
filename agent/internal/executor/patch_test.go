package executor

import (
	"context"
	"errors"
	"testing"
	"time"

	"rmm/endpoint-agent/internal/consent"
)

type patchFakes struct {
	report    installReport
	installEr error
	answer    consent.Answer
	askErr    error
	asked     int
	reboots   int
	rebootErr error
	now       time.Time
}

func withPatchFakes(t *testing.T, f *patchFakes) {
	t.Helper()
	oldInstall, oldAsk, oldReboot, oldNow := installUpdates, askRestart, scheduleReboot, nowFunc
	installUpdates = func(context.Context, PatchAction) (installReport, string, error) {
		return f.report, "", f.installEr
	}
	askRestart = func(string, int) (consent.Answer, error) {
		f.asked++
		return f.answer, f.askErr
	}
	scheduleReboot = func(int) error {
		f.reboots++
		return f.rebootErr
	}
	nowFunc = func() time.Time { return f.now }
	t.Cleanup(func() { installUpdates, askRestart, scheduleReboot, nowFunc = oldInstall, oldAsk, oldReboot, oldNow })
}

func kb(s string) *string { return &s }

func installedNeedsReboot() installReport {
	return installReport{
		Code:           "ok",
		Updates:        []PatchUpdateResult{{KB: kb("KB5034441"), Title: "Cumulative", Result: "succeeded", RebootRequired: true}},
		RebootRequired: true,
	}
}

func patchJob(policy string, deadline int64) JobSpec {
	return JobSpec{RunID: "r", Kind: "patch", TimeoutSeconds: 7200, Patch: &PatchAction{
		KBs: []string{"KB5034441"}, Classifications: []string{"Security Updates"},
		RebootPolicy: policy, RebootDeadline: deadline,
	}}
}

func TestValidatePatchActionRejectsOutOfScope(t *testing.T) {
	bad := []*PatchAction{
		nil,
		{RebootPolicy: "never"},
		{KBs: []string{"5034441"}, RebootPolicy: "never"},
		{KBs: []string{"KB5034441; shutdown"}, RebootPolicy: "never"},
		{Classifications: []string{"Drivers"}, RebootPolicy: "never"},
		{KBs: []string{"KB5034441"}, RebootPolicy: "always"},
	}
	for _, a := range bad {
		if ValidatePatchAction(a) == nil {
			t.Fatalf("expected rejection for %+v", a)
		}
	}
}

func TestRestartOnlyInsideWindowAndAfterWarning(t *testing.T) {
	now := time.Date(2026, 12, 6, 4, 0, 0, 0, time.UTC)
	inWindow := now.Add(2 * time.Hour).Unix()

	// Accepted (or no reply): restart is scheduled.
	f := &patchFakes{report: installedNeedsReboot(), answer: consent.AnswerTimeout, now: now}
	withPatchFakes(t, f)
	res := Run(context.Background(), patchJob("if_required", inWindow))
	if res.Status != "succeeded" || res.Patch.RebootStatus != "scheduled" || f.reboots != 1 || f.asked != 1 {
		t.Fatalf("expected scheduled restart, got %+v (asked=%d reboots=%d)", res.Patch, f.asked, f.reboots)
	}

	// The user postpones: no restart.
	f = &patchFakes{report: installedNeedsReboot(), answer: consent.AnswerNo, now: now}
	withPatchFakes(t, f)
	if res := Run(context.Background(), patchJob("if_required", inWindow)); res.Patch.RebootStatus != "postponed" || f.reboots != 0 {
		t.Fatalf("expected postponed, got %+v", res.Patch)
	}

	// Nobody signed in: restart without asking anyone.
	f = &patchFakes{report: installedNeedsReboot(), askErr: consent.ErrNoSession, now: now}
	withPatchFakes(t, f)
	if res := Run(context.Background(), patchJob("if_required", inWindow)); res.Patch.RebootStatus != "scheduled" {
		t.Fatalf("expected scheduled without session, got %+v", res.Patch)
	}

	// Window about to close: never restart, never ask.
	f = &patchFakes{report: installedNeedsReboot(), now: now}
	withPatchFakes(t, f)
	closing := now.Add(3 * time.Minute).Unix()
	if res := Run(context.Background(), patchJob("if_required", closing)); res.Patch.RebootStatus != "outside_window" || f.asked != 0 || f.reboots != 0 {
		t.Fatalf("expected outside_window, got %+v", res.Patch)
	}

	// Policy forbids restarts.
	f = &patchFakes{report: installedNeedsReboot(), now: now}
	withPatchFakes(t, f)
	if res := Run(context.Background(), patchJob("never", 0)); res.Patch.RebootStatus != "not_allowed" || f.reboots != 0 {
		t.Fatalf("expected not_allowed, got %+v", res.Patch)
	}
}

func TestPatchFailuresAreReported(t *testing.T) {
	f := &patchFakes{installEr: errors.New("COM error 0x80240438")}
	withPatchFakes(t, f)
	res := Run(context.Background(), patchJob("never", 0))
	if res.Status != "failed" || res.Patch.Code != "failed" || res.Patch.Error == "" {
		t.Fatalf("expected failed install, got %+v", res)
	}

	f = &patchFakes{report: installReport{Code: "partial", Updates: []PatchUpdateResult{
		{Title: "A", Result: "succeeded"}, {Title: "B", Result: "failed"},
	}}}
	withPatchFakes(t, f)
	if res := Run(context.Background(), patchJob("never", 0)); res.Status != "failed" || res.Patch.Code != "partial" {
		t.Fatalf("expected partial failure, got %+v", res)
	}

	res = Run(context.Background(), JobSpec{RunID: "r", Kind: "patch"})
	if res.Status != "failed" || res.Patch.Code != "invalid_action" {
		t.Fatalf("missing action must be rejected: %+v", res)
	}
}

func TestParseInstallReport(t *testing.T) {
	raw := []byte("WARNING: something\n{\"code\":\"ok\",\"updates\":[{\"kb\":\"KB5034441\",\"title\":\"X\",\"update_id\":\"id\",\"result\":\"succeeded\",\"hresult\":0,\"reboot_required\":true}],\"reboot_required\":true}\n")
	rep, err := parseInstallReport(raw)
	if err != nil || rep.Code != "ok" || len(rep.Updates) != 1 || !rep.RebootRequired {
		t.Fatalf("unexpected report %+v err=%v", rep, err)
	}
	if _, err := parseInstallReport([]byte(`{"code":"rm -rf"}`)); err == nil {
		t.Fatal("unknown code must be rejected")
	}
	rep, _ = parseInstallReport([]byte(`{"code":"not_applicable","updates":null}`))
	if rep.Updates == nil {
		t.Fatal("updates must never be null")
	}
}
