$ErrorActionPreference = 'Stop'
$baseName = 'Dettato-2.0.0-MSST-Windows-x64-Portable.zip'
$expectedHash = 'de4f8c3c793628f969a81f601325376f66e5db3b361cf117fa326646a337c832'
$lengths = @(1500000000L, 1500000000L, 1399730699L)
$target = Join-Path $PSScriptRoot $baseName

if (Test-Path -LiteralPath $target) {
    if ((Get-FileHash -LiteralPath $target -Algorithm SHA256).Hash -eq $expectedHash) {
        Write-Host "ZIP already verified: $target"
        exit 0
    }
    throw "A different file already exists: $target"
}

$parts = for ($i = 0; $i -lt $lengths.Count; $i++) {
    $part = Join-Path $PSScriptRoot ('{0}.{1:D3}' -f $baseName, ($i + 1))
    $file = Get-Item -LiteralPath $part
    if ($file.Length -ne $lengths[$i]) {
        throw "Incomplete download: $part"
    }
    $file.FullName
}
$temporary = $target + '.' + [guid]::NewGuid().ToString('N') + '.partial'
$published = $false
try {
    $output = [IO.File]::Open($temporary, [IO.FileMode]::CreateNew)
    try {
        foreach ($part in $parts) {
            Write-Host "Joining $(Split-Path -Leaf $part)"
            $inputStream = [IO.File]::OpenRead($part)
            try { $inputStream.CopyTo($output, 8388608) }
            finally { $inputStream.Dispose() }
        }
    } finally {
        $output.Dispose()
    }
    if ((Get-FileHash -LiteralPath $temporary -Algorithm SHA256).Hash -ne $expectedHash) {
        throw 'ZIP checksum mismatch. Download the parts again.'
    }
    [IO.File]::Move($temporary, $target)
    $published = $true
    Write-Host "ZIP verified: $target"
} finally {
    if (-not $published) { [IO.File]::Delete($temporary) }
}
