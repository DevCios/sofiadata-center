# Read-only Windows Update scan embedded in the SOFIA DATA agent (ADR-0008).
# Lists applicable updates that are not installed and the installed hotfixes.
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'

$session = New-Object -ComObject Microsoft.Update.Session
$searcher = $session.CreateUpdateSearcher()
$result = $searcher.Search("IsInstalled=0 and IsHidden=0 and Type='Software'")

$pending = @()
foreach ($u in $result.Updates) {
    $kb = $null
    if ($u.KBArticleIDs.Count -gt 0) { $kb = 'KB' + $u.KBArticleIDs.Item(0) }
    $classification = $null
    foreach ($c in $u.Categories) {
        if ($c.Type -eq 'UpdateClassification') { $classification = $c.Name; break }
    }
    $pending += [pscustomobject]@{
        kb              = $kb
        title           = [string]$u.Title
        classification  = $classification
        severity        = [string]$u.MsrcSeverity
        update_id       = [string]$u.Identity.UpdateID
        size_bytes      = [int64]$u.MaxDownloadSize
        is_downloaded   = [bool]$u.IsDownloaded
        reboot_required = ($u.InstallationBehavior.RebootBehavior -ne 0)
    }
}

$installed = @()
foreach ($h in Get-CimInstance -ClassName Win32_QuickFixEngineering) {
    $on = $null
    if ($h.InstalledOn) { $on = ([datetime]$h.InstalledOn).ToString('yyyy-MM-dd') }
    $installed += [pscustomobject]@{
        kb           = [string]$h.HotFixID
        description  = [string]$h.Description
        installed_on = $on
    }
}

$rebootKey = 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\WindowsUpdate\Auto Update\RebootRequired'
[pscustomobject]@{
    pending         = $pending
    installed       = $installed
    reboot_required = (Test-Path $rebootKey)
} | ConvertTo-Json -Depth 4 -Compress
