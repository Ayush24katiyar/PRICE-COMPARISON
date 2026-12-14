#Requires -Version 5.1
# One-shot demo: boot the backend, run one search, print a compact table, stop it.
$ErrorActionPreference = "Stop"

$port = 8011
$base = "http://127.0.0.1:$port"
$root = Split-Path -Parent $PSScriptRoot
$backend = Join-Path $root "backend"
$stdout = Join-Path $env:TEMP "quickcompare-smoke-$port.out.log"
$stderr = Join-Path $env:TEMP "quickcompare-smoke-$port.err.log"

$server = $null
$pushed = $false
try {
    if (-not (Test-Path $backend)) {
        throw "backend directory not found at $backend"
    }

    Push-Location $backend
    $pushed = $true

    $server = Start-Process -FilePath "uv" `
        -ArgumentList @("run", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "$port") `
        -PassThru -NoNewWindow -RedirectStandardOutput $stdout -RedirectStandardError $stderr

    $health = $null
    $deadline = (Get-Date).AddSeconds(90)
    while ((Get-Date) -lt $deadline) {
        if ($server.HasExited) {
            throw "backend exited with code $($server.ExitCode); see $stderr"
        }
        try {
            $health = Invoke-RestMethod -Uri "$base/api/v1/health" -TimeoutSec 4
            if ($health.status -eq "ok") { break }
        } catch {
            $health = $null
        }
        Start-Sleep -Seconds 1
    }
    if ($null -eq $health -or $health.status -ne "ok") {
        throw "health check at $base/api/v1/health never returned status=ok within 90s; see $stderr"
    }

    Write-Host "Backend ready on $base (browser_available=$($health.browser_available))"

    $response = Invoke-RestMethod -Uri "$base/api/v1/search?q=milk&pincode=201303" -TimeoutSec 120

    $rows = foreach ($result in $response.results) {
        $cheapest = $result.offers | Sort-Object price | Select-Object -First 1
        $title = if ($cheapest) { $cheapest.title } else { $result.error }
        if ($title -and $title.Length -gt 40) { $title = $title.Substring(0, 37) + "..." }
        [pscustomobject]@{
            Platform        = $result.display_name
            Offers          = $result.offers.Count
            Cheapest        = if ($cheapest) { "{0:N2}" -f $cheapest.price } else { "-" }
            "Cheapest item" = if ($title) { $title } else { "-" }
            "Latency ms"    = $result.latency_ms
        }
    }

    Write-Host ""
    Write-Host "Search '$($response.corrected_query)' near Noida 201303"
    $rows | Format-Table -AutoSize | Out-String | Write-Host

    if ($response.cheapest) {
        Write-Host ("Overall cheapest: {0} - {1:N2} on {2}" -f $response.cheapest.title, $response.cheapest.price, $response.cheapest.platform)
    } else {
        Write-Host "Overall cheapest: none (no priced offers returned)"
    }
} finally {
    if ($server) {
        & taskkill /PID $server.Id /T /F 2>$null | Out-Null
        Stop-Process -Id $server.Id -Force -ErrorAction SilentlyContinue
    }
    if ($pushed) { Pop-Location }
}
