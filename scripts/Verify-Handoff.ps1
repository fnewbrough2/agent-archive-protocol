#Requires -Version 5.1
<#
.SYNOPSIS
Verify a handoff package against MANIFEST.tsv (byte size and MD5).

.DESCRIPTION
Windows PowerShell 5.1 and PowerShell 7 equivalent of verify_handoff.py.
Prints "N/N OK". Exits 0 only when every row matches and no .LOCK remains.
Manifest paths must use "/", must not contain ":" or "\", and must stay
inside the package after resolution. Symlinks and other reparse points are
rejected, including a reparse point on a parent under the package. Duplicate
path rows are rejected. Size must be an unsigned integer. Uses
Get-FileHash -Algorithm MD5. No modules beyond PowerShell itself.

.PARAMETER PackageDir
Directory that contains MANIFEST.tsv.
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true, Position = 0)]
    [string]$PackageDir
)

Set-StrictMode -Version 2.0
$ErrorActionPreference = "Stop"

function Write-ErrLine([string]$Message) {
    [Console]::Error.WriteLine($Message)
}

function Exit-Verify([int]$Code) {
    # Windows PowerShell 5.1 does not record a script exit code in $LASTEXITCODE.
    $global:LASTEXITCODE = $Code
    if ($Code -eq 0) {
        exit 0
    }
    exit 1
}

function Get-Md5Hex([string]$LiteralPath) {
    $hash = Get-FileHash -LiteralPath $LiteralPath -Algorithm MD5
    return $hash.Hash.ToLowerInvariant()
}

function Read-SidecarDigest([string]$LiteralPath) {
    $raw = Get-Content -LiteralPath $LiteralPath -Raw -Encoding UTF8
    if ([string]::IsNullOrWhiteSpace($raw)) {
        return $null
    }
    $line = ($raw -split "\r?\n", 2)[0].Trim()
    if ($line -match '^([0-9a-fA-F]{32})\b') {
        return $Matches[1].ToLowerInvariant()
    }
    return $null
}

