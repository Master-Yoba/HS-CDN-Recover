#requires -Version 5.0
# Live smoke test: reads CDN metadata, downloads two small files, then removes them.
$ErrorActionPreference = 'Stop'
. (Join-Path (Split-Path $PSScriptRoot) 'download_hearthstone.ps1') -Languages enUS,ruRU -List | Out-Null
if ($files.Count -ne 5971) { throw "Unexpected bilingual file count: $($files.Count)" }
$routes = $client.Probe($files,[string[]]@($build.cdn_config))
$bySize = $files | Where-Object { $_.Size -gt 100 } | Sort-Object Size
$archived = $bySize | Where-Object { $routes.ContainsKey($_.Encoded) } | Select-Object -First 1
$loose = $bySize | Where-Object { -not $routes.ContainsKey($_.Encoded) } | Select-Object -First 1
if (-not $archived -or -not $loose) { throw 'Expected both archived and loose files in the sample.' }
$sample = [HearthstoneRecovery.Entry[]]@($archived,$loose)
$parent = [IO.Path]::GetFullPath([IO.Path]::GetTempPath()).TrimEnd('\','/')
$leaf = 'hs-recover-smoke-' + [guid]::NewGuid().ToString('N')
$testRoot = Join-Path $parent $leaf
try {
    $source = Join-Path $testRoot 'source'
    $copy = Join-Path $testRoot 'copy'
    $client.Download($source,$build.build_config,$null,$sample,$routes)
    $client.Download($copy,$build.build_config,$source,$sample,$routes)
    [IO.File]::WriteAllText((Join-Path $copy $archived.Name),'damaged test copy')
    $client.Download($copy,$build.build_config,$null,$sample,$routes)
    foreach ($entry in $sample) {
        if ((Get-FileHash -LiteralPath (Join-Path $copy $entry.Name) -Algorithm MD5).Hash -ne $entry.Hash) {
            throw "Hash mismatch: $($entry.Name)"
        }
    }
    Write-Output "PowerShell $($PSVersionTable.PSVersion): archive, loose, reuse and resume passed."
} finally {
    if (Test-Path -LiteralPath $testRoot) {
        $resolved = (Resolve-Path -LiteralPath $testRoot).ProviderPath
        if ([IO.Path]::GetDirectoryName($resolved) -ne $parent -or [IO.Path]::GetFileName($resolved) -ne $leaf) {
            throw 'Unexpected test directory.'
        }
        Remove-Item -LiteralPath $resolved -Recurse -Force
    }
}
