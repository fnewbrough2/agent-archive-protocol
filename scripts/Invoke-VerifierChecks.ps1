#Requires -Version 5.1
<#
.SYNOPSIS
CI checks for Verify-Handoff.ps1 on Windows PowerShell 5.1 and PowerShell 7.

.DESCRIPTION
Positive checks the two example packages. Negative copies one package and
expects rejection for a duplicate row, a traversal path, a drive-letter path,
and a signed size. Expected rejections clear $LASTEXITCODE and exit 0 so the
caller, including GitHub Actions, sees success.
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [ValidateSet("Positive", "Negative")]
    [string]$Checks
)

Set-StrictMode -Version 2.0
$ErrorActionPreference = "Continue"
$PSNativeCommandUseErrorActionPreference = $false

$repoRoot = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $repoRoot
$verifier = Join-Path $PSScriptRoot "Verify-Handoff.ps1"

if ($Checks -eq "Positive") {
    $failed = $false
    foreach ($dir in @(
        "examples/two-studio-handoff/archive-root/packages/STUDIO-A-north-water-001",
        "examples/two-studio-handoff/archive-root/packages/STUDIO-A-north-water-002"
    )) {
        & $verifier -PackageDir $dir
        if ($LASTEXITCODE -ne 0) { $failed = $true }
    }
    if ($failed) {
        $global:LASTEXITCODE = 1
        exit 1
    }
    $global:LASTEXITCODE = 0
    exit 0
}

if ([string]::IsNullOrWhiteSpace($env:RUNNER_TEMP)) {
    Write-Error "RUNNER_TEMP is not set"
    $global:LASTEXITCODE = 1
    exit 1
}

$src = "examples/two-studio-handoff/archive-root/packages/STUDIO-A-north-water-002"

function Assert-Rejects([string]$Label, [scriptblock]$Mutate) {
    $dst = Join-Path $env:RUNNER_TEMP $Label
    if (Test-Path -LiteralPath $dst) { Remove-Item -LiteralPath $dst -Recurse -Force }
    Copy-Item -LiteralPath $src -Destination $dst -Recurse
    & $Mutate $dst
    & $verifier -PackageDir $dst
    if ($LASTEXITCODE -eq 0) {
        Write-Error "$Label was accepted"
        $global:LASTEXITCODE = 1
        exit 1
    }
    $global:LASTEXITCODE = 0
}

Assert-Rejects "dup" {
    param($dst)
    $manifest = Join-Path $dst "MANIFEST.tsv"
    $text = [IO.File]::ReadAllText($manifest).TrimEnd("`r", "`n")
    $row = ($text -split "`n")[1].TrimEnd("`r")
    [IO.File]::WriteAllText($manifest, $text + "`n" + $row + "`n")
}
Assert-Rejects "traversal" {
    param($dst)
    $manifest = Join-Path $dst "MANIFEST.tsv"
    $text = [IO.File]::ReadAllText($manifest)
    $text = $text.Replace("grade-pass.txt`t", "../grade-pass.txt`t")
    [IO.File]::WriteAllText($manifest, $text)
}
Assert-Rejects "drive" {
    param($dst)
    $manifest = Join-Path $dst "MANIFEST.tsv"
    $text = [IO.File]::ReadAllText($manifest)
    $text = $text.Replace("grade-pass.txt`t", "C:/Windows/grade-pass.txt`t")
    [IO.File]::WriteAllText($manifest, $text)
}
Assert-Rejects "badsize" {
    param($dst)
    $manifest = Join-Path $dst "MANIFEST.tsv"
    $lines = [IO.File]::ReadAllText($manifest) -split "`n"
    $cols = $lines[1].TrimEnd("`r").Split("`t")
    $cols[1] = "+5"
    $lines[1] = ($cols -join "`t")
    [IO.File]::WriteAllText($manifest, ($lines -join "`n"))
}

$global:LASTEXITCODE = 0
exit 0
