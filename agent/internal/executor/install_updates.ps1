# Windows Update installer embedded in the SOFIA DATA agent (ADR-0008, S6.3).
# The server never sends this script. The approved selection arrives as JSON in
# RMM_PATCH_REQUEST and was validated by the agent: {"kbs": [...], "classifications": [...]}.
# Prints one JSON line: {"code", "updates", "reboot_required"}.
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'

$request = $env:RMM_PATCH_REQUEST | ConvertFrom-Json
$kbNumbers = @($request.kbs | ForEach-Object { ([string]$_).Substring(2) })
$classifications = @($request.classifications)
$excluded = @('Drivers', 'Upgrades')

$session = New-Object -ComObject Microsoft.Update.Session
$session.ClientApplicationID = 'SOFIA DATA Agent'
$searcher = $session.CreateUpdateSearcher()
$found = $searcher.Search("IsInstalled=0 and IsHidden=0 and Type='Software'")

$selected = New-Object -ComObject Microsoft.Update.UpdateColl
$report = @()
foreach ($u in $found.Updates) {
    $classification = $null
    foreach ($c in $u.Categories) {
        if ($c.Type -eq 'UpdateClassification') { $classification = $c.Name; break }
    }
    if ($excluded -contains $classification) { continue }
    $kbMatch = $false
    foreach ($id in $u.KBArticleIDs) {
        if ($kbNumbers -contains [string]$id) { $kbMatch = $true }
    }
    if (-not ($kbMatch -or ($classification -and ($classifications -contains $classification)))) { continue }

    $kb = $null
    if ($u.KBArticleIDs.Count -gt 0) { $kb = 'KB' + $u.KBArticleIDs.Item(0) }
    if ($u.InstallationBehavior.CanRequestUserInput) {
        # Needs someone at the screen: never installed unattended.
        $report += [pscustomobject]@{ kb = $kb; title = [string]$u.Title; update_id = [string]$u.Identity.UpdateID
            result = 'not_started'; hresult = 0; reboot_required = $false }
        continue
    }
    if (-not $u.EulaAccepted) { $u.AcceptEula() }
    [void]$selected.Add($u)
}

if ($selected.Count -eq 0) {
    $code = 'not_applicable'
    if ($report.Count -gt 0) { $code = 'failed' }
    [pscustomobject]@{ code = $code; updates = @($report); reboot_required = $false } | ConvertTo-Json -Depth 4 -Compress
    exit 0
}

$downloader = $session.CreateUpdateDownloader()
$downloader.Updates = $selected
[void]$downloader.Download()

$installer = $session.CreateUpdateInstaller()
$installer.Updates = $selected
$result = $installer.Install()

$names = @{ 0 = 'not_started'; 1 = 'in_progress'; 2 = 'succeeded'; 3 = 'succeeded_with_errors'; 4 = 'failed'; 5 = 'aborted' }
$ok = 0
for ($i = 0; $i -lt $selected.Count; $i++) {
    $u = $selected.Item($i)
    $r = $result.GetUpdateResult($i)
    $kb = $null
    if ($u.KBArticleIDs.Count -gt 0) { $kb = 'KB' + $u.KBArticleIDs.Item(0) }
    $name = $names[[int]$r.ResultCode]
    if ($name -eq 'succeeded' -or $name -eq 'succeeded_with_errors') { $ok++ }
    $report += [pscustomobject]@{ kb = $kb; title = [string]$u.Title; update_id = [string]$u.Identity.UpdateID
        result = $name; hresult = [int64]$r.HResult; reboot_required = [bool]$r.RebootRequired }
}

$code = 'ok'
if ($ok -eq 0) { $code = 'failed' } elseif ($ok -lt $report.Count) { $code = 'partial' }
[pscustomobject]@{
    code            = $code
    updates         = @($report)
    reboot_required = [bool]$result.RebootRequired
} | ConvertTo-Json -Depth 4 -Compress
