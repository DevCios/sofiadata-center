package executor

import (
	"context"
	"errors"
	"reflect"
	"strings"
	"testing"
)

type fakeCall struct {
	out  string
	code uint32
	err  error
}

// withFakeWinget replaces winget with scripted responses keyed by subcommand.
func withFakeWinget(t *testing.T, locateErr error, calls map[string]fakeCall) *[][]string {
	t.Helper()
	var seen [][]string
	oldLocate, oldRun := locateWinget, runWinget
	locateWinget = func() (string, error) { return `C:\fake\winget.exe`, locateErr }
	runWinget = func(_ context.Context, _ string, args []string) (string, uint32, error) {
		seen = append(seen, args)
		c := calls[args[0]]
		return c.out, c.code, c.err
	}
	t.Cleanup(func() { locateWinget, runWinget = oldLocate, oldRun })
	return &seen
}

func softwareJob(op, id, version string) JobSpec {
	return JobSpec{RunID: "r1", Kind: "software", TimeoutSeconds: 1800,
		Software: &SoftwareAction{Operation: op, PackageID: id, Version: version}}
}

func TestValidateSoftwareActionRejectsInjection(t *testing.T) {
	bad := []*SoftwareAction{
		nil,
		{Operation: "repair", PackageID: "A.B"},
		{Operation: "install", PackageID: "A.B; calc.exe"},
		{Operation: "install", PackageID: "--override"},
		{Operation: "install", PackageID: "A.B", Version: "1.0 --override x"},
		{Operation: "uninstall", PackageID: "A.B", Version: "1.0"},
	}
	for _, a := range bad {
		if err := ValidateSoftwareAction(a); err == nil {
			t.Fatalf("expected rejection for %+v", a)
		}
	}
	if err := ValidateSoftwareAction(&SoftwareAction{Operation: "install", PackageID: "Mozilla.Firefox", Version: "128.0"}); err != nil {
		t.Fatalf("valid action rejected: %v", err)
	}
}

func TestWingetArgsAreFixed(t *testing.T) {
	got := wingetArgs(SoftwareAction{Operation: "install", PackageID: "7zip.7zip", Version: "24.08"})
	want := []string{"install", "--id", "7zip.7zip", "--exact", "--source", "winget", "--silent",
		"--accept-source-agreements", "--disable-interactivity", "--scope", "machine",
		"--accept-package-agreements", "--version", "24.08"}
	if !reflect.DeepEqual(got, want) {
		t.Fatalf("install args:\n got %v\nwant %v", got, want)
	}
	un := wingetArgs(SoftwareAction{Operation: "uninstall", PackageID: "7zip.7zip"})
	if un[0] != "uninstall" || strings.Contains(strings.Join(un, " "), "--version") {
		t.Fatalf("unexpected uninstall args %v", un)
	}
}

func TestClassifyWingetExitCodes(t *testing.T) {
	cases := []struct {
		op   string
		code uint32
		want string
		ok   bool
	}{
		{"install", 0, "ok", true},
		{"install", wingetUpdateNotApplicable, "not_applicable", true},
		{"install", wingetPackageAlreadyInstalled, "not_applicable", true},
		{"upgrade", wingetNoApplicationsFound, "not_installed", false},
		{"uninstall", wingetNoApplicationsFound, "not_applicable", true},
		{"install", 0x8A150010, "action_failed", false},
	}
	for _, c := range cases {
		got, ok := classify(c.op, c.code)
		if got != c.want || ok != c.ok {
			t.Fatalf("classify(%s, %#x) = %s,%v want %s,%v", c.op, c.code, got, ok, c.want, c.ok)
		}
	}
}

func TestParseListedVersion(t *testing.T) {
	out := "Name            Id              Version   Available Source\n" +
		"-----------------------------------------------------------\n" +
		"Mozilla Firefox Mozilla.Firefox 128.0     129.0     winget\n"
	if v := parseListedVersion(out, "mozilla.firefox"); v != "128.0" {
		t.Fatalf("version = %q", v)
	}
	if v := parseListedVersion("App  Some.App  < 2.0  winget", "Some.App"); v != "< 2.0" {
		t.Fatalf("unknown version = %q", v)
	}
	if v := parseListedVersion("Very Long Name  Very.Long.Packa…  1.0", "Very.Long.PackageId"); v != "" {
		t.Fatalf("truncated id should not match, got %q", v)
	}
}