function Test-UnsafePath([string]$Relative) {
    if ([string]::IsNullOrWhiteSpace($Relative)) {
        return $true
    }
    # Manifest paths use "/". A backslash, a colon, or a drive prefix is rejected
    # before any filesystem call. IsPathRooted catches OS-absolute forms.
    if ($Relative.Contains("\") -or $Relative.Contains(":")) {
        return $true
    }
    if ($Relative -match '^[A-Za-z]:') {
        return $true
    }
    if ([IO.Path]::IsPathRooted($Relative)) {
        return $true
    }
    if ($Relative.StartsWith("/") -or $Relative.StartsWith("\")) {
        return $true
    }
    foreach ($piece in ($Relative -split '/')) {
        if ($piece -eq "" -or $piece -eq "." -or $piece -eq "..") {
            return $true
        }
    }
    return $false
}

function Test-ReparsePoint([string]$LiteralPath) {
    if (-not (Test-Path -LiteralPath $LiteralPath)) {
        return $false
    }
    try {
        $item = Get-Item -LiteralPath $LiteralPath -Force -ErrorAction Stop
    } catch {
        return $true
    }
    return [bool]($item.Attributes -band [IO.FileAttributes]::ReparsePoint)
}

function Test-ReparseUnderPackage([string]$PackageRoot, [string]$FullPath) {
    $rootTrim = $PackageRoot.TrimEnd('\', '/')
    $current = $FullPath
    while (-not [string]::IsNullOrEmpty($current) -and ($current.Length -gt $rootTrim.Length)) {
        if (Test-ReparsePoint $current) {
            return $true
        }
        $parent = [IO.Path]::GetDirectoryName($current)
        if ([string]::IsNullOrEmpty($parent) -or $parent -eq $current) {
            break
        }
        $current = $parent
    }
    return $false
}

if (-not (Test-Path -LiteralPath $PackageDir -PathType Container)) {
    Write-Output "0/0 OK"
    Write-ErrLine "package directory not found: $PackageDir"
    Exit-Verify 1
}

$manifestPath = Join-Path $PackageDir "MANIFEST.tsv"
if (-not (Test-Path -LiteralPath $manifestPath -PathType Leaf)) {
    Write-Output "0/0 OK"
    Write-ErrLine "missing MANIFEST.tsv"
    Exit-Verify 1
}

$rawManifest = Get-Content -LiteralPath $manifestPath -Raw -Encoding UTF8
if ($null -eq $rawManifest) {
    $rawManifest = ""
}
$rawManifest = $rawManifest -replace "`r`n", "`n"
$rawManifest = $rawManifest -replace "`r", "`n"
$lines = @($rawManifest.TrimEnd("`n").Split("`n"))
$expectedHeader = "path`tsize`tmd5`toriginal_path`tmtime"
if ($lines.Count -lt 1 -or $lines[0] -ne $expectedHeader) {
    Write-Output "0/0 OK"
    Write-ErrLine "MANIFEST.tsv header must be: path size md5 original_path mtime"
    Exit-Verify 1
}

$separator = [string][IO.Path]::DirectorySeparatorChar
$packageRoot = [IO.Path]::GetFullPath($PackageDir)
if (-not $packageRoot.EndsWith($separator)) {
    $packageRoot = $packageRoot + $separator
}

$seen = New-Object "System.Collections.Generic.Dictionary[string,object]" ([System.StringComparer]::Ordinal)
$ok = 0
$total = 0
$failed = $false

for ($i = 1; $i -lt $lines.Count; $i++) {
    $line = $lines[$i]
    if ([string]::IsNullOrWhiteSpace($line)) {
        continue
    }
    $total += 1
    $cols = @($line.Split("`t"))
    if ($cols.Count -ne 5) {
        Write-ErrLine "MANIFEST.tsv row $($i + 1) must have 5 columns"
        $failed = $true
        continue
    }
    $rel = $cols[0]
    if (Test-UnsafePath $rel) {
        Write-ErrLine "unsafe path: $rel"
        $failed = $true
        continue
    }
    if ($seen.ContainsKey($rel)) {
        Write-ErrLine "duplicate path: $rel"
        $failed = $true
        continue
    }
    [void]$seen.Add($rel, $true)

    $nativeRel = $rel.Replace("/", $separator)
    $combined = Join-Path $PackageDir $nativeRel
    $full = [IO.Path]::GetFullPath($combined)
    # Substring + Equals avoids the Windows PowerShell 5.1 StartsWith overload miss.
    $inside = ($full.Length -ge $packageRoot.Length) -and $full.Substring(0, $packageRoot.Length).Equals(
        $packageRoot,
        [StringComparison]::OrdinalIgnoreCase
    )
    if (-not $inside) {
        Write-ErrLine "unsafe path: $rel"
        $failed = $true
        continue
    }
    if (Test-ReparseUnderPackage $packageRoot $full) {
        Write-ErrLine "symlink not allowed: $rel"
        $failed = $true
        continue
    }
    if (-not (Test-Path -LiteralPath $full -PathType Leaf)) {
        Write-ErrLine "missing: $rel"
        $failed = $true
        continue
    }
    if ($cols[1] -notmatch '^\d+$') {
        Write-ErrLine "bad size: $rel"
        $failed = $true
        continue
    }
    # Parse, not TryParse: Windows PowerShell 5.1 cannot bind the [ref] overload.
    try {
        $expectedSize = [int64]::Parse(
            $cols[1],
            [Globalization.NumberStyles]::None,
            [Globalization.CultureInfo]::InvariantCulture
        )
    } catch {
        Write-ErrLine "bad size: $rel"
        $failed = $true
        continue
    }
    $actualSize = [int64](Get-Item -LiteralPath $full -Force).Length
    if ($actualSize -ne $expectedSize) {
        Write-ErrLine "size mismatch: $rel (manifest $expectedSize, actual $actualSize)"
        $failed = $true
        continue
    }
    if ($cols[2] -notmatch '^[0-9a-fA-F]{32}$') {
        Write-ErrLine "bad md5: $rel"
        $failed = $true
        continue
    }
    $actualMd5 = Get-Md5Hex $full
    if ($actualMd5 -ne $cols[2].ToLowerInvariant()) {
        Write-ErrLine "md5 mismatch: $rel"
        $failed = $true
        continue
    }
    $sidecar = "$full.md5"
    if (Test-Path -LiteralPath $sidecar -PathType Leaf) {
        $side = Read-SidecarDigest $sidecar
        if ($side -ne $actualMd5) {
            Write-ErrLine "sidecar mismatch: $rel"
            $failed = $true
            continue
        }
    }
    $ok += 1
}

$lockFiles = @(Get-ChildItem -LiteralPath $PackageDir -Recurse -Force -File | Where-Object { $_.Name -eq ".LOCK" })
foreach ($lockFile in $lockFiles) {
    Write-ErrLine "leftover lock: $($lockFile.FullName)"
    $failed = $true
}

Write-Output "$ok/$total OK"
if ($failed -or ($ok -ne $total)) {
    Exit-Verify 1
}
Exit-Verify 0