func TestCleanOutputDropsProgressRedraws(t *testing.T) {
	raw := "   - \r   \\ \r   | \r\nFound Firefox [Mozilla.Firefox]\r\n  ██████  50%\r  ████████████ 100%\r\nSuccessfully installed\r\n"
	got := cleanOutput(raw)
	if strings.Contains(got, "\r") || !strings.Contains(got, "Successfully installed") || strings.Contains(got, "50%") {
		t.Fatalf("unexpected cleaned output %q", got)
	}
}

func TestExecuteSoftwareInstallVerifiedByList(t *testing.T) {
	seen := withFakeWinget(t, nil, map[string]fakeCall{
		"install": {out: "Successfully installed", code: 0},
		"list":    {out: "Firefox Mozilla.Firefox 128.0 winget", code: 0},
	})
	res := Run(context.Background(), softwareJob("install", "Mozilla.Firefox", "128.0"))
	if res.Status != "succeeded" || res.Software == nil || res.Software.Code != "ok" {
		t.Fatalf("unexpected result %+v", res)
	}
	if res.Software.Installed == nil || !*res.Software.Installed || res.Software.InstalledVersion != "128.0" {
		t.Fatalf("post-check not reported: %+v", res.Software)
	}
	if len(*seen) != 2 || (*seen)[1][0] != "list" {
		t.Fatalf("expected action then list, got %v", *seen)
	}
}

func TestExecuteSoftwareFailureAndUnavailable(t *testing.T) {
	withFakeWinget(t, nil, map[string]fakeCall{
		"install": {out: "Installer failed", code: 0x8A150010},
		"list":    {code: wingetNoApplicationsFound},
	})
	res := Run(context.Background(), softwareJob("install", "A.B", ""))
	if res.Status != "failed" || res.Software.Code != "action_failed" || res.Software.WingetExitCode != 0x8A150010 {
		t.Fatalf("unexpected failure result %+v", res)
	}
	if res.Software.Installed == nil || *res.Software.Installed {
		t.Fatalf("list should report not installed: %+v", res.Software)
	}

	withFakeWinget(t, errors.New("winget.exe not found"), nil)
	res = Run(context.Background(), softwareJob("install", "A.B", ""))
	if res.Status != "failed" || res.Software.Code != "winget_unavailable" {
		t.Fatalf("expected winget_unavailable, got %+v", res)
	}
}

func TestExecuteSoftwareRejectsInvalidActionWithoutRunning(t *testing.T) {
	seen := withFakeWinget(t, nil, map[string]fakeCall{})
	res := Run(context.Background(), softwareJob("install", "A.B & calc", ""))
	if res.Status != "failed" || res.Software.Code != "invalid_action" || len(*seen) != 0 {
		t.Fatalf("invalid action must not run winget: %+v seen=%v", res, *seen)
	}
}

func TestRunRejectsUnknownKind(t *testing.T) {
	res := Run(context.Background(), JobSpec{RunID: "r", Kind: "reboot"})
	if res.Status != "failed" || !strings.Contains(res.Stderr, "unsupported job kind") {
		t.Fatalf("unknown kind must fail closed: %+v", res)
	}
}

func TestNewestAppInstaller(t *testing.T) {
	paths := []string{
		"/apps/Microsoft.DesktopAppInstaller_1.9.25200.0_x64__8wekyb3d8bbwe/winget.exe",
		"/apps/Microsoft.DesktopAppInstaller_1.21.3482.0_x64__8wekyb3d8bbwe/winget.exe",
		"/apps/Microsoft.DesktopAppInstaller_garbage/winget.exe",
	}
	if got := newestAppInstaller(paths); !strings.Contains(got, "1.21.3482.0") {
		t.Fatalf("newest = %q", got)
	}
}
